"""Transparent fixed-cohort and rolling article coverage. No network or mutation."""
import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from collect import host_of, source_for, SOURCE_REGISTRY, exact_day
from source_catalog import by_alias, source_for_url
from resolve_sources import same_title

BASE=Path(__file__).resolve().parent
BASELINE=BASE/'baseline_v1.json'
AGG={'news.google.com','bing.com','www.bing.com','cn.bing.com'}
REASONS=('readable','no_direct_link','not_supported','queued','title_mismatch','body_too_short','body_not_extracted',
         'technical_error','restricted','robots_denied','robots_unavailable','no_candidate','ambiguous','date_mismatch',
         'publication_date_unknown','body_subject_mismatch','insufficient_detail','pending_check','duplicate_target')
def timestamp(v):
    try:
        t=datetime.fromisoformat(v)
        return t if t.tzinfo is not None else None
    except (TypeError,ValueError,OverflowError):return None

def stable(url):
    return 'rp_'+hashlib.sha256(url.encode()).hexdigest()[:24]
def as_records(packet):
    return packet.get('records',{}) if isinstance(packet,dict) and isinstance(packet.get('records'),dict) else {}
def selected_run(packet,run_start):
    stats=packet.get('stats',{}) if isinstance(packet,dict) else {}
    start=timestamp(stats.get('attempted_at'))
    end=timestamp(packet.get('generated_at')) if isinstance(packet,dict) else None
    if not run_start or not end or end<run_start or stats.get('attempted',0)<=0:return None
    # A due-empty enrich run retains the prior snapshot and stats. That packet
    # must not be treated as belonging to a new workflow.
    if start and start<run_start:return None
    return (start or run_start,end) if (start or run_start)<=end else None
def this_run(value,window):
    t=timestamp(value)
    return bool(t and window and window[0]<=t<=window[1])

def declared_direct(feed,coverage,url):
    quality=feed.get('quality',{})
    c=coverage.get(url,{})
    # Direct remains distinct from currently fetchable even if historical verified.
    current=quality.get(url,{}).get('link_status')
    if current in ('direct_verified','publisher_unverified') and host_of(url) not in AGG:
        return url
    target=c.get('source_url') if c.get('status')=='verified' and c.get('evidence') and timestamp(c.get('last_success_at')) else None
    if target and source_for(target) and host_of(target) not in AGG:return target
    alias=feed.get('aliases',{}).get(url)
    if alias and quality.get(alias,{}).get('link_status')=='direct_verified' and source_for(alias) and host_of(alias) not in AGG:return alias
    return None

def accepted_candidate(row,current_row,record):
    if not current_row or len(current_row)!=8 or current_row[7]!=row['url']:return None
    target=record.get('candidate_url')
    method=record.get('candidate_method')
    if not target or method not in ('publisher_index','publisher_rss','publisher_news_sitemap','publisher_date_index'):return None
    candidate_day=exact_day(record.get('candidate_date'))
    if not candidate_day or candidate_day!=exact_day(current_row[2]):return None
    kind=record.get('candidate_date_kind','publication')
    if kind=='archive_day':
        # Dated publisher archive proves where the article was listed, NOT when
        # it was published. A candidate cannot contain a purported publication day.
        if method not in ('publisher_index','publisher_date_index') or record.get('candidate_publication_date') is not None:return None
    elif kind=='publication':
        if 'candidate_publication_date' in record and exact_day(record.get('candidate_publication_date'))!=candidate_day:return None
    else:return None
    # Strict declared publisher identity and published index evidence; never
    # expand to generic search hits or a different institution's domain.
    src=by_alias(current_row[6],SOURCE_REGISTRY)
    if not src or not src.get('article_paths') or source_for_url(target,SOURCE_REGISTRY,article=True)!=src:return None
    if record.get('candidate_source_name')!=src.get('name') or not timestamp(record.get('candidate_checked_at')):return None
    if record.get('candidate_article_type')!='publisher_article' or not record.get('candidate_evidence'):return None
    if not same_title(current_row[3],record.get('candidate_title',''),src):return None
    return target

def readable(record,target):
    if not target or record.get('status') not in ('ready','partial') or record.get('link_status')!='direct_verified':return False
    if record.get('source_url') not in (target,):return False
    src=source_for(target)
    if not src or source_for(record.get('verified_final_url',''))!=src:return False
    first=timestamp(record.get('first_detail_at'));success=timestamp(record.get('last_success_at'))
    if not first or not success or first>success:return False
    sec=record.get('sections')
    return bool(isinstance(sec,list) and sec and all(isinstance(x,dict) and x.get('text') and x.get('locator') and x.get('source_url') in (target,record.get('verified_final_url')) for x in sec))

