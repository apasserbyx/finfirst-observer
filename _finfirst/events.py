"""Conservative event index. URL identity and explicit reviewed links only."""
import hashlib
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit

TZ=timezone(timedelta(hours=8))
ROLES={'official_origin','publisher','repost','related','aggregator','unreviewed'}
def valid_url(value):
    try:
        p=urlsplit(value)
        return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and p.port in (None,443)
    except (TypeError,ValueError):return False
def stable_id(prefix,identity):
    return prefix+'_'+hashlib.sha256(identity.encode('utf8')).hexdigest()[:24]
def report_id(url):return stable_id('rp',url)
def singleton_id(url):return stable_id('ev',url)
def review_id(group_id):return stable_id('evr',group_id)
def valid_time(value):
    if not isinstance(value,str):return None
    try:
        t=datetime.fromisoformat(value)
        if not t.tzinfo:return None
        return t.astimezone(TZ).isoformat()
    except (ValueError,OverflowError):return None
def day_of(value):
    return value[:10] if value else None
def known_first_seen(old_report,old_quality):
    for source in (old_report or {},old_quality or {}):
        if source.get('first_seen_basis')=='observed':
            s=valid_time(source.get('first_seen_at'))
            if s:return s
    return None
def resolved_alias(url,aliases,eligible):
    trail=set()
    while url in aliases:
        if url in trail:return None
        trail.add(url);url=aliases[url]
    return url if url in eligible else None

