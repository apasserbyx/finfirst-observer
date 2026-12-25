import json, unittest
from copy import deepcopy
from types import SimpleNamespace
from collections_view import build,render
from enrich import content_identity

A='https://example.org/a'; B='https://example.net/b'; C='https://example.com/c'
D='https://example.org/d'; E='https://example.net/e'
TITLE='同一个足够长度的金融新闻标题用于验证测试'
def fixture():
    rows=[]; quality={}; reports={}; events=[]
    for i,u in enumerate((A,B,C,D,E)):
        t=TITLE if i in (0,1) else f'第{i}个足够长度的不同金融报道标题用于测试'
        date='2026-12-23' if i==0 else '2026-12-24'
        rows.append(['金融','首例',date,t,'摘要','线索',f'出处{i}',u])
        quality[u]=dict(link_status='direct_verified',date_status='confirmed',publication_date=date,report_id=f'r{i}',event_id=f'e{i}')
        reports[f'r{i}']=dict(url=u,title=t,source=f'出处{i}',event_id=f'e{i}',role='publisher',date_status='confirmed',published_date=date,first_seen_basis='unknown')
        events.append(dict(event_id=f'e{i}',primary_report_id=f'r{i}',report_ids=[f'r{i}'],review_status='unreviewed',title=t))
    return dict(rows=rows,quality=quality,reports=reports,events=events,aliases={},event_relations=[])
def identity(hexchar='b'):
    return dict(version=1,sha256=hexchar*64,chars=600,paragraphs=3)
def record(u,ident):
    return dict(source_url=u,verified_final_url=u,link_status='direct_verified',status='ready',content_identity=ident)
class Collections(unittest.TestCase):
    def test_same_title_only_no_event_merge(self):
        f=fixture();old=deepcopy(f);p=build(f,{},{});g=p['groups'][0]
        self.assertEqual(f,old);self.assertEqual(g['kind'],'title_only');self.assertEqual(set(g['listing_urls']),{A,B})
        self.assertEqual({m['published_date'] for m in g['members']},{'2026-12-23','2026-12-24'})
        self.assertTrue(all(m['first_seen_date'] is None for m in g['members']))
        self.assertIn('不代表同一事件',render(p))
    def test_separate_relation_never_clustered(self):
        f=fixture();f['event_relations']=[dict(**{'from':'e0','to':'e1'})]
        p=build(f,{},dict(records={A:record(A,identity()),B:record(B,identity())}))
        self.assertNotIn(A,p['by_url']);self.assertNotIn(B,p['by_url'])
    def test_exact_body_same_content_different_titles(self):
        f=fixture();p=build(f,{},dict(records={C:record(C,identity()),D:record(D,identity()),E:record(E,identity('a'))}))
        g=next(g for g in p['groups'] if C in g['listing_urls'])
        self.assertEqual(set(g['listing_urls']),{C,D});self.assertEqual(g['kind'],'confirmed')
        self.assertIn('exact_body',g['evidence_basis']);self.assertNotIn(E,p['by_url'])
        self.assertTrue(any('同文入口' in m['label'] for m in g['members']))
    def test_explicit_events_never_merged_by_body_copy(self):
        f=fixture();f['events'][2]['review_status']=f['events'][3]['review_status']='explicit'
        p=build(f,{},dict(records={C:record(C,identity()),D:record(D,identity())}))
        self.assertNotIn(C,p['by_url']);self.assertNotIn(D,p['by_url'])
    def test_reviewed_group_preserves_multiple_rows_and_alias(self):
        f=fixture();f['events'][0]['review_status']='explicit';f['events'][0]['report_ids']+=['r2','x'];f['events'].pop(2)
        f['reports']['r2']['event_id']='e0';f['quality'][C]['event_id']='e0'
        f['reports']['r0']['role']='official_origin';f['reports']['r2']['role']='repost'
        u='https://news.google.com/link';f['reports']['x']=dict(url=u,event_id='e0',title='重复线索',source='聚合来源',is_alias=True,role='aggregator')
        f['aliases'][u]=A;p=build(f,{},{});g=next(x for x in p['groups'] if A in x['listing_urls'])
        self.assertEqual(g['kind'],'confirmed');self.assertEqual(set(g['listing_urls']),{A,C});self.assertIn(B,[r[7] for r in f['rows']])
        self.assertEqual(set(m['url'] for m in g['members']),{A,C,u});self.assertIn('官方发布',render(p));self.assertIn('不计独立佐证',render(p))
        self.assertEqual(p['by_url'][u],'e0')
    def test_xss_escaped(self):
        f=fixture();f['reports']['r0']['title']='<img src=x onerror=alert(1)>'
        f['reports']['r0']['source']='<script>evil()</script>'
        p=build(f,{},{});html=render(p)
        self.assertNotIn('<script>evil()',html);self.assertNotIn('<img src=x',html);self.assertIn('&lt;script&gt;',html)
    def test_fingerprint_exact_and_all_text_including_short_amount(self):
        paragraphs=[('金融业务真实内容'+chr(65+i))*30 for i in range(3)]
        x=SimpleNamespace(parts=[*paragraphs,'金额：100万元'],content_complete_candidate=True)
        y=SimpleNamespace(parts=[*paragraphs,'金额：200万元'],content_complete_candidate=True)
        self.assertNotEqual(content_identity(x)['sha256'],content_identity(y)['sha256'])
        self.assertEqual(content_identity(x),content_identity(x))
        self.assertIsNone(content_identity(SimpleNamespace(parts=paragraphs,content_complete_candidate=False)))
        self.assertIsNone(content_identity(SimpleNamespace(parts=['金融标题'],content_complete_candidate=True)))
if __name__=='__main__':unittest.main()
