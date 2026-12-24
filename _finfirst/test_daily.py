import json, unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from daily import *
from events import build_event_index, review_id

NOW=datetime.fromisoformat('2026-12-23T13:00:00+08:00')
OLD=datetime.fromisoformat('2026-12-22T12:00:00+08:00')
def mkrow(name,day='2026-12-23'):
    return ['金融','案例',day,name,'来源摘要。','线索','某发布者','https://example.invalid/'+name]
def mkfeed(day=None):
    rows=[];reports={};events=[];q={}
    def add(name,published,first=None,membership=None,previous=None,explicit=True,alias=False,context=False,role='publisher',verified=True,group=None):
        r=mkrow(name,published or '2026-12-22')
        rid='rp-'+name;eid='ev-'+(group or name)
        if not context and not alias:rows.append(r)
        reports[rid]=dict(report_id=rid,event_id=eid,url=r[7],title=name,source='源站',published_date=published,
                          reported_date=r[2],date_status='confirmed' if published else 'unconfirmed',
                          first_seen_at=first,first_seen_basis='observed' if first else 'unknown',
                          membership_first_seen_at=membership,membership_first_seen_basis='observed' if membership else 'unknown',
                          event_preexisting_at=previous,membership_verified=verified,role=role,evidence='真实核对的关系证据',
                          is_alias=alias,context_only=context,document_date='2026-12-09' if name=='policy' else None)
        q[r[7]]=dict(link_status='direct_verified' if verified else 'aggregator',summary_status='source_excerpt',content_type='policy_document' if name=='policy' else 'case_report')
        found=next((e for e in events if e['event_id']==eid),None)
        if found:found['report_ids'].append(rid)
        else:events.append(dict(event_id=eid,title=name,review_status='explicit' if explicit else 'unreviewed',report_ids=[rid],context_only=context,first_seen_basis='unknown'))
        return r
    day='2026-12-23';ts='2026-12-23T00:30:00+08:00';utc='2026-12-22T16:30:00+00:00';old='2026-12-22T09:00:00+08:00'
    add('policy',day,utc,ts,old,group='p')
    add('same-event-2',day,group='p')
    add('late-old', '2026-12-20',ts)
    add('unknown',None,ts,explicit=False)
    add('unknown-historical',None)
    add('new-proof','2026-12-21',None,ts,old)
    add('new-proof-first-observed','2026-12-20',ts,ts,old)
    add('weak-proof','2026-12-21',ts,ts,old,verified=False,explicit=False)
    add('reprint','2026-12-21',None,ts,old,role='repost')
    add('same-day-existing','2026-12-21',None,ts,ts)
    add('alias',day,ts,alias=True)
    add('context',day,ts,context=True)
    add('unreviewed-pub',day,explicit=False)
    add('old-only','2026-12-22')
    return dict(schema_version=5,checked='2026-12-23 12:00',scan=dict(status='partial',attempted_at='2026-12-23T12:05:00+08:00'),
                rows=rows,reports=reports,events=events,quality=q)

def mkdetailfeed():
    # Synthetic fixture URLs under actual configured publisher domains; no fetch.
    f=mkfeed()
    for name,new in [('policy','https://www.mof.gov.cn/test-policy.html'),('late-old','https://www.pbc.gov.cn/test-late.html')]:
        old='https://example.invalid/'+name
        for r in f['rows']:
            if r[7]==old:r[7]=new
        for r in f['reports'].values():
            if r['url']==old:r['url']=new
        f['quality'][new]=f['quality'].pop(old)
    return f

def detail_record(url, status, first, checked='2026-12-23T12:10:00+08:00'):
    return {'status':status,'source_url':url,'link_status':'direct_verified',
            'verified_final_url':url,'first_detail_at':first,'last_success_at':checked,
            'last_attempt_at':checked,'attempt_status':'ok','sections':[{'label':'机制','text':'合成样本',
            'locator':'抽取正文第1段','kind':'mechanism','source_url':url}]}

def ids(report,section):
    return {r['report_id'] for group in report['sections'][section] for r in group['reports']}

def render(d):return '<!doctype html><p>'+d['date']+'</p>'
def renderix(d):return '<!doctype html><p>'+str(len(d['dates']))+'</p>'

