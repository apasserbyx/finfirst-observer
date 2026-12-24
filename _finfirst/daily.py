"""Static daily public-source reports; retrospective snapshots, not sent briefings."""
import argparse
import json
import os
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

TZ=timezone(timedelta(hours=8))
BASE=Path(__file__).resolve().parent.parent
DEFAULT_FEED=BASE/'finfirst'/'feed.json'
DEFAULT_OUTPUT=BASE/'finfirst'/'reports'
MAX_REBUILD_DAYS=30

def exact_day(value):
    try:
        if not isinstance(value,str) or len(value)!=10:return None
        d=date.fromisoformat(value)
        return d.isoformat() if d.isoformat()==value else None
    except ValueError:return None

def local_timestamp(value):
    if not isinstance(value,str):return None
    try:
        t=datetime.fromisoformat(value)
        if t.tzinfo is None:return None
        return t.astimezone(TZ)
    except (TypeError,ValueError,OverflowError):return None

def local_day(value):
    t=local_timestamp(value)
    return t.date().isoformat() if t else None

def observed_day(value,basis):
    return local_day(value) if basis=='observed' else None

def public_url(value):
    try:
        p=urlsplit(value)
        return isinstance(value,str) and p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and p.port in (None,443)
    except (TypeError,ValueError):return False

def load_json(path):
    return json.loads(path.read_text(encoding='utf8'))

def validate_feed(feed):
    if not isinstance(feed,dict) or not isinstance(feed.get('rows'),list) or not feed['rows']:
        raise ValueError('No usable previous article feed; report archive unchanged')
    if not isinstance(feed.get('checked'),str) or not feed.get('checked'):
        raise ValueError('Missing previous successful scan timestamp; report archive unchanged')
    if not isinstance(feed.get('events'),list) or not isinstance(feed.get('reports'),dict) or not isinstance(feed.get('quality'),dict):
        raise ValueError('Missing event/report/quality index; report archive unchanged')
    if not feed['events'] or not feed['reports']:
        raise ValueError('Empty event index; report archive unchanged')
    for r in feed['rows']:
        if not isinstance(r,list) or len(r)!=8 or not all(isinstance(x,str) for x in r) or not public_url(r[7]):
            raise ValueError('Invalid article row; report archive unchanged')
    events={e.get('event_id') for e in feed['events'] if isinstance(e,dict)}
    if None in events or len(events)!=len(feed['events']):raise ValueError('Invalid event ids')
    for rp in feed['reports'].values():
        if not isinstance(rp,dict) or rp.get('event_id') not in events or not public_url(rp.get('url')):
            raise ValueError('Invalid report id/link')
    for event in feed['events']:
        if not isinstance(event.get('report_ids'),list) or any(rid not in feed['reports'] or feed['reports'][rid].get('event_id')!=event['event_id'] for rid in event['report_ids']):
            raise ValueError('Broken event/report membership')

def verified_new_evidence(event,report,q,day):
    # First sight of a report != first observation of its membership relationship.
    # Require the latter (recorded only by the live collector) and evidence that the
    # explicitly-reviewed event was already known before this day.
    membership=observed_day(report.get('membership_first_seen_at'),report.get('membership_first_seen_basis'))
    previous=local_day(report.get('event_preexisting_at'))
    if event.get('review_status')!='explicit' or membership!=day or not previous or previous>=day:return False
    if report.get('role') not in ('publisher','official_origin'):return False
    if not report.get('evidence') or report.get('is_alias') or report.get('context_only'):return False
    verified=(q.get('link_status')=='direct_verified' or report.get('membership_verified') is True)
    return verified

