"""Derive a reader-only collection view; never mutate the source index or reports.

Exact reviewed events/aliases, verified same-source resolution, formal document
identity and exact long body fingerprints are allowed. Title resemblance is not.
Repeated URLs remain available as evidence links, not independent corroboration.
"""
import json, re, argparse
from collections import defaultdict
from pathlib import Path
from html import escape
from urllib.parse import urlsplit
from events import valid_url
from coverage_bridge import valid_resolution
from auto_links import document_groups

ROLE={
    'official_origin':'官方发布',
    'publisher':'媒体或发布者报道 · 独立性待核',
    'repost':'转载 · 不计独立佐证',
    'related':'关联原始出处 · 独立性待核',
    'aggregator':'聚合入口 · 不计独立佐证',
    'unreviewed':'来源报道 · 独立性待核',
    'same_body':'同文入口 · 不计独立佐证',
}
def valid_day(s):
    try:
        from datetime import date
        return isinstance(s,str) and date.fromisoformat(s).isoformat()==s
    except ValueError:return False

def safe_url(u):
    return isinstance(u,str) and valid_url(u)

def build(feed,coverage,details):
    rows={r[7]:r for r in feed.get('rows',[]) if isinstance(r,list) and len(r)==8 and safe_url(r[7])}
    reports=feed.get('reports',{}); events={e['event_id']:e for e in feed.get('events',[])}
    quality=feed.get('quality',{})
    members={}
    for rid,r in reports.items():
        u=r.get('url')
        if not safe_url(u):continue
        q=quality.get(u,{})
        members[u]=dict(url=u,title=r.get('title') or (rows[u][3] if u in rows else '公开报道'),
            source=r.get('source') or (rows[u][6] if u in rows else '来源未知'),
            published_date=r.get('published_date') if r.get('date_status')=='confirmed' and valid_day(r.get('published_date')) else None,
            first_seen_date=r.get('first_seen_date') if r.get('first_seen_basis')=='observed' and valid_day(r.get('first_seen_date')) else None,
            first_seen_at=r.get('first_seen_at') if r.get('first_seen_basis')=='observed' else None,
            role='aggregator' if r.get('is_alias') or r.get('role')=='aggregator' else r.get('role','unreviewed'),
            event_id=r.get('event_id'),verified=q.get('link_status')=='direct_verified',
            independent=r.get('independent_source') is True,context_only=bool(r.get('context_only')))
    for u,row in rows.items():
        if u not in members:
            q=quality.get(u,{})
            members[u]=dict(url=u,title=row[3],source=row[6],published_date=q.get('publication_date') if q.get('date_status')=='confirmed' and valid_day(q.get('publication_date')) else None,first_seen_date=q.get('first_seen_date') if q.get('first_seen_basis')=='observed' and valid_day(q.get('first_seen_date')) else None,first_seen_at=q.get('first_seen_at') if q.get('first_seen_basis')=='observed' else None,role='unreviewed',event_id=q.get('event_id'),verified=q.get('link_status')=='direct_verified',independent=False,context_only=False)

    # Do not bridge explicitly separate reviewed events or a confirmed related-not-same edge.
    separate={frozenset((rel.get('from'),rel.get('to'))) for rel in feed.get('event_relations',[])}
    parent={u:u for u in members}; parts={u:{u} for u in members}; reasons={u:set() for u in members}
    def root(u):
        while parent[u]!=u:u=parent[u]
        return u
    def blocked(a,b):
        aa={members[u].get('event_id') for u in parts[a]}-{None}
        bb={members[u].get('event_id') for u in parts[b]}-{None}
        if any(frozenset((x,y)) in separate for x in aa for y in bb if x!=y):return True
        ex={i for i in aa|bb if events.get(i,{}).get('review_status')=='explicit'}
        return len(ex)>1
    def join(u,v,basis):
        if u not in parent or v not in parent or u==v:return
        a,b=root(u),root(v)
        if a==b:reasons[a].add(basis);return
        if blocked(a,b):return
        a,b=sorted((a,b))
        parent[b]=a;parts[a]|=parts.pop(b);reasons[a]|=reasons.pop(b);reasons[a].add(basis)
    for e in events.values():
        if e.get('review_status') not in ('explicit','alias_only'):continue
        urls=[reports[i]['url'] for i in e.get('report_ids',[]) if i in reports and reports[i].get('url') in members]
        for u in urls[1:]:join(urls[0],u,'reviewed_event' if e.get('review_status')=='explicit' else 'exact_alias')
    for u,v in feed.get('aliases',{}).items():join(u,v,'exact_alias')

    # Verified resolver targets can appear in a collection before their own listing
    # row exists. Do not invent first-seen or a publication date for target pages.
    for u,r in coverage.get('records',{}).items():
        if u not in rows or not valid_resolution(rows[u],r):continue
        v=r['source_url']
        if not safe_url(v):continue
        if v not in members:
            members[v]=dict(url=v,title=r.get('title') or rows[u][3],source=r.get('source') or rows[u][6],
                published_date=r.get('publication_date') if valid_day(r.get('publication_date')) else None,
                first_seen_date=None,first_seen_at=None,event_id=members[u].get('event_id'),role='publisher',verified=True,independent=False,context_only=True)
            parent[v]=v;parts[v]={v};reasons[v]=set()
        join(u,v,'verified_resolution')
    for d in document_groups(details):
        urls=[u for u in d['urls'] if u in parent]
        for u in urls[1:]:join(urls[0],u,'formal_document')

    hashes=defaultdict(list); valid_hashes={}
    for u,r in details.get('records',{}).items():
        ident=r.get('content_identity') or {}
        if u not in members or r.get('source_url')!=u or r.get('link_status')!='direct_verified' or r.get('status') not in ('ready','partial') or not r.get('verified_final_url'):continue
        if ident.get('version')!=1 or not re.fullmatch(r'[0-9a-f]{64}',str(ident.get('sha256',''))) or type(ident.get('chars')) is not int or ident['chars']<500 or type(ident.get('paragraphs')) is not int or ident['paragraphs']<3:continue
        hashes[ident['sha256']].append(u);valid_hashes[u]=ident['sha256']
    for urls in hashes.values():
        for u in urls[1:]:join(urls[0],u,'exact_body')

    # Presentation-only folder for identical headlines, not an event merge.
    # All original report IDs, dates and links remain individually preserved.
    titles=defaultdict(list)
    for u,row in rows.items():
        r=root(u)
        if len(parts[r])!=1 or events.get(members[u].get('event_id'),{}).get('review_status')=='explicit':continue
        t=re.sub(r'\s+','',row[3])
        if len(t)>=12:titles[t].append(u)
    for urls in titles.values():
        for u in urls[1:]:join(urls[0],u,'title_only')
    rank={'official_origin':0,'publisher':1,'unreviewed':2,'repost':3,'related':4,'aggregator':5}
    result=[];by_url={};by_event={}
    for rt,urls in sorted(parts.items()):
        listing=sorted(urls & rows.keys())
        if len(urls)<2 or not listing:continue
        explicit=sorted({members[u]['event_id'] for u in urls if events.get(members[u]['event_id'],{}).get('review_status')=='explicit'})
        ids=sorted({members[u]['event_id'] for u in urls if members[u]['event_id'] in events})
        preferred=[reports[e['primary_report_id']]['url'] for i in explicit if (e:=events[i]).get('primary_report_id') in reports]
        primary=next((u for u in preferred if u in listing),None)
        if primary is None:primary=min(listing,key=lambda u:(rank.get(members[u]['role'],2),not members[u]['verified'],members[u]['published_date'] or '9999',u))
        group_id=explicit[0] if explicit else members[primary].get('event_id') or (ids[0] if ids else None)
        if not group_id:raise ValueError('collection has no stable report event ID')
        title=events.get(group_id,{}).get('title') if explicit else members[primary]['title']
        ordered=[primary]+sorted(urls-{primary},key=lambda u:(rank.get(members[u]['role'],2),not members[u]['verified'],members[u]['published_date'] or '9999',u))
        displayed=[]
        counted_fingerprints=set()
        for u in ordered:
            m=dict(members[u]);role=m['role']
            ident=valid_hashes.get(u)
            if role in ('publisher','unreviewed') and re.search('转载|转引|转述',m['source']):role='repost'
            if ident and ident in counted_fingerprints and role not in ('aggregator','official_origin','repost'):
                role='same_body'
            if ident:counted_fingerprints.add(ident)
            m['label']=ROLE.get(role,ROLE['unreviewed'])
            if m['independent'] and role in ('publisher','official_origin'):m['label']+=' · 已核独立来源'
            if m['verified'] and role!='aggregator':m['label']+=' · 原文已核'
            displayed.append(m)
        item=dict(id=group_id,title=title or members[primary]['title'],primary_url=primary,kind='title_only' if reasons[rt]=={'title_only'} else 'confirmed',
                  listing_urls=listing,members=displayed,evidence_basis=sorted(reasons[rt]))
        result.append(item)
        for u in urls:
            if u in by_url:raise ValueError('duplicate collection member')
            by_url[u]=group_id
        for eid in ids:
            if eid in by_event and by_event[eid]!=group_id:raise ValueError('duplicate collection event')
            by_event[eid]=group_id
    result.sort(key=lambda g:g['id'])
    return dict(schema_version=1,source_checked=feed.get('checked'),groups=result,by_url=by_url,by_event=by_event,stats={
        'source_rows':len(rows),'collections':len(result),'confirmed_collections':sum(g['kind']=='confirmed' for g in result),'title_only_collections':sum(g['kind']=='title_only' for g in result),'collection_links':sum(len(g['members']) for g in result),
        'main_cards':len(rows)-sum(len(g['listing_urls'])-1 for g in result)})

