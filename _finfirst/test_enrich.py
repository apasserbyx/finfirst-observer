import unittest, json
from unittest.mock import patch
from datetime import datetime, timedelta
from types import SimpleNamespace
from enrich import *
NOW=datetime.fromisoformat('2026-12-23T13:00:00+08:00')
TITLE='关于开展金融创新融资服务的通知'
def row(link='https://www.ndrc.gov.cn/a',title=TITLE,source='国家发展改革委',day='2026-12-23'):
    return ['金融','政策',day,title,'原摘要','参考',source,link]
def feed_for(rows):
    return dict(rows=rows,quality={r[7]:dict(link_status='direct_verified',content_type='policy_document') for r in rows},aliases={})
class Headers(dict):
    def get_content_charset(self):return 'utf-8'
HEAD=Headers({'Content-Type':'text/html; charset=utf8'})
def page(title=TITLE,body=None):
    body=body or '金融主管部门将在试点地区开展融资服务，鼓励合规机构完善信用评估与风险管理安排，按规定向有关部门报送真实数据和实施情况。各级相关部门应结合自身实际明确实施步骤和工作责任，确保金融风险可控。'
    return ('<html><head><title>'+title+'</title></head><body><nav><p>导航广告内容不进入正文</p></nav><article><h1>'+title+'</h1><p>'+body+'</p><p>进一步完善金融机构服务模式，提高融资便利性，同时落实各项业务管理和风险监测制度，确保相关政策措施有序实施。</p></article><footer><p>脚注版权不进入正文</p></footer></body></html>').encode()
def detail(*args):
    return {'status':'ready','sections':[{'label':'政策内容','text':'融资服务相关政策短摘录','locator':'采集正文候选段第1段','kind':'measure'}],'source_url':args[2],'method':'原文规则抽取'}