def report_payload(report,q,row):
    summary=None
    if row and q.get('summary_status') in ('source_excerpt','reviewed_summary'):
        text=row[4]
        if not text.startswith(('暂无','标题导读','自动收录')):summary=text
    # Source-linked editorial context, never synthesize a summary from a headline.
    return dict(report_id=report['report_id'],entry_origin='main_index' if row is not None else 'supplemental_source',url=report['url'],title=report.get('title') or (row[3] if row else ''),
                source=report.get('source') or (row[6] if row else ''),published_date=report.get('published_date') if report.get('date_status')=='confirmed' else None,
                reported_date=report.get('reported_date'),date_status=report.get('date_status','unknown'),
                first_seen_at=report.get('first_seen_at') if report.get('first_seen_basis')=='observed' else None,
                first_seen_basis=report.get('first_seen_basis','unknown'),
                membership_first_seen_at=report.get('membership_first_seen_at') if report.get('membership_first_seen_basis')=='observed' else None,event_preexisting_at=report.get('event_preexisting_at'),
                document_date=report.get('document_date') or q.get('document_date'),content_type=q.get('content_type','case_report'),
                summary=summary,evidence=report.get('evidence') or q.get('evidence'),role=report.get('role','unreviewed'),
                link_status=q.get('link_status','unknown'),summary_status=q.get('summary_status','missing'),
                summary_origin=q.get('summary_origin'),summary_style=q.get('summary_style'),provenance=q.get('provenance'),scope=report.get('scope'))

def automatic_details(feed,details,day):
    """First readable original-page details, independent from event/report counts.
    No detail snapshot for a historical date is not evidence of zero activity.
    """
    result=dict(available=False,newly_readable=[],count=0,detail_scan_at=None)
    if not isinstance(details,dict):return result
    records=details.get('records')
    if isinstance(records,dict):
        records=[dict(v,source_url=k) for k,v in records.items()
                 if public_url(k) and isinstance(v,dict) and v.get('source_url',v.get('url',k))==k]
    elif not isinstance(records,list):return result
    scan=details.get('stats') if isinstance(details.get('stats'),dict) else (details.get('scan') if isinstance(details.get('scan'),dict) else {})
    scan_stamp=details.get('detail_scan_at') or scan.get('attempted_at') or details.get('generated_at')
    scan_time=local_timestamp(scan_stamp)
    snapshot_time=local_timestamp(details.get('generated_at')) or scan_time
    scan_failed=scan.get('status') in ('failed','error','not_checked','idle')
    # Only same-day observed scan establishes an available empty day. No
    # inference that historical dates between scans had zero readable details.
    if scan_time and scan_time.date().isoformat()==day and not scan_failed:
        result['available']=True
        result['detail_scan_at']=scan_time.isoformat()
    qs=feed.get('quality',{});byurl={r[7]:r for r in feed.get('rows',[]) if isinstance(r,list) and len(r)==8}
    reports={r.get('url'):r for r in feed.get('reports',{}).values() if isinstance(r,dict)}
    groupids={}
    for g in details.get('document_groups',[]):
        if isinstance(g,dict) and isinstance(g.get('id'),str) and isinstance(g.get('urls'),list):
            for u in g['urls']:
                if isinstance(u,str):groupids[u]=g['id']
    found={}
    from collect import source_for
    for item in records:
        if not isinstance(item,dict) or item.get('status') not in ('ready','partial'):continue
        url=item.get('source_url',item.get('url'))
        if not public_url(url) or item.get('url',url)!=url:continue
        # Require an actual source-bound timestamp, never checked/updated time.
        t=local_timestamp(item.get('first_detail_at'))
        if not t or t.date().isoformat()!=day or (snapshot_time and t>snapshot_time):continue
        index_url=url
        if url not in byurl and url not in reports:
            old=item.get('indexed_url'); rec=byurl.get(old)
            if not rec or qs.get(old,{}).get('link_status')!='aggregator':continue
            from source_catalog import by_alias
            from collect import SOURCE_REGISTRY
            from resolve_sources import same_title
            src=source_for(url)
            if not src or by_alias(rec[6],SOURCE_REGISTRY)!=src or not same_title(rec[3],item.get('title',''),src):continue
            index_url=old
        q=qs.get(index_url,{})
        row=byurl.get(index_url);rp=reports.get(index_url,{})
        if (row is None and not rp) or rp.get('is_alias') or (q.get('link_status')=='aggregator' and index_url==url):continue
        # The automatic detail fetch is independent of historical feed quality.
        # It must itself prove a directly readable article at the same allowed
        # publisher, including historical first/last success and linked excerpts.
        source_identity=source_for(url)
        final=item.get('verified_final_url')
        if (item.get('link_status')!='direct_verified' or not source_identity or not public_url(final)
                or source_for(final)!=source_identity):continue
        success=local_timestamp(item.get('last_success_at'))
        last=local_timestamp(item.get('last_attempt_at'))
        attempt=item.get('attempt_status')
        if (not success or not last or not t<=success
                or (snapshot_time and (last>snapshot_time or success>snapshot_time))):continue
        # A success is observed at completion, after request start. A later
        # failed/insufficient attempt instead follows the cached last success.
        if attempt=='ok':
            if last>success:continue
        elif attempt in ('failed','insufficient'):
            if success>last:continue
        else:continue
        sections=item.get('sections')
        if (not isinstance(sections,list) or not sections or len(sections)>7
                or any(not isinstance(sec,dict)
                       or any(not isinstance(sec.get(k),str) or not sec[k].strip()
                              for k in ('label','text','locator','kind'))
                       or sec.get('source_url') not in (url,final) for sec in sections)):continue
        title=item.get('title') or rp.get('title') or (row[3] if row else '')
        source=item.get('source') or rp.get('source') or (row[6] if row else '')
        if not isinstance(title,str) or not title.strip() or not isinstance(source,str):continue
        entry=dict(url=index_url,source_url=url,title=title,source=source,status=item['status'],first_detail_at=t.isoformat(),
                   document_group_id=groupids.get(url),independent_evidence=False)
        old=found.get(url)
        if old is None or entry['first_detail_at']<old['first_detail_at']:found[url]=entry
    result['newly_readable']=sorted(found.values(),key=lambda x:(x['first_detail_at'],x['url']))
    result['count']=len(found)
    if found:result['available']=True
    return result