def explicit_read(record,target,kind):
    if not target or not source_for(target):return None
    final=record.get('read_verified_final_url') if kind=='enrich' else record.get('verified_final_url')
    if not final or source_for(final)!=source_for(target):return None
    if record.get('article_type')!='publisher_article' or not isinstance(record.get('body_chars'),int) or record['body_chars']<70:return None
    if kind=='resolver':
        if record.get('status')!='verified' or record.get('source_url')!=target or not record.get('evidence') or not record.get('publication_date') or not record.get('date_evidence'):return None
    elif not record.get('title') or record.get('source_url')!=target:return None
    return timestamp(record.get('last_read_at'))

def reason_for(d,c,target,eligible,read):
    if read:return 'readable'
    if not target:
        reason=c.get('reason_code')
        return reason if reason in ('no_candidate','ambiguous','title_mismatch','body_too_short','technical_error','restricted','robots_denied','robots_unavailable','date_mismatch','publication_date_unknown','body_subject_mismatch') else 'no_direct_link'
    if not eligible:return 'robots_denied' if (d.get('reason_code') or d.get('last_error_code') or c.get('reason_code'))=='robots_denied' else 'not_supported'
    if not timestamp(d.get('last_attempt_at')):return 'queued'
    reason=d.get('reason_code') or d.get('last_error_code')
    mapping={'no_public_body':'body_not_extracted','title_not_matched':'title_mismatch','restricted_page':'restricted','not_html':'not_supported','fetch_or_extract_failed':'technical_error','bad_detail_result':'technical_error'}
    # no_public_body and access_or_error_page are deliberately not assumed
    # to be short body or restriction, absent a positive classifier.
    reason=mapping.get(reason,reason)
    if reason in REASONS and reason not in ('readable','no_direct_link','duplicate_target'):return reason
    if d.get('attempt_status')=='insufficient':return 'insufficient_detail'
    return 'pending_check'

def cohort(rows,feed,coverage,details,group=False,run_start=None):
    c=as_records(coverage);d=as_records(details);window=selected_run(details,run_start);cw=selected_run(coverage,run_start)
    feedrows={r[7]:r for r in feed.get('rows',[]) if isinstance(r,list) and len(r)==8}
    out=[];seen=set();direct_seen=set()
    # Reuse a verified read of the exact same resolved URL, even if another
    # retained original reference was the one processed. Count once per target.
    cov_by_target={}
    for rec in c.values():
        if not isinstance(rec,dict):continue
        target=rec.get('source_url')
        stamp=explicit_read(rec,target,'resolver')
        if stamp and (target not in cov_by_target or stamp>cov_by_target[target][0]):
            cov_by_target[target]=(stamp,rec)
    for r in rows:
        u=r['url']
        if u in seen:continue
        seen.add(u)
        target=declared_direct(feed,c,u)
        # Original verified direct link remains historically known for removed
        # baseline rows, not a claim about rolling feed membership.
        if not target and group and r.get('original_link_status')=='direct_verified':target=u
        direct=target
        candidate=accepted_candidate(r,feedrows.get(u),c.get(u,{})) if not target else None
        target=target or candidate
        eligible=bool(target and source_for(target))
        doc=d.get(u)
        if not doc or doc.get('source_url')!=target:doc=d.get(target,{})
        if (doc.get('reason_code') or doc.get('last_error_code') or c.get(u,{}).get('reason_code'))=='robots_denied':eligible=False
        duplicate=bool(target and target in direct_seen)
        if target:direct_seen.add(target)
        cov=c.get(u,{})
        borrowed=cov_by_target.get(target)
        if borrowed and not explicit_read(cov,target,'resolver'):cov=borrowed[1]
        detail_read=readable(doc,target) and not duplicate
        # Existing verified structured evidence predates the separate body-read
        # fields but independently proves the body was read; no guess for old
        # insufficient/failure records.
        enrich_at=explicit_read(doc,target,'enrich')
        if detail_read and not enrich_at:enrich_at=timestamp(doc.get('last_success_at'))
        resolver_at=explicit_read(cov,target,'resolver')
        read=not duplicate and bool(enrich_at or resolver_at)
        tried=bool(timestamp(doc.get('last_attempt_at')) or timestamp(cov.get('last_attempt_at'))) and not duplicate
        dnow=this_run(doc.get('last_attempt_at'),window)
        cnow=this_run(cov.get('last_attempt_at'),cw)
        now_tried=tried and (dnow or cnow)
        enow=bool(enrich_at and dnow and window and window[0]<=enrich_at<=window[1])
        rnow=bool(resolver_at and cnow and cw and cw[0]<=resolver_at<=cw[1])
        read_now=bool(read and (enow or rnow))
        http_now=(this_run(doc.get('last_http_success_at'),window) or this_run(cov.get('last_http_success_at'),cw)) and not duplicate
        http_known=doc.get('last_http_success_at') is not None or cov.get('last_http_success_at') is not None
        reason='duplicate_target' if duplicate else reason_for(doc,cov,target,eligible,read)
        if candidate and not read and not duplicate and cov.get('reason_code') in REASONS:reason=cov['reason_code']
        # Fixed and rolling totals count original unique references; eligible
        # now counts unique attempt destinations, not duplicate references.
        out.append(dict(r,direct_url=direct,candidate_url=candidate,
                        candidate_date_kind=c.get(u,{}).get('candidate_date_kind','publication') if candidate else None,
                        candidate_publication_date=(c.get(u,{}).get('candidate_publication_date',c.get(u,{}).get('candidate_date')) if candidate and c.get(u,{}).get('candidate_date_kind','publication')=='publication' else None),
                        candidate_archive_day=(c.get(u,{}).get('candidate_date') if candidate and c.get(u,{}).get('candidate_date_kind')=='archive_day' else None),
                        current_direct=bool(direct),
                        eligible_now=eligible and not duplicate,current_attemptable=eligible and not duplicate,
                        candidate_attemptable=bool(candidate) and eligible and not duplicate,
                        status='readable' if read else reason,reason=reason,
                        attempted_ever=tried,attempted_this_run=now_tried,
                        readable_ever=read,readable_this_run=read_now,
                        detail_readable_ever=detail_read,detail_readable_this_run=bool(detail_read and dnow and doc.get('attempt_status')=='ok' and this_run(doc.get('last_success_at'),window)),
                        public_body_read_this_run=read_now,
                        http_success_this_run=http_now if http_known else None,
                        latest_attempt_status=doc.get('attempt_status'),latest_reason=doc.get('reason_code') or doc.get('last_error_code')))
    counters=Counter(v['reason'] for v in out)
    summary=dict(total=len(out),reason_counts={k:counters[k] for k in REASONS})
    for k in ('current_direct','eligible_now','current_attemptable','candidate_attemptable','attempted_ever','attempted_this_run','readable_ever','readable_this_run','detail_readable_ever','detail_readable_this_run','public_body_read_this_run'):
        summary[k]=sum(v[k] for v in out)
    http_known=any(v['http_success_this_run'] is not None for v in out)
    summary['http_success_this_run']=sum(v['http_success_this_run'] is True for v in out) if http_known else None
    summary['queued']=counters['queued']
    return summary,out

