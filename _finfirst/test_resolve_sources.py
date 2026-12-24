import unittest
from datetime import datetime,timedelta
from email.message import Message
from unittest.mock import patch
import resolve_sources as r
SRC={'name':'媒体甲','category':'财经媒体','domains':['example.com'],'exact_hosts':['news.example.com'],'article_paths':{'news.example.com':[r'/article/[0-9]+']},'aliases':['甲媒体'],'indexes':['https://news.example.com/latest']}
DATE='2026-12-23'
NOW=datetime.fromisoformat(DATE+'T18:00:00+08:00')
TITLE='某城市商业银行全国首笔绿色科技创新融资业务正式落地'
ORIGINAL='https://news.google.com/rss/articles/opaque'
URL='https://news.example.com/article/1'
ROW=['金融','全国首笔',DATE,TITLE,'暂无摘要','','甲媒体',ORIGINAL]
Q={'link_status':'aggregator'}
BODY='某城市商业银行全国首笔绿色科技创新融资业务正式落地，银行日前向科技企业提供绿色贷款融资服务。这一业务通过信用评价开展金融试点，企业按要求提交材料后可以申请融资，覆盖多个产业方向。'
def response(s,link,typ='text/html'):
    h=Message();h['Content-Type']=typ+'; charset=utf-8';return s.encode(),link,h
def article(title=TITLE,date=DATE,body=BODY):
    return '<html><head><meta property="article:published_time" content="'+date+'"></head><body><h1>'+title+'</h1><p>'+body+'</p></body></html>'
def index(links):
    return ''.join('<a href="'+u+'">'+t+' ['+d+']</a>' for u,t,d in links)