def build_report(feed,day,now,details=None):
    if not exact_day(day):raise ValueError('Invalid date')
    sections={'published':[],'new_discoveries':[],'new_evidence':[]}
    qs=feed['quality'];byurl={r[7]:r for r in feed['rows']};global_members=set();unknown=0
    for event in feed['events']:
        if event.get('context_only'):continue
        buckets={k:[] for k in sections}
        for rid in event['report_ids']:
            rp=feed['reports'][rid]
            if rid in global_members or rp.get('is_alias') or rp.get('context_only'):continue
            global_members.add(rid);q=qs.get(rp['url'],{});row=byurl.get(rp['url'])
            publication=exact_day(rp.get('published_date')) if rp.get('date_status')=='confirmed' else None
            discovered=observed_day(rp.get('first_seen_at'),rp.get('first_seen_basis'))
            # Strict exclusivity, so a same-day release which is discovered and
            # adds a related link counts in the release section, never twice.
            if publication==day:bucket='published'
            elif (not publication or publication<day) and verified_new_evidence(event,rp,q,day):bucket='new_evidence'
            elif discovered==day and (not publication or publication<day):bucket='new_discoveries'
            else:continue
            if not publication:unknown+=1
            r=report_payload(rp,q,row)
            buckets[bucket].append(r)
        for k,reports in buckets.items():
            if not reports:continue
            reports.sort(key=lambda r:(r.get('published_date') or '',r.get('first_seen_at') or '',r['report_id']),reverse=True)
            sections[k].append(dict(event_id=event['event_id'],event_title=event.get('title',''),review_status=event.get('review_status','unreviewed'),
                                    scope=event.get('scope'),event_date=event.get('event_date'),event_date_basis=event.get('event_date_basis'),event_first_seen_at=event.get('first_seen_at') if event.get('first_seen_basis')=='observed' else None,reports=reports))
    for groups in sections.values():
        groups.sort(key=lambda g:(g['event_title'],g['event_id']))
    pub=sections['published'];new=sections['new_discoveries'];progress=sections['new_evidence']
    cnt=lambda groups:sum(len(g['reports']) for g in groups)
    explicit=lambda groups:sum(g['review_status']=='explicit' for g in groups)
    # Counts are groups or reports, never proof of independently originated events.
    main_count=sum(r['entry_origin']=='main_index' for g in pub for r in g['reports'])
    counts=dict(publication_reports=cnt(pub),publication_index_reports=main_count,publication_supplemental_reports=cnt(pub)-main_count,publication_events=explicit(pub),publication_groups=len(pub),
                new_reports=cnt(new),new_event_groups=sum(g['review_status']=='explicit' and local_day(g.get('event_first_seen_at'))==day for g in new),discovered_groups=len(new),
                progress_reports=cnt(progress),progress_event_groups=explicit(progress),unknown_date_reports=unknown)
    scan=feed.get('scan',{})
    coverage=dict(scan_status=scan.get('status','unknown'),last_success=feed.get('checked'),attempted_at=scan.get('attempted_at'))
    return dict(schema_version=1,date=day,timezone='Asia/Shanghai',kind='snapshot_reconstruction',as_of=feed.get('checked'),
                generated_at=now.astimezone(TZ).isoformat(),coverage=coverage,sections=sections,counts=counts,automatic_details=automatic_details(feed,details,day),notes=[
                    '按当前保存的来源证据重建，不等于该日期当天已送达或实时完整监测的简报。',
                    '日期为确认的报道网页发布日期（北京时区）；文件印发日、事件发生日和首次收录日另列。',
                    '旧索引未核日期、没有真实首次收录时间的旧记录及上下文出处不凭空计入当日报告。',
                    '同一报道本日只出现于一个区块，审定事件组数不代表已独立证明的新增事件数。',
                    '主索引报道与归并事件的补充来源均可按真实发布日期计作报道链接；补充来源不代表新增独立事件。',
                    '若确认的网页发布日期晚于首次观察日期，暂不把该异常记录作为观察日的历史新发现；按确认发布日期归入发布栏。'])

