import unittest
import json
from pathlib import Path
from auto_detail import extract_detail,MAX_TOTAL_EXCERPT

URL="https://official.example.cn/document/123"
def detail(paragraphs,title="有关金融试点实施方案的通知",url=URL):
    return extract_detail(title,paragraphs,url,"测试公开机构")

class AutoDetailTest(unittest.TestCase):
    def test_no_title_or_snippet_inference(self):
        for vals in (["有关金融试点实施方案的通知"],["标题导读 · 金融创新试点，关注试点地区及行业。"],[]):
            with self.subTest(vals=vals):
                self.assertEqual(detail(vals)["status"],"insufficient")
                self.assertEqual(detail(vals)["sections"],[])
    def test_aggregator_not_original(self):
        out=detail(["有关金融政策内容较长，计划推动产业贷款支持，并依法审查适用条件，追加资金100万元。"]*4,url="https://news.google.com/rss/articles/x")
        self.assertEqual(out["status"],"insufficient")
        self.assertEqual(out["source_url"],"")
    def test_publisher_scheme_validation(self):
        for url in ("javascript:alert(1)","http://example.com","https://u:p@example.com/a","https://example.com:9000/a"):
            self.assertEqual(detail([],url=url)["source_url"],"")
    def test_structured_and_locators(self):
        ps=["网站地图 联系我们", "财金〔2026〕123号",
            "为强化金融服务并改善小微企业融资环境，地方金融管理部门将通过风险分担合作机制提供贷款支持，并建立审慎的贷款审核制度。",
            "符合条件的企业应当经过资格审核，贷款额度不超过100万元，政策实施期为12个月，预计2026年12月30日启动。",
            "2026年12月23日"]
        out=detail(ps)
        self.assertEqual(out["status"],"ready")
        kinds={x["kind"] for x in out["sections"]}
        self.assertTrue({"document_id","mechanism","condition","boundary","number"}.issubset(kinds),out)
        for s in out["sections"]:
            n=int(s["locator"].split("第")[1].split("段")[0])
            self.assertGreaterEqual(n,2)
            # structured/extract snippets all contain exact source facts.
            self.assertIn(s["text"].strip("…"),ps[n-1])
            self.assertEqual(s["source_url"],URL)
        self.assertLessEqual(sum(len(x["text"].strip("…")) for x in out["sections"] if x["excerpt"]),MAX_TOTAL_EXCERPT)
    def test_do_not_repeat_leading_title(self):
        result=detail(["有关金融试点实施方案的通知",
                        "有关金融服务政策正式通知，实际方案持续探索风险分担。",
                        "有关金融服务政策正式通知，实际方案持续探索风险分担。"])
        self.assertEqual(result["status"],"insufficient")
    def test_no_private_footer(self):
        ps=["有必要开展金融创新试点，金融机构探索融资服务机制，并依据有关要求落实风险控制工作，围绕产业发展开展业务。",
            "金融试点应当审慎开展，具体机制以监管部门批准为准，后续依实际情况推进。",
            "联系电话 13800000000，银行卡号1234567890123456，资金1000亿元。"]
        raw=json.dumps(detail(ps),ensure_ascii=False)
        self.assertNotIn("13800000000",raw)
        self.assertNotIn("1234567890123456",raw)
        self.assertNotIn("1000亿元",raw)
    def test_publication_date_not_inferred(self):
        ps=["2026年12月9日","要实施数据赋能服务业金融行动，推动有条件地区探索创新金融服务方式，鼓励金融机构优化企业融资方案。",
            "支持符合条件金融企业加强风险监测，有关金融服务安排以监管部门批准为准，具体实施细则和适用范围需要结合后续公开信息进行核查。"]
        out=detail(ps)
        self.assertTrue(any(x["kind"]=="date" for x in out["sections"]))
        self.assertNotIn("publication_date",out)
    def test_partial_no_fake_full_text(self):
        ps=["金融机构开展贷款金融创新工作，通过风险共担方式改善小微金融服务。关于具体业务，监管部门计划进一步审慎推进。"]
        out=detail(ps)
        self.assertEqual(out["status"],"insufficient")
    def test_identity_only_from_exact_header(self):
        title="有关金融试点实施方案的通知"
        body=["地方金融机构持续探索服务创新，完善风险管理制度，围绕融资服务工作开展试点。",
              "支持符合条件的金融机构审慎开展业务，具体范围和实施方式均以有关部门批准为准，后续还需要完善公开的实施条件。"]
        with_header=["发文机关：财政部",title,"发文字号：财金〔2026〕123号"]+body
        out=detail(with_header)
        self.assertEqual(out.get("document_identity",{}).get("docket"),"财金〔2026〕123号")
        self.assertEqual(out["document_identity"]["issuer"],"财政部")
        self.assertNotIn("document_identity",detail(body+["参考财金〔2026〕123号文件有关要求。"]))
        self.assertNotIn("document_identity",detail([title,"财金〔2026〕123号"]+body))
        self.assertNotIn("document_identity",detail(["财政部",title,"财金〔2026〕123号"]+body))
    def test_multiple_independent_policy_clauses(self):
        ps=["政策关注金融业营商环境建设。支持金融机构完善多层次融资服务。地方部门详细制定服务方案。",
            "鼓励金融机构探索交易数据增信。推动金融业形成新的风险共担机制。推动公共服务规范化与数字化管理。",
            "引导符合条件的企业参与试点。建立适配产业融资需求的服务机制。做好服务业融资需求的定期调查工作。"]
        out=detail(ps)
        self.assertTrue(any(s["kind"]=="mechanism_2" for s in out["sections"]),out)
        self.assertLessEqual(sum(len(s["text"]) for s in out["sections"] if s["excerpt"]),MAX_TOTAL_EXCERPT)
        self.assertLessEqual(len(out["sections"]),6)
        self.assertEqual(out["status"],"ready")
    def test_curated_named_actor_not_broader_total(self):
        title="本地发布甲乙制药央地协同科创债案例"
        ps=["本地累计募集资金717.52亿元，科技企业融资支撑体系不断完善，甲乙制药等企业共同参与相关工作，相关机构持续推进科技金融创新。",
            "甲乙制药科创债发行规模为3.6亿元。地方担保机构通过合作安排提供增信。",
            "甲乙制药拟开展后续融资，符合条件的企业可以申请有关金融服务。相关工作需严格遵守风险管理要求。"]
        out=detail(ps,title=title)
        rendered=json.dumps(out,ensure_ascii=False)
        self.assertNotIn("717.52亿元",rendered)
        self.assertIn("3.6亿元",rendered)
        self.assertIn("scope_note",out)
    def test_condition_label_and_no_dangling_scope(self):
        ps=["金融消费规范明确投诉人应当客观、理性反映诉求，金融机构应当建立健全投诉处理制度，相关安排不构成准入资格要求。",
            "鼓励企业面向物流追踪、共同配送等场景，开发多样化金融数据服务产品，推动行业形成真实有效的融资需求管理机制。"]
        out=detail(ps)
        self.assertFalse(any("鼓励企业面向物流追踪、共同配送等场景" in s["text"] for s in out["sections"]),out)
        for s in out["sections"]:
            if s["kind"].startswith("condition"):
                self.assertIn("非资格认定",s["label"])
                self.assertIn("行为要求",s["label"])
        self.assertTrue(any(s["kind"]=="condition" for s in out["sections"]),out)
    def test_json_serializable(self):
        json.dumps(detail(["财政政策专业文本需要足够正文才能核查。"]))

if __name__=="__main__":unittest.main()