class ResolveTests(unittest.TestCase):
    def setUp(self):self.p=patch.object(r,'SOURCE_REGISTRY',[SRC]);self.p.start()
    def tearDown(self):self.p.stop()
    def fetch(self,html=article(),links=None,detail_error=False):
        links=links or [(URL,TITLE,DATE)]
        def f(u,permit,timeout=10):
            self.assertTrue(permit(u))
            if u==SRC['indexes'][0]:return response(index(links),u)
            if u.startswith('https://www.bing.com'):return response('<rss><channel></channel></rss>',u,'application/rss+xml')
            if detail_error:raise OSError('blocked')
            return response(html,u)
        return f
    def test_exact_original(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch())
        self.assertEqual(status,'verified');self.assertGreater(data['body_chars'],50)
        self.assertEqual(data['source_url'],URL);self.assertEqual(data['publication_date'],DATE)
    def test_title_difference(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch(article(TITLE.replace('某城市','另一城市'))))
        self.assertIsNone(data);self.assertEqual(reason,'title_mismatch')
    def test_date_conflict(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch(article(date='2026-12-22')))
        self.assertIsNone(data);self.assertEqual(reason,'date_mismatch')
    def test_no_body(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch(article(body='点击进入')))
        self.assertIsNone(data);self.assertEqual(reason,'body_too_short');self.assertEqual(hint['url'],URL)
    def test_restricted(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch(article(body='付费阅读')))
        self.assertIsNone(data);self.assertEqual(reason,'restricted')
    def test_unrelated_body_rejected(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch(article(body='金融政策指出国内多地区经济消费推广方案，新材料发展建立跨境支付方式以及其他投资服务管理。政策通知要求进行相关业务监管办理程序和流程，投资融资机构推进市场计划。')))
        self.assertIsNone(data);self.assertEqual(reason,'body_subject_mismatch')
    def test_two_same_title_urls_ambiguous(self):
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,self.fetch(links=[(URL,TITLE,DATE),(URL+'2',TITLE,DATE)]))
        self.assertIsNone(data);self.assertEqual(status,'ambiguous')
    def test_opaque_search_not_opened(self):
        calls=[]
        def f(u,permit,timeout=10):
            calls.append(u)
            if u==SRC['indexes'][0]:return response('<html></html>',u)
            self.assertTrue(u.startswith('https://www.bing.com'));return response('<rss><channel><item><title>'+TITLE+'</title><link>'+ORIGINAL+'</link></item></channel></rss>',u)
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,f)
        self.assertIsNone(data);self.assertNotIn(ORIGINAL,calls)
    def test_failed_refresh_keeps_verified(self):
        feed={'rows':[ROW],'quality':{ORIGINAL:Q}}
        before=r.run(feed,{},NOW,fetch=self.fetch())
        after=r.run(feed,before,NOW+timedelta(days=45),fetch=self.fetch(detail_error=True))
        record=after['records'][ORIGINAL]
        self.assertEqual(record['status'],'verified');self.assertEqual(record['attempt_status'],'unavailable')
        self.assertEqual(record['first_verified_at'],before['records'][ORIGINAL]['first_verified_at'])
    def test_candidate_distinct_from_verified(self):
        feed={'rows':[ROW],'quality':{ORIGINAL:Q}}
        after=r.run(feed,{},NOW,fetch=self.fetch(detail_error=True))
        record=after['records'][ORIGINAL]
        self.assertEqual(record['candidate_url'],URL);self.assertNotEqual(record['status'],'verified');self.assertNotIn('source_url',record)
    def test_title_tokens_not_erased(self):
        self.assertFalse(r.same_title(TITLE,TITLE.replace('全国','全省'),SRC))
        self.assertTrue(r.same_title(TITLE,TITLE+' - 媒体甲',SRC))
        self.assertFalse(r.same_title(TITLE+'3.6亿元',TITLE+'36亿元',SRC))
    def test_robots_deny_and_cache(self):
        r._ROBOTS.clear()
        with patch.object(r,'get_public',return_value=response('User-agent: *\nDisallow: /article/','https://news.example.com/robots.txt','text/plain')) as get:
            self.assertFalse(r.permit_robots(URL));self.assertFalse(r.permit_robots(URL+'2'))
            self.assertEqual(get.call_count,1)
        r._ROBOTS.clear()
    def test_robots_network_failure_closed(self):
        r._ROBOTS.clear()
        with patch.object(r,'get_public',side_effect=OSError('unavailable')):
            self.assertFalse(r.permit_robots(URL))
        r._ROBOTS.clear()
    def test_budget_deferred_no_false_failure(self):
        feed={'rows':[ROW],'quality':{ORIGINAL:Q}}
        budget=r.Budget(maxwall=180,max_requests=0)
        def f(*args,**kwargs):
            budget.exhausted=True;raise r.BudgetExceeded()
        with patch.object(r,'_ACTIVE_BUDGET',budget):
            result=r.run(feed,{},NOW,fetch=f)
        self.assertEqual(result['stats']['status'],'budget_deferred')
        self.assertEqual(result['stats']['attempted'],0);self.assertEqual(result['stats']['deferred'],1)
        self.assertNotIn(ORIGINAL,result['records'])
    def test_sibling_date_in_item(self):
        parser=r.Links(SRC['indexes'][0])
        parser.feed('<li><a href="'+URL+'">'+TITLE+'</a><time datetime="'+DATE+'"></time></li><li><a href="'+URL+'2">另一报道</a><span class="date">2026-12-22</span></li>')
        parser.close()
        self.assertEqual(parser.items,[(URL,TITLE,DATE,'publication'),(URL+'2','另一报道','2026-12-22','publication')])
    def test_sibling_cannot_cross_item(self):
        parser=r.Links(SRC['indexes'][0])
        parser.feed('<li><a href="'+URL+'">'+TITLE+'</a></li><li><span class="date">'+DATE+'</span></li>')
        parser.close();self.assertEqual(parser.items,[(URL,TITLE,None,None)])
    def test_multiple_links_one_date_ambiguous(self):
        parser=r.Links(SRC['indexes'][0]);parser.feed('<li><a href="'+URL+'">'+TITLE+'</a><a href="'+URL+'2">另一文章</a><span class="date">'+DATE+'</span></li>');parser.close()
        self.assertTrue(all(x[2] is None and x[3]=='conflict' for x in parser.items))
    def test_conflicting_dates(self):
        parser=r.Links(SRC['indexes'][0]);parser.feed('<li><a href="'+URL+'">'+TITLE+'</a><time datetime="'+DATE+'"></time><span class="date">2026-12-22</span></li>');parser.close()
        self.assertEqual(parser.items[0][3],'conflict')
    def test_archive_date_is_not_publication_evidence(self):
        c={'url':URL,'date':DATE,'date_kind':'archive_day','method':'publisher_index'}
        data,reason=r.verify_candidate(ROW,Q,SRC,c,self.fetch(article(date='')))
        self.assertIsNone(data);self.assertEqual(reason,'publication_date_unknown')
        data,reason=r.verify_candidate(ROW,Q,SRC,c,self.fetch(article(date='2026-12-22')))
        self.assertIsNone(data);self.assertEqual(reason,'date_mismatch')
        data,reason=r.verify_candidate(ROW,Q,SRC,c,self.fetch())
        self.assertEqual(data['publication_date'],DATE)
    def test_restriction_reason_kept_by_cache(self):
        feed={'rows':[ROW],'quality':{ORIGINAL:Q}}
        for reason in ('robots_denied','robots_unavailable','restricted'):
            def f(*args,**kwargs):raise r.ReadFailure(reason)
            result=r.run(feed,{},NOW,fetch=f)
            self.assertEqual(result['records'][ORIGINAL]['reason_code'],reason)
    def test_challenge(self):
        data,reason=r.verify_candidate(ROW,Q,SRC,{'url':URL,'date':DATE},self.fetch(article(title='请完成人机验证',body='请完成安全验证')))
        self.assertIsNone(data);self.assertEqual(reason,'restricted')
    def test_search_empty_does_not_hide_publisher_denial(self):
        def f(u,permit,timeout=10):
            if u==SRC['indexes'][0]:raise r.ReadFailure('robots_denied')
            return response('<rss><channel></channel></rss>',u,'application/rss+xml')
        data,(status,reason,hint)=r.resolve(ROW,Q,SRC,f)
        self.assertIsNone(data);self.assertEqual(reason,'robots_denied')
if __name__=='__main__':unittest.main()