def comparable(report):
    # Historical content unchanged => preserve prior generated_at and as_of.
    # A changed confirmed publication, new observation or new evidence updates its true date.
    return {k:report.get(k) for k in ('schema_version','date','timezone','kind','sections','counts','notes','automatic_details')}

def write_if_changed(path,value):
    if isinstance(value,dict):value=json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n'
    if path.exists() and path.read_text(encoding='utf8')==value:return False
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(value,encoding='utf8')
    os.replace(temporary,path)
    return True

def valid_existing_reports(output):
    result={}
    if not output.is_dir():return result
    for date_dir in output.iterdir():
        if not date_dir.is_dir() or not exact_day(date_dir.name):continue
        p=date_dir/'data.json';html=date_dir/'index.html'
        if not p.is_file() or not html.is_file():continue
        try:
            d=load_json(p)
            if d.get('date')==date_dir.name and d.get('kind')=='snapshot_reconstruction' and isinstance(d.get('counts'),dict) and isinstance(d.get('sections'),dict):result[date_dir.name]=d
        except (ValueError,TypeError,OSError):continue
    return result

def report_index(reports,now):
    dates=[]
    for day,d in sorted(reports.items(),reverse=True):
        counts=d['counts'];dates.append(dict(date=day,url=day+'/',kind=d['kind'],as_of=d.get('as_of'),
                                  status=d.get('coverage',{}).get('scan_status','unknown'),
                                  publication_reports=counts.get('publication_reports',0),publication_index_reports=counts.get('publication_index_reports',0),publication_supplemental_reports=counts.get('publication_supplemental_reports',0),publication_events=counts.get('publication_events',0),
                                  publication_groups=counts.get('publication_groups',0),new_reports=counts.get('new_reports',0),
                                  progress_reports=counts.get('progress_reports',0),unknown_date_reports=counts.get('unknown_date_reports',0)))
    return dict(schema_version=1,timezone='Asia/Shanghai',latest_date=dates[0]['date'] if dates else None,
                generated_at=now.astimezone(TZ).isoformat(),dates=dates,
                notes=['每次只回建最近30日及明确指定的历史日；以前已经生成的档案不删除。','报告由当前证据重建，非当日送达的原始监测快照。'])