class Daily(unittest.TestCase):
    def test_bjt_publication_reprint_and_three_sections(self):
        f=mkfeed();validate_feed(f);d=build_report(f,'2026-12-23',NOW)
        self.assertEqual(ids(d,'published'),{'rp-policy','rp-same-event-2','rp-unreviewed-pub'})
        self.assertEqual(ids(d,'new_discoveries'),{'rp-late-old','rp-unknown','rp-weak-proof'})
        self.assertEqual(ids(d,'new_evidence'),{'rp-new-proof','rp-new-proof-first-observed'})
        self.assertEqual(d['counts']['publication_reports'],3);self.assertEqual(d['counts']['publication_events'],1)
        self.assertEqual(d['counts']['publication_groups'],2);self.assertEqual(d['counts']['new_event_groups'],0)
        self.assertEqual(d['counts']['progress_reports'],2);self.assertEqual(d['counts']['unknown_date_reports'],1)
        self.assertEqual(d['sections']['published'][0 if d['sections']['published'][0]['event_id']=='ev-p' else 1]['event_id'],'ev-p')
        p=next(r for g in d['sections']['published'] for r in g['reports'] if r['report_id']=='rp-policy')
        self.assertEqual(p['document_date'],'2026-12-09');self.assertEqual(p['published_date'],'2026-12-23')
        self.assertNotIn('rp-policy',ids(build_report(f,'2026-12-09',NOW),'published'))
        self.assertNotIn('rp-policy',ids(build_report(f,'2026-12-22',NOW),'new_discoveries'))
    def test_empty_day_and_invalid_date(self):
        d=build_report(mkfeed(),'2026-12-01',NOW)
        self.assertEqual(sum(len(v) for v in d['sections'].values()),0)
        self.assertEqual(d['kind'],'snapshot_reconstruction')
        with self.assertRaises(ValueError):build_report(mkfeed(),'2026-02-30',NOW)
    def test_failure_preserve_archives_and_no_time_churn(self):
        with TemporaryDirectory() as p:
            p=Path(p);f=mkfeed()
            first=generate(f,p,NOW,2,render_report=render,render_index=renderix)
            self.assertEqual(first['archive_dates'],2)
            files={x.relative_to(p).as_posix():x.read_bytes() for x in p.rglob('*') if x.is_file()}
            ran=generate(f,p,NOW.replace(hour=14),2,render_report=render,render_index=renderix)
            self.assertEqual(ran['changed'],0)
            self.assertEqual(files,{x.relative_to(p).as_posix():x.read_bytes() for x in p.rglob('*') if x.is_file()})
            bad=dict(f,scan={'status':'failed'})
            res=generate(bad,p,NOW.replace(hour=15),2,render_report=render,render_index=renderix)
            self.assertEqual(res['status'],'skipped_failed_feed')
            self.assertEqual(files,{x.relative_to(p).as_posix():x.read_bytes() for x in p.rglob('*') if x.is_file()})
            with self.assertRaises(ValueError):generate({},p,NOW,2,render_report=render,render_index=renderix)
            self.assertEqual(files,{x.relative_to(p).as_posix():x.read_bytes() for x in p.rglob('*') if x.is_file()})
    def test_late_publication_rebuilds_prior_day_no_deletion(self):
        f=mkfeed()
        with TemporaryDirectory() as p:
            p=Path(p);generate(f,p,NOW,2,render_report=render,render_index=renderix)
            generate(f,p,NOW,1,'2026-10-01',render_report=render,render_index=renderix)
            before=(p/'2026-12-22'/'data.json').read_bytes()
            # Late additional confirmed publication dated yesterday.
            r=mkrow('delayed','2026-12-22');f['rows'].append(r)
            f['quality'][r[7]]={'link_status':'direct_verified','summary_status':'source_excerpt'}
            f['reports']['rp-delayed']=dict(report_id='rp-delayed',event_id='ev-delayed',title='delayed',url=r[7],source='源站',
                  published_date='2026-12-22',date_status='confirmed',first_seen_at='2026-12-23T14:00:00+08:00',first_seen_basis='observed')
            f['events'].append(dict(event_id='ev-delayed',title='delayed',report_ids=['rp-delayed'],review_status='unreviewed'))
            generate(f,p,NOW.replace(hour=14),2,render_report=render,render_index=renderix)
            self.assertNotEqual(before,(p/'2026-12-22'/'data.json').read_bytes())
            self.assertIn('rp-delayed',ids(load_json(p/'2026-12-22'/'data.json'),'published'))
            self.assertIn('rp-delayed',ids(load_json(p/'2026-12-23'/'data.json'),'new_discoveries'))
            self.assertTrue((p/'2026-10-01'/'index.html').exists())
    def test_no_relation_time_no_progress_and_only_known_prior_day(self):
        f=mkfeed();r=f['reports']['rp-new-proof'];r['membership_first_seen_at']=None
        result=build_report(f,'2026-12-23',NOW)
        self.assertNotIn('rp-new-proof',ids(result,'new_evidence'))
        r.update(membership_first_seen_at='2026-12-23T08:00:00+08:00',event_preexisting_at='2026-12-23T07:00:00+08:00')
        self.assertNotIn('rp-new-proof',ids(build_report(f,'2026-12-23',NOW),'new_evidence'))
    def test_event_membership_date_only_actual_reviewed_additions(self):
        a=mkrow('a','2026-12-20');b=mkrow('b','2026-12-21')
        qa={a[7]:dict(date_status='confirmed',publication_date=a[2],link_status='direct_verified')}
        review={'groups':[dict(id='old',title='已审事件',match_urls=[a[7]],sources=[dict(url=a[7],role='official_origin',evidence='原来源')])]}
        base=build_event_index({},[a],qa,{}, {},review,{a[7]},OLD,record_memberships=True)
        old=dict(base,rows=[a])
        two={'groups':[dict(id='old',title='已审事件',match_urls=[a[7]],sources=[dict(url=a[7],role='official_origin',evidence='原来源'),dict(url=b[7],role='publisher',evidence='后来核证的新出处',published_at=b[2])])]}
        # New reviewed link not necessarily discovered by scanner: membership evidence independent.
        f=build_event_index(old,[a],qa,{}, {},two,set(),NOW,record_memberships=True)
        rb=next(r for r in f['reports'].values() if r['url']==b[7])
        self.assertIsNone(rb['first_seen_at']);self.assertEqual(rb['membership_first_seen_basis'],'observed')
        self.assertEqual(rb['membership_first_seen_at'],NOW.isoformat());self.assertEqual(rb['event_preexisting_at'],OLD.isoformat())
        frozen=build_event_index(old,[a],qa,{}, {},two,set(),NOW,record_memberships=False)
        self.assertIsNone(next(r for r in frozen['reports'].values() if r['url']==b[7])['membership_first_seen_at'])
        retried=build_event_index(dict(f,rows=[a]),[a],qa,{}, {},two,set(),NOW.replace(hour=14),record_memberships=True)
        self.assertEqual(next(r for r in retried['reports'].values() if r['url']==b[7])['membership_first_seen_at'],NOW.isoformat())
        e=next(x for x in f['events'] if x['event_id']==review_id('old'))
        self.assertEqual(e['event_known_at'],OLD.isoformat())
    def test_unconfirmed_new_link_does_not_refresh_empty_past(self):
        f=mkfeed()
        with TemporaryDirectory() as p:
            p=Path(p);generate(f,p,NOW,3,render_report=render,render_index=renderix)
            prior=(p/'2026-12-21'/'data.json').read_bytes()
            r=mkrow('new-unknown','2026-12-18');f['rows'].append(r)
            f['quality'][r[7]]={'link_status':'aggregator','summary_status':'missing'}
            f['reports']['rp-new-unknown']=dict(report_id='rp-new-unknown',event_id='ev-new-unknown',title='new unknown',url=r[7],source='源站',date_status='unconfirmed',first_seen_at='2026-12-23T13:30:00+08:00',first_seen_basis='observed')
            f['events'].append(dict(event_id='ev-new-unknown',title='new unknown',report_ids=['rp-new-unknown'],review_status='unreviewed'))
            generate(f,p,NOW.replace(hour=14),3,render_report=render,render_index=renderix)
            self.assertEqual(prior,(p/'2026-12-21'/'data.json').read_bytes())
            self.assertIn('rp-new-unknown',ids(load_json(p/'2026-12-23'/'data.json'),'new_discoveries'))
    def test_future_publication_not_historical_discovery(self):
        f=mkfeed();f['reports']['rp-late-old']['published_date']='2026-12-24'
        self.assertNotIn('rp-late-old',ids(build_report(f,'2026-12-23',NOW),'new_discoveries'))
        self.assertIn('rp-late-old',ids(build_report(f,'2026-12-24',NOW),'published'))
    def test_supplemental_source_breakdown_and_archive_counts(self):
        f=mkfeed();f['rows']=[r for r in f['rows'] if 'same-event-2' not in r[7]]
        d=build_report(f,'2026-12-23',NOW);c=d['counts']
        self.assertEqual(c['publication_reports'],3)
        self.assertEqual(c['publication_index_reports'],2);self.assertEqual(c['publication_supplemental_reports'],1)
        self.assertEqual(c['publication_index_reports']+c['publication_supplemental_reports'],c['publication_reports'])
        r=next(r for g in d['sections']['published'] for r in g['reports'] if r['report_id']=='rp-same-event-2')
        self.assertEqual(r['entry_origin'],'supplemental_source')
        ix=report_index({'2026-12-23':d},NOW)['dates'][0];self.assertEqual(ix['publication_index_reports'],2);self.assertEqual(ix['publication_supplemental_reports'],1)
    def test_template_upgrade_rerenders_without_data_timestamp_change(self):
        f=mkfeed()
        with TemporaryDirectory() as p:
            p=Path(p);generate(f,p,NOW,2,render_report=render,render_index=renderix)
            before=(p/'2026-12-22'/'data.json').read_bytes()
            changed=generate(f,p,NOW.replace(hour=14),2,render_report=lambda d:render(d)+'<p>new template</p>',render_index=renderix)
            self.assertEqual(changed['changed'],0)
            self.assertEqual(before,(p/'2026-12-22'/'data.json').read_bytes())
            self.assertIn('new template',(p/'2026-12-22'/'index.html').read_text())
    def test_automatic_details_first_day_utc_and_not_event_counts(self):
        f=mkdetailfeed()
        policy=next(r for r in f['rows'] if r[3]=='policy')
        late=next(r for r in f['rows'] if r[3]=='late-old')
        snapshots={'detail_scan_at':'2026-12-23T12:10:00+08:00','records':{
            policy[7]:detail_record(policy[7],'ready','2026-12-22T16:40:00+00:00'),
            late[7]:detail_record(late[7],'partial','2026-12-22T12:00:00+08:00')},
            'document_groups':[{'id':'doc-one','urls':[policy[7],late[7]]}]}
        report=build_report(f,'2026-12-23',NOW,details=snapshots)
        auto=report['automatic_details']
        self.assertTrue(auto['available']);self.assertEqual(auto['count'],1)
        self.assertEqual(auto['newly_readable'][0]['url'],policy[7])
        self.assertEqual(auto['newly_readable'][0]['first_detail_at'],'2026-12-23T00:40:00+08:00')
        self.assertEqual(auto['newly_readable'][0]['document_group_id'],'doc-one')
        self.assertFalse(auto['newly_readable'][0]['independent_evidence'])
        self.assertEqual(report['counts'],build_report(f,'2026-12-23',NOW)['counts'])
        prev=build_report(f,'2026-12-22',NOW,details=snapshots)['automatic_details']
        self.assertTrue(prev['available']);self.assertEqual(prev['count'],1);self.assertIsNone(prev['detail_scan_at'])
        unknown=build_report(f,'2026-12-21',NOW,details=snapshots)['automatic_details']
        self.assertFalse(unknown['available']);self.assertEqual(unknown['count'],0)
    def test_automatic_details_no_timestamp_missing_and_empty_snapshot(self):
        f=mkdetailfeed();url=next(r[7] for r in f['rows'] if r[3]=='policy')
        self.assertFalse(build_report(f,'2026-12-23',NOW)['automatic_details']['available'])
        for bad in [None,'2026-12-23T01:00:00','bad','2026-12-23T14:00:00+08:00']:
            details={'detail_scan_at':'2026-12-23T12:10:00+08:00','records':{url:detail_record(url,'ready',bad)}}
            d=build_report(f,'2026-12-23',NOW,details=details)['automatic_details']
            self.assertTrue(d['available']);self.assertEqual(d['count'],0)
        failed={'scan':{'status':'failed','attempted_at':'2026-12-23T12:10:00+08:00'},'records':{}}
        self.assertFalse(build_report(f,'2026-12-23',NOW,details=failed)['automatic_details']['available'])
    def test_automatic_details_rebuild_no_daily_recount(self):
        f=mkdetailfeed();url=next(r[7] for r in f['rows'] if r[3]=='policy')
        d={'detail_scan_at':'2026-12-23T12:10:00+08:00','records':{url:detail_record(url,'ready','2026-12-23T09:00:00+08:00')}}
        with TemporaryDirectory() as p:
            p=Path(p);generate(f,p,NOW,2,render_report=render,render_index=renderix,details=d)
            self.assertEqual(load_json(p/'2026-12-23'/'data.json')['automatic_details']['count'],1)
            generate(f,p,NOW.replace(hour=14),2,render_report=render,render_index=renderix,details=d)
            self.assertEqual(load_json(p/'2026-12-23'/'data.json')['automatic_details']['count'],1)
            self.assertFalse(load_json(p/'2026-12-22'/'data.json')['automatic_details']['available'])
    def test_automatic_details_scan_start_vs_completion_and_history(self):
        f=mkdetailfeed();url=next(r[7] for r in f['rows'] if r[3]=='policy')
        first={'stats':{'attempted_at':'2026-12-22T10:00:00+08:00'},'generated_at':'2026-12-22T10:03:00+08:00','records':{}}
        second={'stats':{'attempted_at':'2026-12-23T10:00:00+08:00'},'generated_at':'2026-12-23T10:03:00+08:00',
                'records':{url:detail_record(url,'ready','2026-12-23T10:02:00+08:00','2026-12-23T10:02:30+08:00')}}
        with TemporaryDirectory() as p:
            p=Path(p);generate(f,p,OLD,1,render_report=render,render_index=renderix,details=first)
            old=load_json(p/'2026-12-22'/'data.json')['automatic_details'];self.assertTrue(old['available'])
            generate(f,p,NOW,2,render_report=render,render_index=renderix,details=second)
            self.assertEqual(load_json(p/'2026-12-22'/'data.json')['automatic_details'],old)
            self.assertEqual(load_json(p/'2026-12-23'/'data.json')['automatic_details']['count'],1)

    def test_independent_automatic_original_retrieval_not_stale_feed(self):
        f=mkdetailfeed();url=next(r[7] for r in f['rows'] if r[3]=='policy')
        f['quality'][url]['link_status']='publisher_unverified'
        d=detail_record(url,'ready','2026-12-23T10:00:00+08:00')
        def packet(record,url=url):
            return {'generated_at':'2026-12-23T12:10:00+08:00','records':{url:record}}
        def count(record):
            return build_report(f,'2026-12-23',NOW,details=packet(record))['automatic_details']['count']
        self.assertEqual(count(d),1)
        self.assertEqual(f['quality'][url]['link_status'],'publisher_unverified')
        for update in [{'verified_final_url':'https://www.pbc.gov.cn/cross.html'},
                       {'verified_final_url':'https://mof.gov.cn.evil.example/cross.html'},
                       {'link_status':'publisher_unverified'},{'sections':[]},
                       {'last_success_at':None},{'last_attempt_at':None},
                       {'sections':[{'label':'假','text':'伪造','locator':'无','kind':'x','source_url':'https://other.example/x'}]}]:
            self.assertEqual(count(dict(d,**update)),0,update)
        f['quality'][url]['link_status']='aggregator'
        self.assertEqual(count(d),0)
        outsider='https://www.mof.gov.cn/absent.html'
        outsider_d=detail_record(outsider,'ready','2026-12-23T10:00:00+08:00')
        self.assertEqual(build_report(f,'2026-12-23',NOW,details=packet(outsider_d,outsider))['automatic_details']['count'],0)
        foreign='https://example.invalid/unknown'
        f['quality'][foreign]['link_status']='direct_verified'
        foreign_d=detail_record(foreign,'ready','2026-12-23T10:00:00+08:00')
        self.assertEqual(build_report(f,'2026-12-23',NOW,details=packet(foreign_d,foreign))['automatic_details']['count'],0)
    def test_automatic_detail_actual_request_completion_order(self):
        f=mkdetailfeed();url=next(r[7] for r in f['rows'] if r[3]=='policy')
        stamp='2026-12-23T10:00:00.327+08:00'
        d=detail_record(url,'ready',stamp,'2026-12-23T10:00:00.572+08:00')
        # Actual request start predates its completion, including the first detail.
        d['last_attempt_at']='2026-12-23T09:59:59.719+08:00'
        def count(record):
            packet={'generated_at':'2026-12-23T12:10:00+08:00','records':{url:record}}
            return build_report(f,'2026-12-23',NOW,details=packet)['automatic_details']['count']
        self.assertEqual(count(d),1)
        # A later failed or insufficient request preserves prior readable detail.
        for status in ('failed','insufficient'):
            self.assertEqual(count(dict(d,attempt_status=status,last_attempt_at='2026-12-23T11:00:00+08:00')),1)
            self.assertEqual(count(dict(d,attempt_status=status)),0)
        self.assertEqual(count(dict(d,last_attempt_at='2026-12-23T11:00:00+08:00')),0)
        self.assertEqual(count(dict(d,last_attempt_at='2026-12-23T13:00:00+08:00',last_success_at='2026-12-23T13:00:01+08:00')),0)
        self.assertEqual(count(dict(d,attempt_status='unknown')),0)
    def test_bounds(self):
        f=mkfeed()
        with TemporaryDirectory() as p:
            for kwargs in [{'days':31},{'requested':'2026-12-24'},{'requested':'2026-02-30'}]:
                with self.assertRaises(ValueError):generate(f,Path(p),NOW,render_report=render,render_index=renderix,**kwargs)
            self.assertEqual(list(Path(p).iterdir()),[])
if __name__=='__main__':unittest.main()
