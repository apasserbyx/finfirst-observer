import copy,unittest
from unittest.mock import patch
from coverage_bridge import overlay,valid_resolution
from enrich import eligible_rows, run
from test_enrich import row,feed_for,NOW,HEAD,page,detail
U='https://news.google.com/rss/articles/synthetic-fixture'
T='https://finance.sina.com.cn/tech/2026-12-23/doc-fake123.shtml'
TITLE='本地测试银行公布金融试点经营主体融资管理要求'
PUBLISHER='新浪财经'

def entry():return row(U,TITLE,PUBLISHER)
def cov():
    return dict(status='verified',source_url=T,verified_final_url=T,body_chars=96,article_type='publisher_article',
                last_read_at=NOW.isoformat(),title=TITLE,source=PUBLISHER,date_evidence='发布者栏目日期',
                publication_date='2026-12-23')
def feed(): 
    f=feed_for([entry()]);f['quality'][U]['link_status']='aggregator';return f

class Bridge(unittest.TestCase):
    def test_read_overlay_only_preserves_dates_ids_and_source_report(self):
        f=feed();old=copy.deepcopy(f);expanded,m=overlay(f,{'records':{U:cov()}})
        self.assertEqual(f,old);self.assertEqual(m,{T:U});self.assertEqual(len(expanded['rows']),2)
        self.assertEqual(expanded['rows'][-1][2],f['rows'][0][2]);self.assertEqual(eligible_rows(expanded)[0][0][0][7],T)
        dupe=copy.deepcopy(expanded);d,m2=overlay(dupe,{'records':{U:cov()}})
        self.assertEqual(len(d['rows']),2)
    def test_disallow_wrong_publisher_title_date_or_unfetched(self):
        for changes in [dict(source='凤凰网'),dict(source_url='https://news.example/info'),dict(title=TITLE+'第二批'),dict(publication_date='2026-12-22'),dict(body_chars=0),dict(status='candidate'),dict(article_type='navigation'),dict(verified_final_url='https://example.org')]:
            with self.subTest(changes=changes):self.assertFalse(valid_resolution(entry(),dict(cov(),**changes)))
    def test_http_200_without_body_not_counted_as_read(self):
        r=row();f=feed_for([r]);u=r[7]
        with patch('enrich.get_public',return_value=(('<title>'+r[3]+'</title><p>一行</p>').encode(),u,HEAD)):
            out=run(f,{},NOW,extractor=detail)['records'][u]
        self.assertEqual(out['last_error_code'],'no_public_body');self.assertEqual(out['last_http_success_at'],NOW.isoformat())
        self.assertFalse(out.get('last_read_at'));self.assertFalse(out.get('sections'))
    def test_formal_read_without_structured_fields_is_separate_evidence(self):
        r=row();f=feed_for([r]);u=r[7]
        with patch('enrich.get_public',return_value=(page(),u,HEAD)):
            rec=run(f,{},NOW,extractor=lambda *a:{'status':'insufficient','sections':[],'source_url':u})['records'][u]
        self.assertEqual(rec['read_verified_final_url'],u);self.assertGreaterEqual(rec['body_chars'],70)
        self.assertEqual(rec['article_type'],'publisher_article');self.assertIsNone(rec['first_detail_at'])
    def test_short_relevant_body_is_separate_from_unparsed_page(self):
        from coverage_metrics import reason_for
        r=row();f=feed_for([r]);u=r[7];hdr='<title>'+r[3]+'</title>'
        for paragraph, expected in [('金融主管部门发布试点通知。','body_too_short'),('未展开。','no_public_body')]:
            with patch('enrich.get_public',return_value=((hdr+'<p>'+paragraph+'</p>').encode(),u,HEAD)):
                rec=run(f,{},NOW,extractor=detail)['records'][u]
            self.assertEqual(rec['last_error_code'],expected)
            self.assertEqual(reason_for(rec,{},u,True,False),'body_not_extracted' if expected=='no_public_body' else expected)
    def test_source_access_failure_is_not_short_body(self):
        from resolve_sources import ReadFailure
        r=row();f=feed_for([r]);u=r[7]
        for code in ('robots_unavailable','robots_denied','restricted'):
            with patch('enrich.get_public',side_effect=ReadFailure(code)):
                rec=run(f,{},NOW,extractor=detail)['records'][u]
            self.assertEqual(rec['last_error_code'],code);self.assertFalse(rec.get('last_http_success_at'));self.assertFalse(rec.get('last_read_at'))
    def test_foreign_http_redirect_not_reportable(self):
        dat=cov();dat['verified_final_url']='https://evil.example/page'
        self.assertFalse(valid_resolution(entry(),dat))
if __name__=='__main__':unittest.main()
