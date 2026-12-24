import unittest,json
from coverage_metrics import BASELINE,build_metrics

U='https://www.mof.gov.cn/a.html'
V='https://news.google.com/rss/articles/x'
W='https://www.pbc.gov.cn/b.html'
T='2026-12-23T09:00:00+08:00'
S='2026-12-23T09:00:01+08:00'
E='2026-12-23T09:00:05+08:00'

def fixture():
    base={'source_commit':'test','original_counts':{'attemptable':1,'unsupported':0,'no_direct':1,'direct_verified':1},
          'records':[{'id':'a','url':U,'title':'a','original_link_status':'direct_verified'},
                     {'id':'b','url':V,'title':'b','original_link_status':'aggregator'}]}
    row=lambda u,t:['财经','政策','2026-12-23',t,'','','来源',u]
    feed={'rows':[row(U,'a'),row(V,'b'),row(U,'duplicate')],
          'quality':{U:{'link_status':'direct_verified'},V:{'link_status':'aggregator'}}}
    meta={'stats':{'attempted_at':T,'attempted':1},'generated_at':E}
    return base,feed,meta

class MetricsTest(unittest.TestCase):
    def test_real_baseline(self):
        f=json.loads(BASELINE.read_text())
        self.assertEqual(f['source_commit'],'47b2ef0225f804faffe6053a013de4d48ed7ea5a')
        self.assertEqual(len(f['records']),len({r['url'] for r in f['records']}));self.assertEqual(len(f['records']),92)
        groups={k:sum(r['original_group']==k for r in f['records']) for k in ['attemptable','unsupported','no_direct']}
        self.assertEqual(groups,{'attemptable':15,'unsupported':3,'no_direct':74})
    def test_resolver_read_not_structured(self):
        base,f,meta=fixture()
        c=dict(meta,records={V:dict(status='verified',source_url=W,verified_final_url=W,
                last_read_at=S,last_success_at=S,last_attempt_at=T,evidence='verified',date_evidence='publication',
                publication_date='2026-12-23',article_type='publisher_article',body_chars=200)})
        m=build_metrics(f,c,{},base,run_start=T)
        self.assertEqual(m['baseline']['total'],2);self.assertEqual(m['rolling']['total'],2)
        self.assertEqual(m['baseline']['readable_ever'],1);self.assertEqual(m['baseline']['readable_this_run'],1)
        self.assertEqual(m['baseline']['detail_readable_ever'],0)
        c['records'][V]['verified_final_url']=U
        self.assertEqual(build_metrics(f,c,{},base,run_start=T)['baseline']['readable_ever'],0)
    def test_enrich_body_without_detail(self):
        base,f,meta=fixture()
        row=dict(source_url=U,read_verified_final_url=U,title='a',article_type='publisher_article',
                 body_chars=200,status='insufficient',last_read_at=S,last_attempt_at=T,attempt_status='insufficient')
        d=dict(meta,records={U:row});x=build_metrics(f,{},d,base,run_start=T)['baseline']
        self.assertEqual(x['readable_this_run'],1);self.assertEqual(x['detail_readable_this_run'],0)
        d['records'][U]['last_attempt_at']='2026-12-22T09:00:00+08:00'
        x=build_metrics(f,{},d,base,run_start=T)['baseline']
        self.assertEqual(x['readable_ever'],1);self.assertEqual(x['readable_this_run'],0)
    def test_http_not_body_and_reason(self):
        base,f,meta=fixture()
        d=dict(meta,records={U:dict(last_attempt_at=T,last_http_success_at=S,reason_code='title_mismatch',attempt_status='failed')})
        x=build_metrics(f,{},d,base,run_start=T)['baseline']
        self.assertEqual(x['http_success_this_run'],1);self.assertEqual(x['readable_ever'],0)
        self.assertEqual(x['reason_counts']['title_mismatch'],1)
        self.assertEqual(sum(x['reason_counts'].values()),2)
    def test_same_target_not_double(self):
        base,f,meta=fixture()
        c=dict(meta,records={V:dict(status='verified',source_url=U,verified_final_url=U,
                last_read_at=S,last_success_at=S,last_attempt_at=T,evidence='verified',date_evidence='publication',
                publication_date='2026-12-23',article_type='publisher_article',body_chars=200)})
        d=dict(meta,records={U:dict(source_url=U,read_verified_final_url=U,title='a',article_type='publisher_article',
                 body_chars=200,status='insufficient',last_read_at=S,last_attempt_at=T,attempt_status='insufficient')})
        x=build_metrics(f,c,d,base,run_start=T)['baseline'];self.assertEqual(x['readable_ever'],1)
        self.assertEqual(x['reason_counts']['duplicate_target'],1)
        # Resolver-only read of the target must survive dedup even when the
        # first original reference itself did not supply the record.
        self.assertEqual(build_metrics(f,c,{},base,run_start=T)['baseline']['readable_ever'],1)
    def test_candidate_explicit_publisher_index_evidence(self):
        base,f,meta=fixture()
        title='全国首创经济金融试点项目正式启动并完成首笔融资'
        target='https://www.21jingji.com/article/20261223/herald/'+'a'*32+'.html'
        f['rows'][1][3]=title;f['rows'][1][6]='21世纪经济报道'
        cand=dict(candidate_url=target,candidate_method='publisher_index',candidate_date='2026-12-23',
                  candidate_title=title,candidate_source_name='21世纪经济报道',candidate_checked_at=S,
                  candidate_article_type='publisher_article',candidate_evidence='发布者自有栏目同标题同日',
                  reason_code='technical_error',last_attempt_at=T)
        def metrics(r):
            return build_metrics(f,dict(meta,records={V:r}),{},base,run_start=T)['baseline']
        good=metrics(cand)
        self.assertEqual(good['current_attemptable'],2);self.assertEqual(good['current_direct'],1)
        self.assertEqual(good['candidate_attemptable'],1);self.assertEqual(good['readable_ever'],0)
        for bad in [{'candidate_method':'search'},{'candidate_date':None},
                    {'candidate_date':'2026-12-22'},{'candidate_title':'另一主体不同标题'},
                    {'candidate_source_name':'东方财富'},{'candidate_url':target.replace('www.21jingji.com','www.pbc.gov.cn')},
                    {'candidate_url':'https://www.21jingji.com/'},{'candidate_evidence':None}]:
            self.assertEqual(metrics(dict(cand,**bad))['candidate_attemptable'],0,bad)
        # Distinct original references to the same candidate do not increase
        # the unique attemptable destination count.
        V2='https://news.google.com/rss/articles/y'
        newrow=list(f['rows'][1]);newrow[7]=V2;f['rows'].append(newrow)
        f['quality'][V2]={'link_status':'aggregator'}
        more=build_metrics(f,dict(meta,records={V:cand,V2:cand}),{},base,run_start=T)['rolling']
        self.assertEqual(more['total'],3);self.assertEqual(more['current_attemptable'],2)
        self.assertEqual(more['candidate_attemptable'],1)
    def test_archive_day_not_publication_and_robots_distinction(self):
        base,f,meta=fixture()
        title='全国首创经济金融试点项目正式启动并完成首笔融资'
        target='https://www.21jingji.com/article/20261223/herald/'+'a'*32+'.html'
        f['rows'][1][3]=title;f['rows'][1][6]='21世纪经济报道'
        cand=dict(candidate_url=target,candidate_method='publisher_date_index',candidate_date='2026-12-23',
                  candidate_date_kind='archive_day',candidate_publication_date=None,
                  candidate_title=title,candidate_source_name='21世纪经济报道',candidate_checked_at=S,
                  candidate_article_type='publisher_article',candidate_evidence='发布者归档日同标题',
                  reason_code='robots_unavailable',last_attempt_at=T)
        def metrics(r):
            return build_metrics(f,dict(meta,records={V:r}),{},base,run_start=T)
        good=metrics(cand)
        self.assertEqual(good['baseline']['candidate_attemptable'],1)
        self.assertEqual(good['baseline']['readable_ever'],0)
        self.assertEqual(good['baseline']['reason_counts']['robots_unavailable'],1)
        item=next(r for r in good['records']['baseline'] if r['url']==V)
        self.assertIsNone(item['candidate_publication_date'])
        self.assertEqual(item['candidate_archive_day'],'2026-12-23')
        denied=metrics(dict(cand,reason_code='robots_denied'))
        self.assertEqual(denied['baseline']['candidate_attemptable'],0)
        self.assertEqual(denied['baseline']['reason_counts']['robots_denied'],1)
        forged=metrics(dict(cand,candidate_publication_date='2026-12-23'))
        self.assertEqual(forged['baseline']['candidate_attemptable'],0)
    def test_stale_details_not_current_workflow(self):
        base,f,meta=fixture()
        d=dict(meta,records={U:dict(source_url=U,read_verified_final_url=U,title='a',
               article_type='publisher_article',body_chars=200,status='insufficient',
               last_read_at=S,last_attempt_at=T,attempt_status='insufficient')})
        old=build_metrics(f,{},d,base,run_start='2026-12-23T11:00:00+08:00')
        self.assertEqual(old['baseline']['readable_ever'],1)
        self.assertEqual(old['baseline']['readable_this_run'],0)
        self.assertEqual(old['baseline']['attempted_this_run'],0)
        unknown=build_metrics(f,{},d,base)
        self.assertFalse(unknown['run_known']);self.assertEqual(unknown['baseline']['readable_this_run'],0)
if __name__=='__main__':unittest.main()
