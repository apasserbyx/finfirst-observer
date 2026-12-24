import unittest, xml.etree.ElementTree as ET
from datetime import datetime
from unittest.mock import patch
from tempfile import TemporaryDirectory
import sys
from collect import *
NOW=datetime.fromisoformat('2026-12-23T12:00:00+08:00')
T='全国首笔金融创新贷款在本地落地'
def item(link='https://www.stcn.com/article/1.html', title=T, description='金融机构面向产业客户发放绿色贷款，用于符合条件的项目融资及企业后续生产运营支出。', date='Wed, 23 Dec 2026 01:00:00 GMT'):
    e=ET.Element('item')
    for k,v in {'title':title,'link':link,'description':description,'pubDate':date,'source':'证券时报'}.items():ET.SubElement(e,k).text=v
    return e
class Intake(unittest.TestCase):
    def test_scope(self):
        for claim in ('全国首例','国内首个','全球首单','全国首批','填补空白','突破性改革','可复制推广经验'):self.assertEqual(classify(claim+'金融创新贷款')[1],claim)
        self.assertFalse(classify('全国首个足球赛事试点'))
        self.assertFalse(classify('银行业务正常运行'))
    def test_url(self):
        self.assertFalse(host_of('javascript:alert(1)'))
        self.assertFalse(host_of('https://mof.gov.cn:8888/a'))
        self.assertFalse(host_of('https://mof.gov.cn@localhost/a'))
        self.assertFalse(source_for('https://mof.gov.cn.evil.test/a'))
        self.assertEqual(source_for('https://nb.mof.gov.cn/a')['category'],'中央机构')
        self.assertEqual(source_for('https://jrj.sh.gov.cn/a')['category'],'地方政府')
    def test_source_summary(self):
        r,q=parse(item(),'Google',None,NOW)
        self.assertEqual(r[4],MISSING)
        self.assertEqual(q['link_status'],'publisher_unverified')
        rss=source_for('https://www.chinanews.com.cn/cj/a')
        r,q=parse(item(link='https://www.chinanews.com.cn/cj/a'),'RSS',rss,NOW)
        self.assertEqual(q['summary_status'],'source_excerpt')
        self.assertNotEqual(q['link_status'],'direct_verified')
    def test_summary_keeps_complete_source_sentence(self):
        source=source_for('https://www.chinanews.com.cn/cj/a')
        description='金融机构面向产业客户发放绿色贷款，用于符合条件项目的融资需求。相关业务已经完成实际放款并进入运营。'
        r,q=parse(item(link='https://www.chinanews.com.cn/cj/a',description=description),'RSS',source,NOW)
        self.assertEqual(r[4],'金融机构面向产业客户发放绿色贷款，用于符合条件项目的融资需求。')
        self.assertEqual(q['summary_status'],'source_excerpt')
    def test_collection_time_is_attached_to_observed_feed_item(self):
        source_item=item()
        mark_observed([(source_item,'Google',None)])
        _,q=parse(source_item,'Google',None,NOW)
        stamp=datetime.fromisoformat(q['_observed_at'])
        self.assertIsNotNone(stamp.tzinfo)
        self.assertEqual(stamp.utcoffset(),NOW.utcoffset())
    def test_old_no_regression(self):
        r,q=parse(item(),'Google',None,NOW)
        r[4]='政府和银行联合开展创新项目；通过专项金融机制提供支持。'
        q['summary_status']='legacy'
        r2,q2=parse(item(link='https://news.google.com/rss/articles/123'),'Google',None,NOW)
        rows,quality=merge({'rows':[r],'quality':{r[7]:q}},[(r2,q2)],NOW)
        self.assertEqual(len(rows),2);self.assertIn(r,rows)
    def test_enrich_no_wrong_page(self):
        r,q=parse(item(),'Google',None,NOW)
        class Headers(dict):
            def get_content_charset(self):return 'utf-8'
        h=Headers({'Content-Type':'text/html'})
        wrong='<html><title>登录页面</title><p>这里是金融产品介绍详情和相关新闻列表，官方网站欢迎访问和浏览其他产品新闻信息。</p></html>'
        with patch('collect.get_public',return_value=(wrong.encode(),r[7],h)):
            _,status=enrich(r,q.copy(),NOW);self.assertNotEqual(status['link_status'],'direct_verified')
        good='<html><title>'+T+' - 证券时报</title><p>本地银行已向产业客户实际发放绿色贷款，项目融资额度与资金用途由项目方依照公开材料披露。银行表示将继续支持科创企业。</p></html>'
        with patch('collect.get_public',return_value=(good.encode(),r[7],h)):
            _,status=enrich(r,q.copy(),NOW);self.assertEqual(status['link_status'],'direct_verified');self.assertEqual(status['summary_status'],'source_excerpt')
    def test_enrich_uses_article_metadata_and_complete_body_sentence(self):
        r,q=parse(item(),'Google',None,NOW)
        class Headers(dict):
            def get_content_charset(self):return 'utf-8'
        h=Headers({'Content-Type':'text/html'})
        body=('<html><head><title>'+T+' - 证券时报</title><script type="application/ld+json">'
              '{"@type":"NewsArticle","datePublished":"2026-12-22T09:30:00+08:00"}'
              '</script></head><body><nav><p>金融市场相关导航文本不应成为正文摘要内容。</p></nav>'
              '<article><p>本地银行已向产业客户实际发放绿色贷款，项目融资额度与资金用途由项目方依照公开材料披露。'
              '银行表示将继续支持科创企业。</p></article></body></html>')
        with patch('collect.get_public',return_value=(body.encode(),r[7],h)):
            result,status=enrich(r,q.copy(),NOW)
        self.assertEqual(result[2],'2026-12-22')
        self.assertEqual(status['publication_date'],'2026-12-22')
        self.assertTrue(result[4].endswith('。'))
        self.assertNotIn('银行表示将继续支持科创企业',result[4])
        self.assertNotIn('导航',result[4])
    def test_legacy_missing(self):
        r,q=parse(item(),'Google',None,NOW)
        r[4]='标题导读 · 金融领域全国首单报道，关注首创的业务范围、实施机构和落地条件。'
        rows,qual=merge({'rows':[r]},[],NOW)
        self.assertEqual(rows[0][4],MISSING)
        self.assertEqual(qual[r[7]]['summary_status'],'missing')
    def test_index(self):
        src=source_for('https://jrj.sh.gov.cn/ZXYW178/index.html')
        ix=PublicIndex('https://jrj.sh.gov.cn/ZXYW178/index.html',src)
        ix.feed('<a href="/ZXYW178/20261222/abcdef.html">全国首笔金融创新贷款在本地顺利落地</a><a href="https://evil.test/20261222/a">全国首单金融创新</a>')
        self.assertEqual(len(ix.items),1)
        self.assertEqual(parse(ix.items[0],'INDEX',src,NOW)[1]['link_status'],'publisher_unverified')
    def test_narrow_aliases(self):
        r,q=parse(item(link='https://news.google.com/rss/articles/123'),'Google',None,NOW)
        dest=r.copy();dest[7]='https://www.stcn.com/article/1.html'
        direct=r.copy();direct[7]='https://www.yicai.com/brief/123.html'
        old=r.copy();old[2]='2025-12-23';old[7]='https://news.google.com/rss/articles/old'
        c={'rows':[dest],'alias_patterns':{dest[7]:'全国首笔金融创新贷款'},'alias_date_window_days':3}
        quality={a[7]:dict(q) for a in (r,dest,direct,old)}
        quality[dest[7]]['link_status']='direct_verified'
        unresolved,*_=apply_reviewed_aliases([r,dest,direct,old],quality,c)
        self.assertEqual(len(unresolved),4)
        c['exact_aliases']={r[7]:dest[7]}
        rows,qs,aliases,rel=apply_reviewed_aliases([r,dest,direct,old],quality,c)
        self.assertEqual(rows,[dest,direct,old]);self.assertEqual(aliases,{r[7]:dest[7]})
        self.assertEqual(rel[dest[7]],[r])
        self.assertEqual(apply_reviewed_aliases(rows,qs,c,aliases)[2],aliases)
    def test_history_date_types(self):
        r,q=parse(item(),'Google',None,NOW)
        q=date_metadata(r,legacy_quality(r));self.assertEqual(q['date_status'],'unconfirmed');self.assertIsNone(q['publication_date'])
        year=r.copy();year[2]='2022';self.assertEqual(date_metadata(year,legacy_quality(year))['date_status'],'year_only')
        absent=r.copy();absent[2]='';self.assertEqual(date_metadata(absent,legacy_quality(absent))['date_status'],'unknown')
        self.assertIsNone(q['updated_date']);self.assertEqual(q['content_type'],'case_report')
    def test_source_date_and_aggregation(self):
        src=source_for('https://www.chinanews.com.cn/cj/a')
        r,q=parse(item(link='https://www.chinanews.com.cn/cj/a'),'RSS',src,NOW)
        self.assertEqual(q['date_status'],'confirmed');self.assertEqual(q['publication_date'],'2026-12-23')
        r,q=parse(item(),'Google',None,NOW)
        self.assertEqual(q['date_status'],'unconfirmed');self.assertIsNone(q['publication_date'])
        src=source_for('https://jrj.sh.gov.cn/ZXYW178/index.html')
        index=PublicIndex('https://jrj.sh.gov.cn/ZXYW178/index.html',src)
        index.feed('<a href="/ZXYW178/20261221/abcdef.html">全国首笔金融创新贷款在本地落地 [2026-12-22]</a>')
        r,q=parse(index.items[0],'INDEX',src,NOW);self.assertEqual(q['publication_date'],'2026-12-22')
    def test_preserve_confirmed_date(self):
        src=source_for('https://www.chinanews.com.cn/cj/a');link='https://www.chinanews.com.cn/cj/a'
        old,q=parse(item(link=link,date='Tue, 22 Dec 2026 01:00:00 GMT'),'RSS',src,NOW)
        new,nq=parse(item(link=link,title=T+'（更新稿）'),'RSS',src,NOW)
        rs,quality=merge({'rows':[old],'quality':{old[7]:q}},[(new,nq)],NOW)
        self.assertEqual(len(rs),1);self.assertEqual(rs[0][2],'2026-12-22');self.assertEqual(quality[link]['publication_date'],'2026-12-22')
        self.assertIsNone(quality[link]['updated_date'])
    def test_no_reprint_or_rescan_promoted(self):
        src=source_for('https://www.chinanews.com.cn/cj/a');link='https://www.chinanews.com.cn/cj/a'
        old,q=parse(item(link=link,date='Tue, 22 Dec 2026 01:00:00 GMT'),'RSS',src,NOW)
        new,nq=parse(item(link='https://www.chinanews.com.cn/cj/b'),'RSS',src,NOW)
        rs,quality=merge({'rows':[old],'quality':{old[7]:q}},[(new,nq)],NOW)
        self.assertEqual(len(rs),2);self.assertIn(old,rs);self.assertEqual(quality[link]['publication_date'],'2026-12-22')
        old2,q2=parse(item(link='https://news.google.com/rss/articles/x',date='Tue, 22 Dec 2026 01:00:00 GMT'),'Google',None,NOW)
        new2,nq2=parse(item(link=old2[7]),'Google',None,NOW)
        rs,quality=merge({'rows':[old2],'quality':{old2[7]:q2}},[(new2,nq2)],NOW)
        self.assertEqual(rs[0][2],'2026-12-22');self.assertEqual(quality[old2[7]]['reported_date'],'2026-12-22');self.assertIsNone(quality[old2[7]]['publication_date'])
    def test_policy_notice_publication_vs_document_date(self):
        seeded=json.loads((BASE/'verified_cases.json').read_text(encoding='utf8'))
        r=next(x for x in seeded['rows'] if '1410783' in x[7])
        q=date_metadata(r,seeded['quality'][r[7]])
        self.assertEqual(r[2],'2026-12-23');self.assertEqual(q['publication_date'],'2026-12-23')
        self.assertEqual(q['document_date'],'2026-12-09');self.assertIsNone(q['updated_date'])
        self.assertEqual(q['date_kind'],'publication');self.assertEqual(q['content_type'],'policy_document')
        nextrow=r.copy();nextrow[2]='2026-12-24';nextq=dict(q,publication_date='2026-12-24',document_date=None)
        rr,qq=preserve_date(r,q,nextrow,nextq)
        self.assertEqual(rr[2],'2026-12-23');self.assertEqual(qq['publication_date'],'2026-12-23');self.assertEqual(qq['document_date'],'2026-12-09');self.assertIsNone(qq['updated_date'])
    def test_health_partial_and_prior_failures(self):
        src=source_for('https://jrj.sh.gov.cn/ZXYW178/index.html')
        jobs=[('https://jrj.sh.gov.cn/ZXYW178/index.html','INDEX',src),('query site:sh.gov.cn','Google',src)]
        h=initialize_health(jobs,{},True)
        d,g=[h[channel_for(job)['id']] for job in jobs]
        record_channel(d,NOW,False);record_channel(g,NOW,True,5,1)
        total=group_channels(list(h.values()));self.assertEqual(total['status'],'partial');self.assertEqual(total['verified'],0)
        ss=next(x for x in sources_from_health(h) if x['name']==src['name']);self.assertEqual(ss['direct']['status'],'error');self.assertEqual(ss['discovery']['status'],'ok')
        n=initialize_health(jobs,{'channels':list(h.values())},True);d2=n[d['id']]
        self.assertEqual(d2['status'],'not_checked');self.assertEqual(d2['consecutive_failures'],1)
        self.assertIsNone(d2['last_success_at']);record_channel(d2,NOW,False);self.assertEqual(d2['consecutive_failures'],2)
        record_channel(d2,NOW,True,3,0);self.assertEqual(d2['consecutive_failures'],0);self.assertEqual(d2['last_success_at'],NOW.isoformat())
    def test_all_failure_keeps_snapshot(self):
        r,q=parse(item(),'Google',None,NOW)
        old={'schema_version':5,'rows':[r],'quality':{r[7]:q},'checked':'2026-12-22 08:00','feeds':2,'scanned':10,'aliases':{'old':'new'},'related':{},'events':[{'event_id':'old','first_seen_at':None}],'reports':{'old':{'url':r[7],'first_seen_at':None}},'event_id_aliases':{'prior':'old'},'event_relations':[]}
        job=('test','Google',None)
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/'feed.json';file.write_text(json.dumps(old),encoding='utf8')
            with patch('collect.jobs',return_value=iter([job])),patch('collect.read',return_value=(job,[],'error',0)),patch.object(sys,'argv',['collect.py','--file',str(file)]):
                main()
            result=json.loads(file.read_text())
            for k,v in old.items():self.assertEqual(result[k],v)
            self.assertEqual(result['scan']['status'],'failed');self.assertEqual(result['scan']['failed'],1)
            invalid=Path(tmp)/'invalid.json';invalid.write_text('{}')
            with patch('collect.jobs',return_value=iter([job])),patch('collect.read',return_value=(job,[],'error',0)),patch.object(sys,'argv',['collect.py','--file',str(invalid)]):
                with self.assertRaises(RuntimeError):main()
            self.assertEqual(invalid.read_text(),'{}')
    def test_exact_reviewed_alias_and_provenance(self):
        stage=json.loads((BASE/'verified_cases.json').read_text(encoding='utf8'))
        a,b=next(iter(stage['exact_aliases'].items()));r=next(x for x in stage['rows'] if x[7]==b)
        g=r.copy();g[7]=a;g[2]='2026-12-23';g[3]='unrelated title only curated exact URL resolves identity'
        q={a:legacy_quality(g),b:stage['quality'][b]}
        rows,_,aliases,related=apply_reviewed_aliases([g,r],q,stage)
        self.assertEqual(rows,[r]);self.assertEqual(aliases[a],b);self.assertEqual(related[b][0][2],'2026-12-23')
    def test_official_policy_index_bounded(self):
        src=source_for('https://www.ndrc.gov.cn/xxgk/zcfb/tz/')
        ix=PublicIndex('https://www.ndrc.gov.cn/xxgk/zcfb/tz/',src)
        ix.feed('<a href="/xxgk/zcfb/tz/202612/t20261223_1410783.html">关于开展数据赋能服务业扩能提质行动的通知</a><a href="/xxgk/zcfb/tz/202612/t20261222_1111111.html">一篇其他内容文章标题仅可计数</a>')
        self.assertEqual(ix.candidates,2);self.assertEqual(len(ix.items),1)
        r,q=parse(ix.items[0],'INDEX',src,NOW);self.assertEqual(r[1],'政策（待核）');self.assertEqual(q['content_type'],'case_report')
    def test_attachment_filename_is_not_summary(self):
        self.assertFalse(meaningful('《关于完善民营企业参与国家重大项目建设长效机制的实施方案》.pdf附件，见通知正文。','关于印发方案的通知'))
    def test_seed_history_exact_url_observation_excluded(self):
        seed=next(iter(HISTORICAL_SEED_URLS))
        self.assertEqual(len(HISTORICAL_SEED_URLS),8)
        self.assertTrue(HISTORICAL_SEED_URLS <= historical_seed_urls())
        seed_row=['金融','案例','2026-12-22',T,'摘要','线索','已有精选',seed]
        different=seed_row.copy();different[7]='https://www.stcn.com/article/other.html'
        qs={r[7]:legacy_quality(r) for r in (seed_row,different)}
        observed={seed,different[7]}-historical_seed_urls()
        result=build_event_index({},[seed_row,different],qs,{}, {},{},observed,NOW)
        self.assertIsNone(result['quality'][seed]['first_seen_at'])
        self.assertEqual(result['quality'][different[7]]['first_seen_basis'],'observed')
        with TemporaryDirectory() as tmp:
            seedfile=Path(tmp)/'seed.js';seedfile.write_text("const FINFIRST_SEED = [['title','https://www.stcn.com/article/new-seed.html']];",encoding='utf8')
            self.assertIn('https://www.stcn.com/article/new-seed.html',historical_seed_urls(seedfile))
            self.assertIn(seed,historical_seed_urls(seedfile))
    def test_date(self):
        self.assertIsNone(parse(item(date='Wed, 01 Dec 2021 01:00:00 GMT'),'Google',None,NOW))
if __name__=='__main__':unittest.main()
