"""Read-only overlay; publisher links do not rewrite publication/first-seen history."""
from datetime import datetime
from source_catalog import by_alias, source_for_url
from collect import SOURCE_REGISTRY, exact_day, host_of, AGG_DOMAINS

def valid_resolution(row, rec):
    if not isinstance(rec,dict) or rec.get('status') != 'verified' or not isinstance(row,list) or len(row)!=8:
        return False
    src=by_alias(row[6],SOURCE_REGISTRY)
    target=rec.get('source_url','')
    if not src or rec.get('source')!=src['name'] or source_for_url(target,SOURCE_REGISTRY,article=True)!=src:return False
    if target!=rec.get('verified_final_url') or rec.get('article_type')!='publisher_article' or type(rec.get('body_chars'))!=int or rec['body_chars']<70:return False
    try:
        when=datetime.fromisoformat(rec['last_read_at'])
        if when.tzinfo is None:return False
    except (KeyError,TypeError,ValueError):return False
    from resolve_sources import same_title
    return (same_title(row[3],rec.get('title',''),src) and bool(rec.get('date_evidence'))
            and exact_day(row[2]) is not None and exact_day(rec.get('publication_date'))==exact_day(row[2]))

def overlay(feed, coverage):
    rows=list(feed.get('rows',[]));q=dict(feed.get('quality',{}));byurl={r[7] for r in rows if isinstance(r,list) and len(r)==8}
    resolutions=coverage.get('records',{}) if isinstance(coverage,dict) else {};mapping={}
    for row in list(rows):
        key=row[7]; rec=resolutions.get(key,{})
        if host_of(key) not in AGG_DOMAINS or not valid_resolution(row,rec):continue
        target=rec['source_url']; mapping.setdefault(target,key)
        if target in byurl:continue
        rows.append([*row[:7],target]);byurl.add(target)
        # No inference exported into the master feed. This is only the body-reading queue.
        q[target]=dict(link_status='publisher_unverified',content_type='case_report',resolution_origin=key,strict_matched_title=rec['title'])
    return dict(feed,rows=rows,quality=q), mapping