class Enrich(unittest.TestCase):
    def test_candidate_scope_and_exact_alias(self):
        rows=[row(),row(),row('https://news.google.com/rss/articles/x'),row('https://not-approved.example/a'),row('https://www.ndrc.gov.cn/alias'),row('https://www.ndrc.gov.cn/pending')]
        f=feed_for(rows);f['aliases']={rows[4][7]:rows[0][7]};f['quality'][rows[5][7]]['link_status']='unknown'
        candidates,unsupported,ineligible=eligible_rows(f)
        self.assertEqual([x[0][7] for x in candidates],[rows[0][7]])
        self.assertEqual(unsupported,1);self.assertGreaterEqual(ineligible,2)
    def test_body_cleanup_title_and_restriction(self):
        r=row();q=feed_for([r])['quality'][r[7]];src=source_for(r[7])
        with patch('enrich.get_public',return_value=(page(),r[7],HEAD)):
            doc,_=fetch_article(r,q,src,feed_for([r]))
            self.assertEqual(len(doc.parts),2);self.assertNotIn('脚注',' '.join(doc.parts));self.assertNotIn('导航',' '.join(doc.parts))
            self.assertTrue(candidates_have_body(doc.parts))
        with patch('enrich.get_public',return_value=(page('与原文毫不相关的另一条银行报道'),r[7],HEAD)):
            with self.assertRaisesRegex(ValueError,'title_not_matched'):fetch_article(r,q,src,feed_for([r]))
        with patch('enrich.get_public',return_value=(page(body='登录后查看全文 '+('金融服务办理信息。'*25)),r[7],HEAD)):
            with self.assertRaisesRegex(ValueError,'restricted_page'):fetch_article(r,q,src,feed_for([r]))
    def test_failure_retains_ready_and_timestamp(self):
        r=row();f=feed_for([r]);q=f['quality'][r[7]];src=source_for(r[7])
        with patch('enrich.get_public',return_value=(page(),r[7],HEAD)):
            first=attempt(r,q,src,f,{},NOW,detail)
        self.assertEqual(first['status'],'ready');self.assertEqual(first['first_detail_at'],NOW.isoformat())
        later=NOW+timedelta(days=15)
        with patch('enrich.get_public',side_effect=RuntimeError('private response payload')):
            second=attempt(r,q,src,f,first,later,detail)
        self.assertEqual(second['sections'],first['sections']);self.assertEqual(second['checked_at'],first['checked_at'])
        self.assertEqual(second['first_detail_at'],first['first_detail_at']);self.assertEqual(second['last_attempt_at'],later.isoformat())
        self.assertEqual(second['attempt_status'],'failed');self.assertNotIn('private response',json.dumps(second))
        self.assertFalse(due(second,later+timedelta(hours=2)));self.assertTrue(due(second,later+timedelta(hours=13)))
    def test_first_failure_and_insufficient(self):
        r=row();f=feed_for([r]);q=f['quality'][r[7]];src=source_for(r[7])
        with patch('enrich.get_public',side_effect=RuntimeError('blocked')):
            result=attempt(r,q,src,f,{},NOW,detail)
        self.assertEqual(result['status'],'insufficient');self.assertEqual(result['sections'],[])
        self.assertIsNone(result['first_detail_at']);self.assertEqual(result['attempt_status'],'failed')
        with patch('enrich.get_public',return_value=(page(),r[7],HEAD)):
            result=attempt(r,q,src,f,{},NOW,lambda *a:dict(status='insufficient',sections=[]))
        self.assertEqual(result['attempt_status'],'insufficient');self.assertIsNone(result['last_success_at'])
    def test_fair_limit_and_no_duplicate_publisher(self):
        rows=[row('https://www.ndrc.gov.cn/a'),row('https://www.ndrc.gov.cn/b'),row('https://www.mof.gov.cn/a'),row('https://www.stcn.com/a'),row('https://jrj.sh.gov.cn/a')]
        eligible,*_=eligible_rows(feed_for(rows))
        rec={rows[3][7]:dict(last_attempt_at=(NOW-timedelta(days=15)).isoformat(),status='ready',attempt_status='ok')}
        result,count=select(eligible,rec,NOW,limit=3)
        self.assertEqual(len(result),3);self.assertEqual(len({x[2]['name'] for x in result}),3)
        self.assertIn(rows[3][7],{x[0][7] for x in result});self.assertEqual(count,len(eligible))
    def test_repeat_does_not_change_first_detail(self):
        r=row();f=feed_for([r]);q=f['quality'][r[7]];src=source_for(r[7])
        with patch('enrich.get_public',return_value=(page(),r[7],HEAD)):
            first=attempt(r,q,src,f,{},NOW,detail)
            second=attempt(r,q,src,f,first,NOW+timedelta(days=15),detail)
        self.assertEqual(second['first_detail_at'],first['first_detail_at']);self.assertEqual(second['detail_updated_at'],first['detail_updated_at'])
    def test_run_preserves_ready_archive_when_all_sources_fail(self):
        r=row();f=feed_for([r])
        with patch('enrich.get_public',return_value=(page(),r[7],HEAD)):
            first=run(f,{},NOW,extractor=detail)
        self.assertEqual(first['stats']['succeeded'],1)
        self.assertEqual(first['coverage_started_at'],NOW.isoformat())
        self.assertEqual(first['document_groups'],[])
        self.assertEqual(run(f,first,NOW+timedelta(hours=1),extractor=detail),first)
        with patch('enrich.get_public',side_effect=RuntimeError('not available')):
            later=run(f,first,NOW+timedelta(days=15),extractor=detail)
        self.assertEqual(later['stats']['status'],'failed')
        self.assertEqual(later['records'][r[7]]['sections'],first['records'][r[7]]['sections'])
        self.assertEqual(later['records'][r[7]]['first_detail_at'],first['records'][r[7]]['first_detail_at'])
        self.assertEqual(later['coverage_started_at'],first['coverage_started_at'])
    def test_insufficient_not_counted_as_new_knowledge(self):
        r=row();f=feed_for([r])
        with patch('enrich.get_public',return_value=(page(),r[7],HEAD)):
            result=run(f,{},NOW,extractor=lambda *x:dict(status='insufficient',sections=[],source_url=x[2]))
        self.assertEqual(result['stats']['insufficient'],1);self.assertEqual(result['stats']['new_details'],0)
        self.assertIsNone(result['records'][r[7]]['first_detail_at'])
    def test_full_docket_prefix_not_same_year_serial(self):
        a='关于开展服务行动的通知（发改数据〔2026〕1801号）'
        b='关于开展服务行动的通知（财金〔2026〕1801号）'
        self.assertFalse(title_matches(a,b,True))
        self.assertTrue(title_matches(a,a+' - 国家发展改革委',True))
    def test_official_span_br_body_scope(self):
        r=row();f=feed_for([r]);q=f['quality'][r[7]];src=source_for(r[7])
        html=('<html><title>'+TITLE+'</title><body><div class="header"><span>无关导航</span></div><div class="article_con"><span>国家有关部门发布金融服务政策，要求各地区明确实施条件和办理流程，逐步完善风险监测机制，提高企业融资便利性。</span><br><span>有关机构应当持续完善信用评估方法，依法核查各项融资材料，并按规定报送确有依据的公开信息。</span><br><div class="attachment"><span>附件文件名不要混入正文。</span></div></div></body></html>').encode()
        with patch('enrich.get_public',return_value=(html,r[7],HEAD)):
            doc,_=fetch_article(r,q,src,f)
        self.assertTrue(candidates_have_body(doc.parts));self.assertNotIn('无关导航',' '.join(doc.parts));self.assertNotIn('附件文件名',' '.join(doc.parts))
    def test_reviewed_multi_entity_source_cannot_transfer_total(self):
        r=row('https://www.jnjrb.gov.cn/col/col92086/art/2026/art_bcd315f0c8041784b956294da0c6a72e.html')
        parts=['全市科技债募资717.52亿元，统计多个企业。','科兴制药发言介绍本期科创债的发行安排。','其他企业发布融资业务信息。']
        chosen,note=scoped_parts(r,parts)
        self.assertEqual(chosen,parts);self.assertIn('不能把整篇其他企业',note)
        ordinary,note=scoped_parts(row(),parts)
        self.assertEqual(ordinary,parts)
    def test_formal_identity_requires_explicit_original_metadata(self):
        r=row();q=feed_for([r])['quality'][r[7]];src=source_for(r[7]);doc=PublicArticle();doc.feed(page().decode())
        self.assertIsNone(formal_document_identity(doc,r,q,src))
        doc.meta={'发文机关':'国家发展改革委','发文字号':'发改数据〔2026〕1801号'}
        ident=formal_document_identity(doc,r,q,src)
        self.assertEqual(ident['docket'],'发改数据〔2026〕1801号');self.assertTrue(ident['verified'])
        wrong=r.copy();wrong[6]='某媒体转载'
        self.assertIsNone(formal_document_identity(doc,wrong,q,src))
if __name__=='__main__':unittest.main()
