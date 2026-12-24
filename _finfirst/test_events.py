import json, unittest
from datetime import datetime
from pathlib import Path
from events import *
ROOT=Path(__file__).resolve().parent
NOW=datetime.fromisoformat('2026-12-23T12:00:00+08:00')
def row(u,title='相同标题不意味着相同事件',day='2026-12-22',src='某来源'):
    return ['金融','案例',day,title,'测试摘要','测试线索',src,u]
def quality(rows):
    return {r[7]:dict(date_status='confirmed',publication_date=r[2],link_status='direct_verified') for r in rows}
def index(rows,old=None,q=None,aliases=None,related=None,review=None,seen=None,now=NOW):
    return build_event_index(old or {},rows,q or quality(rows),aliases or {},related or {},review or {},seen or set(),now)
def event_for(f,u):
    return f['reports'][f['report_url_index'][u]]['event_id']
class Events(unittest.TestCase):
    def test_fixed_gold_pairs(self):
        review=json.loads((ROOT/'event_review.json').read_text(encoding='utf8'))
        gold=json.loads((ROOT/'event_gold.json').read_text(encoding='utf8'))['pairs']
        byurl={entry['url']:row(entry['url'],entry['title'],entry['date'],entry['source']) for p in gold for entry in (p['left'],p['right'])}
        f=index(list(byurl.values()),review=review)
        self.assertGreaterEqual(len(gold),20)
        for i,p in enumerate(gold):
            with self.subTest(i=i,reason=p['reason']):
                a,b=(event_for(f,p[side]['url']) for side in ('left','right'))
                self.assertEqual(a==b,p['label']=='same')
        # Five expressly reviewed groups; policy relationship does not imply equality.
        self.assertEqual(sum(e['review_status']=='explicit' for e in f['events']),5)
        self.assertTrue(all(r['from']!=r['to'] for r in f['event_relations']))
    def test_identical_titles_not_merged(self):
        rows=[row('https://example.invalid/a'),row('https://example.invalid/b')]
        f=index(rows);self.assertNotEqual(event_for(f,rows[0][7]),event_for(f,rows[1][7]))
    def test_new_actual_observation_and_rescan(self):
        a=row('https://example.invalid/a',day='2026-12-20')
        observed=datetime.fromisoformat('2026-12-23T12:04:17+08:00').isoformat()
        f=build_event_index({},[a],quality([a]),{},{},{},{a[7]},NOW,observed_at={a[7]:observed})
        r=f['reports'][report_id(a[7])]
        self.assertEqual(r['published_date'],'2026-12-20')
        self.assertEqual(r['first_seen_date'],'2026-12-23')
        self.assertEqual(r['first_seen_at'],observed)
        old=dict(f,rows=[a])
        nextf=index([a],old=old,seen={a[7]},now=datetime.fromisoformat('2026-12-24T09:00:00+08:00'))
        rr=nextf['reports'][report_id(a[7])]
        self.assertEqual(rr['first_seen_at'],r['first_seen_at'])
        self.assertEqual(event_for(f,a[7]),event_for(nextf,a[7]))
    def test_migrate_existing_unknown_even_if_reobserved(self):
        a=row('https://example.invalid/a')
        f=index([a],old={'rows':[a]},seen={a[7]})
        self.assertIsNone(f['quality'][a[7]]['first_seen_at'])
        self.assertEqual(f['events'][0]['first_seen_basis'],'unknown')
    def test_old_event_new_member_does_not_become_new_event(self):
        a=row('https://example.invalid/a');b=row('https://example.invalid/b')
        old=dict(index([a]),rows=[a])
        reviewed={'groups':[{'id':'checked','title':'确认为同事件','match_urls':[a[7],b[7]],'sources':[]}]}
        f=index([a,b],old=old,review=reviewed,seen={b[7]})
        e=f['events'][0];self.assertEqual(len(f['events']),1)
        self.assertIsNone(e['first_seen_at'])
        self.assertEqual(e['earliest_observed_at'],NOW.isoformat())
        self.assertEqual(f['quality'][b[7]]['first_seen_basis'],'observed')
        self.assertEqual(f['event_id_aliases'][singleton_id(a[7])],e['event_id'])
        self.assertEqual(f['event_id_aliases'][singleton_id(b[7])],e['event_id'])
        again=index([b,a],old=dict(f,rows=[a,b]),review=reviewed)
        self.assertEqual(again['events'],f['events'])
    def test_alias_keeps_original_report_date_and_saved_event(self):
        a=row('https://example.invalid/a',day='2026-12-18')
        b=row('https://news.google.com/rss/articles/xyz',day='2026-12-22')
        old=dict(index([b]),rows=[b])
        f=index([a],old=old,aliases={b[7]:a[7]},related={a[7]:[b]},seen=set())
        e=f['events'][0];self.assertEqual(e['review_status'],'alias_only')
        self.assertEqual(e['alias_count'],1);self.assertEqual(e['publisher_link_count'],1)
        self.assertEqual(f['reports'][report_id(b[7])]['reported_date'],'2026-12-22')
        self.assertEqual(f['reports'][report_id(a[7])]['published_date'],'2026-12-18')
        self.assertEqual(event_for(f,b[7]),event_for(f,a[7]))
        self.assertEqual(f['event_id_aliases'][singleton_id(b[7])],e['event_id'])
        self.assertIsNone(e['first_seen_at'])
    def test_explicit_source_metadata_not_independent_count(self):
        a=row('https://example.invalid/a')
        b='https://example.invalid/b'
        g={'groups':[{'id':'official','title':'政策','match_urls':[a[7]],'event_date':'2026-12-09','event_date_basis':'文件制发日，非网页发布日','sources':[{'url':a[7],'role':'official_origin','source':'发文机构','published_at':'2026-12-23'},{'url':b,'role':'repost','source':'同站另入口'}]}]}
        f=index([a],review=g);e=f['events'][0]
        self.assertEqual(e['link_count'],2);self.assertIsNone(e['independent_source_count']);self.assertEqual(e['event_date_basis'],'文件制发日，非网页发布日')
        self.assertEqual(f['reports'][report_id(b)]['role'],'repost');self.assertIsNone(f['reports'][report_id(b)]['published_date'])
    def test_conflicting_review_does_not_transitively_merge(self):
        a,b,c=[row('https://example.invalid/'+x) for x in 'abc']
        g={'groups':[{'id':'a','match_urls':[a[7],b[7]]},{'id':'b','match_urls':[b[7],c[7]]}]}
        f=index([a,b,c],review=g)
        self.assertEqual(event_for(f,a[7]),event_for(f,b[7]))
        self.assertNotEqual(event_for(f,b[7]),event_for(f,c[7]))
    def test_context_only_relationship_and_distinct_stage(self):
        review=json.loads((ROOT/'event_review.json').read_text(encoding='utf8'))
        g=next(x for x in review['groups'] if 'jiaozhou' in x['id'])
        a=row(g['match_urls'][0],src='真实地区案例')
        f=index([a],review=review)
        self.assertEqual(len([e for e in f['events'] if not e['context_only']]),1)
        self.assertEqual(len(f['context_sources']),2)
        self.assertEqual(len(f['quality']),1)
        self.assertTrue(any(r['relation']=='policy_context' for r in f['event_relations']))
        proposed=next(x for x in f['events'] if '公示' in x['title'])
        official=next(x for x in f['events'] if '名单' in x['title'] and x['context_only'])
        self.assertNotEqual(proposed['event_id'],official['event_id'])
        rr=f['reports'][official['primary_report_id']]
        self.assertEqual(rr['published_date'],'2026-12-17');self.assertEqual(rr['document_date'],'2026-12-14')
        self.assertIsNone(rr['first_seen_at'])
        self.assertNotIn(rr['url'],f['quality'])
    def test_pure_migration_never_does_new_discovery(self):
        r=row('https://example.invalid/a')
        f=index([r],old={'rows':[r]})
        self.assertEqual(f['quality'][r[7]]['first_seen_basis'],'unknown')
        self.assertIsNone(f['quality'][r[7]]['first_seen_date'])
if __name__=='__main__':unittest.main()