def build_event_index(old,rows,quality,aliases,related,review,observed_urls,now,record_memberships=False,observed_at=None):
    """Return new event-index fields and per-row enrichments without touching data dates.
    The caller supplies URLs that were genuinely observed in this collection run.
    Never turn a historical row or human-only reviewed source into today's discovery.
    """
    nowiso=valid_time(now.isoformat() if hasattr(now,'isoformat') else now)
    old_reports=old.get('reports',{}) if isinstance(old.get('reports'),dict) else {}
    old_q=old.get('quality',{})
    old_event_list=old.get('events',[])
    old_events={e['event_id']:e for e in old_event_list if isinstance(e,dict) and 'event_id' in e}
    old_urls={r[7] for r in old.get('rows',[]) if isinstance(r,list) and len(r)==8}
    old_urls |= set(old.get('aliases',{})) | {r[7] for rr in old.get('related',{}).values() for r in rr if isinstance(r,list) and len(r)==8}
    old_urls |= {r.get('url') for r in old_reports.values() if isinstance(r,dict)}
    old_url_map={r.get('url'):r for r in old_reports.values() if isinstance(r,dict)}
    rowmap={r[7]:r for r in rows if isinstance(r,list) and len(r)==8 and valid_url(r[7])}
    # Reviewed public context (policy notice, separate case or process stage), never homepage rows.
    context_spec=review.get('context_sources',{}) if isinstance(review,dict) else {}
    context_rows=[];context_quality={}
    if isinstance(context_spec,dict):
        context_rows=context_spec.get('rows',[]);context_quality=context_spec.get('quality',{})
    elif isinstance(context_spec,list):
        for entry in context_spec:
            if isinstance(entry,dict) and isinstance(entry.get('row'),list) and len(entry['row'])==8:
                context_rows.append(entry['row'])
                cq=dict(entry.get('quality',{}))
                if cq.get('provenance')=='public_article_web_review' and cq.get('publication_date'):
                    cq.setdefault('date_status','confirmed');cq.setdefault('date_kind','publication')
                cq.setdefault('content_type','policy_document' if cq.get('record_type')=='policy' else 'case_report')
                context_quality[entry['row'][7]]=cq
    contextmap={r[7]:r for r in context_rows if isinstance(r,list) and len(r)==8 and valid_url(r[7]) and r[7] not in rowmap}
    relatedmap={r[7]:r for rs in related.values() for r in rs if isinstance(r,list) and len(r)==8 and valid_url(r[7])}
    eligible=set(rowmap)|set(contextmap)
    alias_targets={u:resolved_alias(u,aliases,eligible) for u in aliases if valid_url(u)}
    alias_targets={u:v for u,v in alias_targets.items() if v and u!=v}
    known_urls=set(rowmap)|set(contextmap)|set(relatedmap)|set(alias_targets)
    membership={};review_groups={};review_sources={};review_keys={}
    groups=review.get('groups',[]) if isinstance(review,dict) else []
    for group in groups:
        if not isinstance(group,dict) or not isinstance(group.get('id'),str) or not group['id']:continue
        explicit_sources={s['url']:s for s in group.get('sources',[]) if isinstance(s,dict) and valid_url(s.get('url'))}
        declared={u for u in group.get('match_urls',[]) if valid_url(u)}|set(explicit_sources)
        matched=set(declared)&known_urls
        # Review records only affect a reachable existing row/alias; unknown disconnected groups not published.
        if not matched:continue
        attached=matched|set(explicit_sources)
        attached|={alias_targets[u] for u in attached if u in alias_targets}
        event_id=review_id(group['id'])
        # A URL in two conflicting groups is never allowed to force a merge.
        if any(u in membership and membership[u]!=event_id for u in attached):continue
        for u in sorted(attached):
            membership[u]=event_id
            if u in explicit_sources:review_sources[u]=explicit_sources[u]
        review_groups[event_id]=group;review_keys[group['id']]=event_id
    # URL-level reviewed aggregation aliases inherit the explicit/current canonical event.
    for u,dest in alias_targets.items():
        canonical=membership.get(dest,singleton_id(dest))
        if u not in membership:membership[u]=canonical
        # A reviewed group listing an alias alone has already attached the canonical above.
    for u in list(rowmap)+list(contextmap):
        membership.setdefault(u,singleton_id(u))
    for u in relatedmap:
        if u not in membership:
            dest=next((d for d,rs in related.items() if d in rowmap and any(isinstance(r,list) and len(r)==8 and r[7]==u for r in rs)),None)
            membership[u]=membership.get(dest,singleton_id(u))
    reports={};events_map={};url_index={}
    for u,eid in sorted(membership.items()):
        review_info=review_sources.get(u,{})
        row=rowmap.get(u) or contextmap.get(u) or relatedmap.get(u)
        q=quality.get(u,context_quality.get(u,{}))
        oldrep=old_url_map.get(u,{})
        first=known_first_seen(oldrep,old_q.get(u,{}))
        if first is None and u in rowmap and u not in old_urls and u in observed_urls and nowiso:
            first=valid_time((observed_at or {}).get(u)) or nowiso
        role=review_info.get('role')
        if role not in ROLES:
            role='aggregator' if u in alias_targets or q.get('link_status')=='aggregator' else ('official_origin' if u in contextmap and q.get('content_type')=='policy_document' else 'publisher' if u in contextmap else 'unreviewed')
        title=(row[3] if row else review_info.get('title')) or oldrep.get('title') or (review_groups.get(eid,{}).get('title') or '')
        source=(row[6] if row else review_info.get('source')) or oldrep.get('source') or ''
        publication=q.get('publication_date') if q.get('date_status')=='confirmed' else None
        if not publication:
            publication=review_info.get('published_at') or review_info.get('published_date')
            if isinstance(publication,str):publication=publication[:10]
            else:publication=None
        if publication:
            try:datetime.strptime(publication,'%Y-%m-%d')
            except (TypeError,ValueError):publication=None
        status=('confirmed' if publication else q.get('date_status','unconfirmed'))
        # Aggregator/repost date remains its own report's date rather than primary-origin date.
        reported=(row[2] if row else review_info.get('reported_date'))
        provenance=old.get('alias_provenance',{}).get(u,{})
        if not reported:reported=provenance.get('date')
        rid=report_id(u);url_index[u]=rid
        # A newly reviewed member of an already-existing explicit event is a
        # separate observation from the first discovery of its report URL.
        prior_event=old_events.get(eid,{})
        membership_first=None;membership_previous=None;membership_verified=None
        if oldrep.get('event_id')==eid and oldrep.get('membership_first_seen_basis')=='observed':
            membership_first=valid_time(oldrep.get('membership_first_seen_at'))
            membership_previous=valid_time(oldrep.get('event_preexisting_at'))
            membership_verified=oldrep.get('membership_verified') is True
        elif (record_memberships and nowiso and u not in old_urls and eid in review_groups
                and prior_event.get('review_status')=='explicit' and u not in alias_targets and u not in contextmap
                and review_info.get('role') in ('official_origin','publisher') and review_info.get('evidence')):
            membership_first=nowiso;membership_verified=True
            membership_previous=valid_time(prior_event.get('event_known_at'))
            if not membership_previous and prior_event.get('first_seen_basis')=='observed':
                membership_previous=valid_time(prior_event.get('first_seen_at'))
        rp=dict(report_id=rid,event_id=eid,url=u,title=title,source=source,role=role,
                published_date=publication,reported_date=reported,date_status=status,document_date=q.get('document_date') or review_info.get('document_date'),
                first_seen_at=first,first_seen_date=day_of(first),first_seen_basis='observed' if first else 'unknown',
                membership_first_seen_at=membership_first,membership_first_seen_basis='observed' if membership_first else 'unknown',
                membership_verified=membership_verified,event_preexisting_at=membership_previous,
                scope=review_info.get('scope'),evidence=review_info.get('evidence') or q.get('evidence'),
                source_group=review_info.get('source_group'),independent_source=review_info.get('independent_source'),
                is_alias=u in alias_targets,context_only=u in contextmap)
        reports[rid]=rp
        events_map.setdefault(eid,[]).append(rp)
    events=[];role_rank={'official_origin':0,'publisher':1,'unreviewed':2,'repost':3,'related':4,'aggregator':5}
    for eid,members in sorted(events_map.items()):
        reviewed=review_groups.get(eid,{})
        active=[r for r in members if r['url'] in rowmap and not r['is_alias']]
        only_context=not active
        if only_context:active=[r for r in members if r['url'] in contextmap and not r['is_alias']]
        if not active:continue
        prev_primary=old_events.get(eid,{}).get('primary_report_id')
        # Keep primary stable if it remains in the article set; prefer original when first forming group.
        primary=next((r for r in active if r['report_id']==prev_primary),None)
        if primary is None:
            primary=min(active,key=lambda r:(role_rank.get(r['role'],99),quality.get(r['url'],{}).get('link_status')!='direct_verified',r['published_date'] or '9999-99-99',r['report_id']))
        observed=sorted(r['first_seen_at'] for r in members if r.get('first_seen_at'))
        # Historical unknown member means the true first discovery of the event is not established.
        first=observed[0] if observed and all(r.get('first_seen_at') for r in members) else None
        previous=old_events.get(eid,{})
        known_before=valid_time(previous.get('first_seen_at')) if previous.get('first_seen_basis')=='observed' else None
        if first and known_before:first=min(first,known_before)
        e=dict(event_id=eid,title=reviewed.get('title') or primary['title'],entity=reviewed.get('entity'),scope=reviewed.get('scope'),
               event_date=reviewed.get('event_date'),event_date_basis=reviewed.get('event_date_basis'),kind=reviewed.get('kind') or quality.get(primary['url'],context_quality.get(primary['url'],{})).get('content_type','case_report'),
               primary_report_id=primary['report_id'],report_ids=[r['report_id'] for r in sorted(members,key=lambda r:(r['report_id']!=primary['report_id'],role_rank.get(r['role'],99),r['report_id']))],
               first_seen_at=first,first_seen_date=day_of(first),first_seen_basis='observed' if first else 'unknown',
               earliest_observed_at=observed[0] if observed else None,
               event_known_at=valid_time(previous.get('event_known_at')) or (nowiso if record_memberships else None),
               context_only=only_context,review_status='explicit' if reviewed else 'alias_only' if any(r['is_alias'] for r in members) else 'unreviewed',
               evidence=reviewed.get('review_note') or reviewed.get('evidence'),source_count=len(members),link_count=len(members),
               publisher_link_count=sum(r['role']!='aggregator' and not r['is_alias'] for r in members),
               alias_count=sum(r['is_alias'] for r in members),independent_source_count=None,review_id=reviewed.get('id'))
        events.append(e)
    # Filter dangling metadata; preserve old event URLs through reviewed merges.
    event_ids={e['event_id'] for e in events};events_byid={e['event_id']:e for e in events}
    reports={rid:r for rid,r in reports.items() if r['event_id'] in event_ids}
    url_index={u:rid for u,rid in url_index.items() if rid in reports}
    old_to_new={}
    for u,r in old_url_map.items():
        eid=r.get('event_id');new=membership.get(u)
        if eid and new and eid!=new and new in event_ids:
            old_to_new.setdefault(eid,set()).add(new)
    # Before schema 5, a singleton permalink can be reconstructed from current alias URL.
    aliases_e=dict(old.get('event_id_aliases',{}))
    for u,dest in alias_targets.items():
        current=membership.get(dest)
        if current and singleton_id(u)!=current:aliases_e[singleton_id(u)]=current
    for eid,targets in old_to_new.items():
        if len(targets)==1 and eid not in event_ids:aliases_e[eid]=next(iter(targets))
    for e in events:
        if e['review_status']=='explicit':
            for rid in e['report_ids']:
                old_single=singleton_id(reports[rid]['url'])
                if old_single!=e['event_id'] and old_single not in event_ids:aliases_e[old_single]=e['event_id']
    aliases_e={k:resolved_alias(k,aliases_e,event_ids) for k in aliases_e if k not in event_ids}
    aliases_e={k:v for k,v in aliases_e.items() if v and k!=v}
    relations=[]
    for relation in review.get('relations',[]):
        if not isinstance(relation,dict):continue
        def endpoint(v):return review_keys.get(v,membership.get(v,v))
        a,b=endpoint(relation.get('from')),endpoint(relation.get('to'))
        if a in event_ids and b in event_ids and a!=b:
            ra=reports[events_byid[a]['primary_report_id']];rb=reports[events_byid[b]['primary_report_id']]
            links=dict(relation,**{'from':a,'to':b,'from_url':ra['url'],'from_title':events_byid[a]['title'],'to_url':rb['url'],'to_title':events_byid[b]['title']})
            if links not in relations:relations.append(links)
    newquality=dict(quality)
    for u in rowmap:
        rp=reports[url_index[u]];q=dict(newquality.get(u,{}))
        for k in ('report_id','event_id','first_seen_at','first_seen_date','first_seen_basis'):q[k]=rp[k]
        newquality[u]=q
    contexts={e['event_id']:{'title':e['title'],'url':reports[e['primary_report_id']]['url'],'source':reports[e['primary_report_id']]['source'],'evidence':reports[e['primary_report_id']]['evidence'],'report_id':e['primary_report_id']} for e in events if e.get('context_only')}
    return dict(events=events,reports=reports,report_url_index=url_index,event_id_aliases=aliases_e,event_relations=relations,context_sources=contexts,quality=newquality)