def render(packet):
    h=escape
    def source(m):
        date=m['published_date']+' 发布' if m.get('published_date') else '发布日期待核'
        seen='首次收录 '+m['first_seen_date'] if m.get('first_seen_date') else '收录时间待核'
        return '<div class="related-source"><small>'+h(' · '.join((m['source'],m['label'],date,seen)))+'</small><a href="'+h(m['url'],quote=True)+'" target="_blank" rel="noopener noreferrer">'+h(m['title'])+' ↗</a></div>'
    parts=[]
    for g in packet['groups']:
        note='同标题线索，内容尚未核验；不代表同一事件，各条独立保留并待核。' if g['kind']=='title_only' else '同文与聚合入口不计独立佐证；各条发布日期以来源为准。'
        badge='同标题待核' if g['kind']=='title_only' else '已核关联'
        parts.append('<details class="case collection" id="'+h(g['id'],quote=True)+'"><summary>'+h(g['title'])+' <span class="case-tag">'+str(len(g['members']))+' 个出处 · '+badge+'</span></summary><p class="meta-note">'+h(note)+'</p>'+''.join(source(m) for m in g['members'])+'</details>')
    return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>报道合集 · 首创观察</title><link rel="stylesheet" href="./style.css?v=collections-1"></head><body><header class="masthead"><a href="./" class="logo">apasserbyx</a><nav><a href="./">返回报道</a><a href="./reports/">日报</a></nav></header><main class="wrap"><section class="intro"><div><p class="overline">经济 · 金融 · 财政</p><h1>报道合集<span>.</span></h1><p class="intro-description">已核关联合集与同标题待核线索严格区分；保留所有原文、转载及聚合入口。点击任意标题展开；不需要 JavaScript。</p></div></section><section class="library"><p class="muted">'+str(packet['stats']['collections'])+' 个合集 · '+str(packet['stats']['collection_links'])+' 个出处链接；链接数量不等于独立佐证数量。</p>'+''.join(parts)+'</section></main></body></html>'

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]/'finfirst');a=p.parse_args()
    f,c,d=(json.loads((a.root/name).read_text(encoding='utf8')) for name in ('feed.json','coverage.json','details.json'))
    packet=build(f,c,d)
    (a.root/'collections.json').write_text(json.dumps(packet,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    (a.root/'collections.html').write_text(render(packet),encoding='utf8')
    print(json.dumps(packet['stats'],ensure_ascii=False))
if __name__=='__main__':main()
