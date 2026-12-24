import copy
import unittest
from auto_links import document_groups


def example(url, issuer="中华人民共和国财政部", docket="财金〔2026〕12号"):
    return {
        "url": url, "title": "关于印发某方案的通知", "link_status": "direct_verified",
        "source_category": "中央机构", "content_type": "policy_document",
        "document_identity": {"issuer": issuer, "docket": docket, "verified": True,
            "origin": "publication_header", "role": "formal_publication",
            "issuer_evidence": "发文机关：" + issuer,
            "docket_evidence": "发文字号：" + docket}
    }


class AutoLinksTest(unittest.TestCase):
    def setUp(self):
        self.a = example("https://mof.gov.cn/a.html")
        self.b = example("https://www.gov.cn/b.html")

    def test_exact_and_stable(self):
        g = document_groups({"records": [self.a, self.b]})
        self.assertEqual(len(g), 1)
        self.assertEqual(g, document_groups([self.b, self.a]))
        self.assertEqual(g, document_groups({self.a["url"]: self.a, self.b["url"]: self.b}))
        self.assertTrue(g[0]["id"].startswith("doc_"))
        self.assertFalse(g[0]["independent_corroboration"])

    def test_missing_identity_or_singleton(self):
        self.b.pop("document_identity")
        self.assertEqual(document_groups([self.a, self.b]), [])

    def test_different_issuer(self):
        b = example("https://www.gov.cn/b.html", issuer="上海市财政局")
        self.assertEqual(document_groups([self.a, b]), [])

    def test_different_docket(self):
        b = example("https://www.gov.cn/b.html", docket="财金〔2026〕11号")
        self.assertEqual(document_groups([self.a, b]), [])

    def test_body_mentions_and_reposts(self):
        for key, value in [("origin", "body"), ("role", "repost"), ("verified", False),
                           ("issuer_evidence", "提到中华人民共和国财政部"),
                           ("docket_evidence", "该政策依据财金〔2026〕12号"),
                           ("docket", "12号")]:
            b = copy.deepcopy(self.b); b["document_identity"][key] = value
            self.assertEqual(document_groups([self.a, b]), [], (key, value))

    def test_explainer_and_unverified(self):
        for key, value in [("link_status", "publisher_unverified"),
                           ("source_category", "财经媒体"), ("content_type", "policy_explainer"),
                           ("role", "repost"), ("title", "政策解读：财金〔2026〕12号"),
                           ("url", "https://mof.gov.cn.bad.cn/b.html"),
                           ("url", "https://www.gov.cn@bad.cn/b.html")]:
            b = copy.deepcopy(self.b); b[key] = value
            self.assertEqual(document_groups([self.a, b]), [], (key, value))

    def test_aliases_not_independent(self):
        b = copy.deepcopy(self.a); b["url"] += "?source=other"
        self.assertEqual(document_groups([self.a, b]), [])
        b["url"] = "https://mof.gov.cn/another.html"
        g = document_groups([self.a, b])
        self.assertEqual(len(g), 1)
        self.assertFalse(g[0]["independent_corroboration"])

    def test_source_url_and_quality(self):
        b = copy.deepcopy(self.b)
        b["source_url"] = b.pop("url")
        b["quality"] = {key:b.pop(key) for key in ("source_category","link_status","content_type")}
        self.assertEqual(len(document_groups({"records":[self.a,b]})),1)
        b["source_url"] = "https://gov.cn/c.html"
        b["url"] = "https://gov.cn/d.html"
        self.assertEqual(document_groups([self.a,b]),[])

    def test_conflict_rejected(self):
        conflict = example(self.a["url"], docket="财金〔2026〕11号")
        self.assertEqual(document_groups([self.a, self.b, conflict]), [])


if __name__ == "__main__":
    unittest.main()