def build_metrics(feed,coverage,details,baseline=None,run_start=None):
    run_start=timestamp(run_start) if isinstance(run_start,str) else run_start
    baseline=baseline if baseline is not None else json.loads(BASELINE.read_text(encoding='utf8'))
    raw=baseline['records']
    if len(raw)!=len({r['url'] for r in raw}):raise ValueError('Duplicate fixed cohort URL')
    q=feed.get('quality',{})
    rolling=[dict(id=q.get(r[7],{}).get('report_id') or stable(r[7]),url=r[7],title=r[3],source=r[6],source_domain=host_of(r[7]))
             for r in feed.get('rows',[]) if isinstance(r,list) and len(r)==8 and host_of(r[7])]
    fixed,rows=cohort(raw,feed,coverage,details,group=True,run_start=run_start)
    roll,rollrows=cohort(rolling,feed,coverage,details,run_start=run_start)
    fixed.update(original_attemptable=baseline['original_counts']['attemptable'],
                 original_unsupported=baseline['original_counts']['unsupported'],
                 original_no_direct=baseline['original_counts']['no_direct'],
                 original_direct_verified=baseline['original_counts']['direct_verified'],
                 source_commit=baseline['source_commit'])
    return dict(schema_version=1,run_known=bool(run_start),workflow_started_at=run_start.isoformat() if run_start else None,baseline=fixed,rolling=roll,records=dict(baseline=rows,rolling=rollrows),
                detail_run_at=details.get('stats',{}).get('attempted_at') if isinstance(details,dict) else None,
                notes=['固定基准为指定提交的92条主索引记录，不扩分母；15可尝试、3原直链未支持、74原聚合链接。','直链核验、HTTP请求、公开正文匹配及可读详解为不同指标；详解不代表独立新增事件证据。','曾成功与本轮成功区分；同一原URL及同目标重复不重复数作新详解。'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--feed',type=Path,default=BASE.parent/'finfirst/feed.json')
    p.add_argument('--coverage',type=Path,default=BASE.parent/'finfirst/coverage.json')
    p.add_argument('--details',type=Path,default=BASE.parent/'finfirst/details.json')
    p.add_argument('--run-start',default=os.environ.get('FINFIRST_RUN_STARTED_AT'),help='Current workflow start ISO 8601 timezone; absent current-run counts are unknown')
    p.add_argument('--output',type=Path,default=BASE.parent/'finfirst/coverage_metrics.json')
    a=p.parse_args()
    load=lambda f:json.loads(f.read_text(encoding='utf8')) if f.exists() else {}
    result=build_metrics(load(a.feed),load(a.coverage),load(a.details),run_start=a.run_start)
    result['generated_at']=datetime.now().astimezone().isoformat()
    a.output.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf8')
if __name__=='__main__':main()