def generate(feed,output,now,days=MAX_REBUILD_DAYS,requested=None,render_report=None,render_index=None,details=None):
    validate_feed(feed)
    if feed.get('scan',{}).get('status')=='failed':
        return {'status':'skipped_failed_feed','changed':0,'archive_preserved':True}
    if not 1<=days<=MAX_REBUILD_DAYS:raise ValueError('Rebuild days must be 1..30')
    today=now.astimezone(TZ).date()
    if requested and (not exact_day(requested) or date.fromisoformat(requested)>today):raise ValueError('Cannot generate invalid/future date')
    if render_report is None or render_index is None:
        from daily_template import render_report,render_index
    candidates=[requested] if requested else [(today-timedelta(days=i)).isoformat() for i in range(days)]
    old=valid_existing_reports(output);reports=dict(old)
    for day in candidates:
        new=build_report(feed,day,now,details)
        previous=old.get(day)
        # A later snapshot cannot erase an earlier day's actually observed empty
        # scan. Preserve that historical observation; no retroactive zero for an
        # archive whose previous availability was unknown.
        if previous and day!=today.isoformat():
            previous_auto=previous.get('automatic_details',{})
            if previous_auto.get('available') and not new['automatic_details']['available']:
                new['automatic_details']=previous_auto
            elif previous_auto.get('available') and not new['automatic_details']['detail_scan_at']:
                new['automatic_details']['detail_scan_at']=previous_auto.get('detail_scan_at')
        # For today, refresh coverage when the source scan changed, even if empty.
        # Historical pages remain stable unless the actual date content or count was changed.
        if previous and comparable(new)==comparable(previous) and (day!=today.isoformat() or new['coverage']==previous.get('coverage')):
            reports[day]=previous
        else:reports[day]=new
    chronology=sorted(reports);changed=0;pending=[]
    for i,day in enumerate(chronology):
        d=dict(reports[day])
        d['previous_date']=chronology[i-1] if i else None
        d['next_date']=chronology[i+1] if i+1<len(chronology) else None
        reports[day]=d
        # Stage all render results before touching the existing archive. Preserve
        # unchanged content timestamps and allow template changes to propagate via
        # byte comparisons, not unconditional rewrites.
        pending.append((day,d,render_report(d)))
    ix=report_index(reports,now)
    prior_index=output/'index.json'
    if prior_index.is_file():
        try:
            prev=load_json(prior_index)
            if {k:v for k,v in prev.items() if k!='generated_at'}=={k:v for k,v in ix.items() if k!='generated_at'}:
                ix=prev
        except (ValueError,OSError):pass
    page=render_index(ix)
    for day,d,rendered in pending:
        changed+=int(write_if_changed(output/day/'data.json',d))
        write_if_changed(output/day/'index.html',rendered)
    write_if_changed(prior_index,ix);write_if_changed(output/'index.html',page)
    return {'status':'ok','changed':changed,'archive_dates':len(reports),'rebuilt_dates':len(candidates),'latest_date':ix['latest_date']}

def main():
    ap=argparse.ArgumentParser(description='Generate dated static reports from the current public evidence snapshot')
    ap.add_argument('--feed',type=Path,default=DEFAULT_FEED)
    ap.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    ap.add_argument('--details',type=Path,help='Automatic detail snapshot; defaults beside --feed to details.json')
    ap.add_argument('--days',type=int,default=MAX_REBUILD_DAYS)
    ap.add_argument('--date')
    args=ap.parse_args()
    detail_file=args.details or args.feed.with_name('details.json')
    details=load_json(detail_file) if detail_file.is_file() else None
    result=generate(load_json(args.feed),args.output,datetime.now(TZ),args.days,args.date,details=details)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
