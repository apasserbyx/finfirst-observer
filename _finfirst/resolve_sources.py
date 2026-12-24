"""Conservative publisher-link recovery. Never decode opaque aggregator URLs."""
import argparse,json,re,os,time
from pathlib import Path
from urllib.parse import quote,urljoin,urlsplit
from urllib.robotparser import RobotFileParser
from urllib.error import HTTPError
from email.utils import parsedate_to_datetime
from datetime import datetime,timedelta,timezone
from html.parser import HTMLParser
import xml.etree.ElementTree as ET
from collect import BASE,TZ,SOURCE_REGISTRY,AGG_DOMAINS,host_of,get_public,clean,exact_day
from enrich import PublicArticle,ScopedParagraphs,candidates_have_body,WALL,BAD_TITLE,decode_body,norm,dt,document_numbers,BODY_HINT,NOISE_P
from source_catalog import by_alias,source_for_url,date_index_urls

ROOT=BASE.parent
DEFAULT_OUTPUT=ROOT/'finfirst/coverage.json'
DATE_META=('article:published_time','og:published_time','pubdate','pub_date','publishdate','publish_date','pub_time','publication_date','published_time','datepublished')
DATE_RE=re.compile(r'(20\d{2})[-年/]([01]?\d)[-月/]([0-3]?\d)')
MAX_LIMIT=10
DETAIL_LIMIT=2
class ReadFailure(Exception):
    def __init__(self,reason):self.reason=reason;super().__init__(reason)
def failure_reason(exc):
    if isinstance(exc,ReadFailure):return exc.reason
    if isinstance(exc,HTTPError) and exc.code in (401,403,429):return 'restricted'
    return 'technical_error'
CHALLENGE=re.compile(r'请完成.{0,12}(?:人机|安全|身份|访问)验证|请输入验证码|访问验证|人机验证|安全校验|verify you are human|access denied|captcha required',re.I)
def restricted_page(doc):
    return any(BAD_TITLE.search(t) or CHALLENGE.search(t) for t in (doc.title,doc.h1,doc.og_title) if t) or bool(WALL.search(' '.join(doc.parts[:25])) or CHALLENGE.search(' '.join(doc.parts[:25])))
def select_failure(reasons):
    return next((r for r in ('restricted','robots_denied','robots_unavailable','technical_error') if r in reasons),'technical_error')

def day(value):
    m=DATE_RE.match((value or '').strip())
    if not m:return None
    try:return datetime(*map(int,m.groups())).date().isoformat()
    except ValueError:return None
def rss_day(value):
    try:
        d=parsedate_to_datetime(value)
        if d.tzinfo is None:return None
        return d.astimezone(TZ).date().isoformat()
    except (ValueError,TypeError,OverflowError):return None
def canonical_title(t,src):
    # Strip only explicit publisher suffixes, not subjects, action, scope or numbers.
    t=clean(t).strip()
    names=[src.get('name',''),*src.get('aliases',[])]
    for name in sorted(set(names),key=len,reverse=True):
        if not name:continue
        t=re.sub(r'\s*[-_|｜–—]\s*'+re.escape(name)+r'\s*$','',t,flags=re.I)
    return norm(t)
def same_title(expected,actual,src):
    a,b=canonical_title(expected,src),canonical_title(actual,src)
    numbers=lambda t:re.findall(r'\d+(?:[.,．]\d+)*',t)
    return len(a)>=14 and a==b and numbers(expected)==numbers(actual) and document_numbers(expected)==document_numbers(actual)

def explicit_date(doc):
    dates={d for k in DATE_META if (d:=day(doc.meta.get(k)))}
    return next(iter(dates)) if len(dates)==1 else None
def permitted(link,src,article=False):
    return bool(host_of(link) and source_for_url(link,SOURCE_REGISTRY,article=article)==src)
def route(row):
    # Publisher named by aggregator, never infer from subject or search title.
    return by_alias(row[6],SOURCE_REGISTRY)
class Links(HTMLParser):
    """Read explicit article-item dates without assigning adjacent links' dates."""
    VOID={'meta','link','br','hr','img','input','source','area','wbr','embed','param'}
    ITEM=re.compile(r'^(?:news[-_]item|article[-_]item|list[-_]item|article[-_]card|news[-_]card|record)$',re.I)
    DATE_FIELD=re.compile(r'^(?:date|time|pub[-_]?date|pub[-_]?time|publish[-_]?date|publish[-_]?time|published[-_]?at|article[-_]?date)$',re.I)
    def __init__(self,base):
        super().__init__(convert_charrefs=True);self.base=base;self.items=[];self.stack=[];self.anchor=None
    def container(self):
        return next((f['container'] for f in reversed(self.stack) if f.get('container') is not None),None)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);tokens=(a.get('class','')+' '+a.get('id','')).split()
        frame={'tag':tag}
        if tag in ('li','article','tr') or (tag in ('div','section') and any(self.ITEM.fullmatch(x) for x in tokens)):
            parent=self.container()
            if parent is not None:parent['nested']=True
            frame['container']={'links':[],'dates':set(),'nested':False}
        if tag=='a' and a.get('href'):
            self.anchor={'link':a['href'],'title':a.get('title',''),'buf':[],'container':self.container()}
        if tag=='time' or (tag in ('span','div','em','small','p') and any(self.DATE_FIELD.fullmatch(x) for x in tokens)):
            # A date field inside an anchor is part of that anchor, not an
            # independent sibling date. Don't guess which nested article it names.
            if self.anchor is None and self.container() is not None:
                frame['date']={'container':self.container(),'buf':[],'datetime':a.get('datetime','')}
        if tag not in self.VOID:self.stack.append(frame)
    def handle_data(self,data):
        if self.anchor is not None:self.anchor['buf'].append(data)
        for f in self.stack:
            if f.get('date'):f['date']['buf'].append(data)
    def add_anchor(self):
        a=self.anchor;self.anchor=None
        if not a:return
        t=clean(a['title'] or ''.join(a['buf']));pub=None
        m=re.search(r'\s*\[(20\d{2}-\d{2}-\d{2})\]$',t)
        if m:pub=exact_day(m[1]);t=t[:m.start()]
        item=(urljoin(self.base,a['link']),t,pub,'publication' if pub else None)
        if a['container'] is None:self.items.append(item)
        else:a['container']['links'].append(item)
    def close_frame(self,frame):
        date_field=frame.get('date')
        if date_field:
            vals=[day(date_field['datetime']),day(clean(''.join(date_field['buf'])))]
            date_field['container']['dates'].update(v for v in vals if v)
        container=frame.get('container')
        if container is None:return
        links=container['links'];dates=container['dates']
        unique=len(links)==1 and not container['nested']
        for u,t,pub,kind in links:
            if unique:
                choices=dates|({pub} if pub else set())
                if len(choices)>1:pub=None;kind='conflict'
                elif choices:pub=next(iter(choices));kind='publication'
            elif dates and not pub:kind='conflict'
            self.items.append((u,t,pub,kind))
    def handle_endtag(self,tag):
        if tag=='a':self.add_anchor()
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i]['tag']==tag:
                closing=self.stack[i:];self.stack=self.stack[:i]
                for frame in reversed(closing):self.close_frame(frame)
                break
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in self.VOID:self.handle_endtag(tag)
    def close(self):
        super().close();self.add_anchor()
        for frame in reversed(self.stack):self.close_frame(frame)
        self.stack=[]
def candidates_for(row,src,fetch=get_public):
    """Only allowlisted publisher-owned channels or transparent direct RSS links."""
    observed={};completed=0;failures=[]
    def add(link,title,pub,method,date_kind='publication'):
        if permitted(link,src,True) and same_title(row[3],title,src):
            prev=observed.get(link)
            if prev and (prev.get('date_kind')=='conflict' or date_kind=='conflict' or (pub and prev.get('date') and pub!=prev['date'])):
                observed[link]={'url':link,'date':None,'method':method,'date_kind':'conflict'}
            elif not prev or (pub and (not prev['date'] or (prev.get('date_kind')=='archive_day' and date_kind=='publication'))):
                observed[link]={'url':link,'date':pub,'method':method,'date_kind':date_kind}
    if permitted(row[7],src,True):add(row[7],row[3],None,'existing_publisher_url')
    for rss in src.get('feeds',[])[:1]:
        try:
            raw,_,_=fetch(rss,lambda x:permitted(x,src),timeout=10)
            root=ET.fromstring(raw)
            if root.find('channel') is None:raise ValueError('rss')
            completed+=1
            for item in root.findall('.//item')[:200]:
                add(item.findtext('link') or '',item.findtext('title') or '',rss_day(item.findtext('pubDate')),'publisher_rss')
        except Exception as exc:failures.append(failure_reason(exc))
    archive_urls=date_index_urls(src,row[2],datetime.now(TZ))
    for index in [*archive_urls,*src.get('indexes',[])][:2]:
        try:
            raw,final,headers=fetch(index,lambda x:permitted(x,src),timeout=10)
            decoded=decode_body(raw,headers)
            check=PublicArticle();check.feed(decoded)
            if restricted_page(check):raise ReadFailure('restricted')
            parser=Links(final);parser.feed(decoded);parser.close()
            if not parser.items:raise ValueError('no visible index links')
            completed+=1
            for link,title,pub,kind in parser.items[:1500]:
                # Exact configured dated archive can identify a discovery day,
                # never substitute for an independently evidenced publication day.
                if not pub and kind!='conflict' and index in archive_urls and final==index:
                    pub=exact_day(row[2]);kind='archive_day'
                add(link,title,pub,'publisher_index',kind)
        except Exception as exc:failures.append(failure_reason(exc))
    # Publisher-declared news sitemaps can expose historical article title/date
    # without any search wrapper. Only production checked robots text is accepted.
    if not observed and _ACTIVE_BUDGET and not _ACTIVE_BUDGET.exhausted:
        try:
            from publisher_sitemaps import discover_news
            hosts=[h for h in src.get('exact_hosts',[]) if h in _ROBOTS_TEXT]
            if not hosts and src.get('exact_hosts'):
                host=src['exact_hosts'][0];permit_robots('https://'+host+'/')
                hosts=[host] if host in _ROBOTS_TEXT else []
            if hosts:
                entries=discover_news(src,{h:_ROBOTS_TEXT[h] for h in hosts},
                    lambda link:fetch(link,lambda x:permitted(x,src),timeout=10)[0],
                    row[2],datetime.now(TZ),limit=100)
                completed+=1
                for title,link,pub in entries:add(link,title,pub,'publisher_news_sitemap')
        except Exception as exc:failures.append(failure_reason(exc))
    publisher_completed=completed;publisher_failures=list(failures)
    # A generic public RSS result is only a discovery aid. Do not open, decode,
    # extract from, or follow opaque wrapper URLs. Only direct result URLs qualify.
    if not observed and not (_ACTIVE_BUDGET and _ACTIVE_BUDGET.exhausted):
        domain=src['domains'][0]
        query='"'+row[3]+'" site:'+domain
        endpoint='https://www.bing.com/news/search?format=rss&setlang=zh-cn&mkt=zh-CN&q='+quote(query)
        try:
            raw,_,_=fetch(endpoint,lambda x:host_of(x) in {'www.bing.com','bing.com'},timeout=10)
            root=ET.fromstring(raw)
            if root.find('channel') is None:raise ValueError('rss')
            completed+=1
            for item in root.findall('.//item')[:30]:
                link=item.findtext('link') or ''
                add(link,item.findtext('title') or '',None,'search_rss_direct')
        except Exception as exc:failures.append(failure_reason(exc))
    return list(observed.values()),(publisher_completed if publisher_failures else completed),(publisher_failures or failures)
def verify_candidate(row,q,src,candidate,fetch=get_public):
    u=candidate['url']
    try:
        raw,final,headers=fetch(u,lambda x:permitted(x,src,True),timeout=12)
        if not permitted(final,src,True):return None,'not_supported'
        if 'html' not in headers.get('Content-Type','').lower():return None,'body_too_short'
        body=decode_body(raw,headers);doc=PublicArticle();doc.feed(body)
    except Exception as exc:return None,failure_reason(exc)
    titles=[t for t in (doc.h1,doc.og_title,doc.title) if t]
    if restricted_page(doc):return None,'restricted'
    if not titles or not any(same_title(row[3],t,src) for t in titles):return None,'title_mismatch'
    # A headline-bearing primary h1 must itself agree. Do not accept a keyword
    # match in a generic site title when actual primary article is different.
    if doc.h1 and len(norm(doc.h1))>=14 and not same_title(row[3],doc.h1,src):return None,'title_mismatch'
    if not candidates_have_body(doc.parts):
        fallback=ScopedParagraphs();fallback.feed(body);fallback.flush();doc.parts=fallback.parts
    if restricted_page(doc):return None,'restricted'
    if not candidates_have_body(doc.parts):return None,'body_too_short'
    # A substantive shared subject phrase must also occur in the body.
    subject=canonical_title(row[3],src); body_norm=norm(' '.join(p for p in doc.parts if len(norm(p))>=30 and BODY_HINT.search(p) and not NOISE_P.search(p)));
    if not any(subject[i:i+7] in body_norm for i in range(len(subject)-6)):
        return None,'body_subject_mismatch'
    # Exact headline on stated publisher + substantive public body + publication day.
    publication_values={d for k in DATE_META if (d:=day(doc.meta.get(k)))}
    if len(publication_values)>1:return None,'date_mismatch'
    found=explicit_date(doc);publisher_day=candidate.get('date')
    if candidate.get('date_kind')=='conflict':return None,'date_mismatch'
    if found and publisher_day and found!=publisher_day:return None,'date_mismatch'
    pub=found or (publisher_day if candidate.get('date_kind')!='archive_day' else None)
    if not pub:return None,'publication_date_unknown'
    expected=exact_day(q.get('publication_date')) if q.get('date_status')=='confirmed' else exact_day(row[2])
    if not expected or pub!=expected:return None,'date_mismatch'
    return dict(source_url=final,source=src['name'],title=next(t for t in titles if same_title(row[3],t,src)),
                publication_date=pub,date_evidence='发布者正文日期元数据' if found else '发布者自有栏目/RSS/news sitemap明示日期',
                verified_final_url=final,article_type='publisher_article',body_chars=sum(len(norm(p)) for p in doc.parts if len(norm(p))>=30 and BODY_HINT.search(p) and not NOISE_P.search(p)),method=candidate['method'],evidence='既有报道标明发布方；该发布者域文章路径、完整标题及发布日期一致；公开正文实质段落通过检查（不等于独立事实核验）'),None
def resolve(row,q,src,fetch=get_public):
    candidates,ok,fail=candidates_for(row,src,fetch)
    if not candidates:return None,('unavailable',select_failure(fail),None) if not ok and fail else ('not_found','no_candidate',None)
    # Never choose among several equally titled article URLs without evidence.
    if len(candidates)>DETAIL_LIMIT:return None,('ambiguous','ambiguous',None)
    explicit=[c for c in candidates if c['method'] in ('publisher_rss','publisher_index','publisher_news_sitemap') and c['date']==exact_day(row[2])]
    candidate_hint=explicit[0] if len(candidates)==len(explicit)==1 else None
    successes=[];reasons=[]
    for candidate in candidates:
        result,reason=verify_candidate(row,q,src,candidate,fetch)
        if result:successes.append(result)
        else:reasons.append(reason)
    if len({r['source_url'] for r in successes})==1 and len(successes)==len(candidates):return successes[0],('verified',None,candidate_hint)
    if len({r['source_url'] for r in successes})==1 and reasons and all(reason in ('date_mismatch','title_mismatch','body_subject_mismatch') for reason in reasons):
        return successes[0],('verified',None,candidate_hint)
    if successes:return None,('ambiguous','ambiguous',None) # another exact candidate not ruled out
    return None,('unavailable' if reasons and all(r in ('technical_error','robots_unavailable','robots_denied','restricted') for r in reasons) else 'not_found',reasons[0] if len(set(reasons))==1 else 'ambiguous',candidate_hint)
def eligible(feed):
    seen=set()
    for row in feed.get('rows',[]):
        if not isinstance(row,list) or len(row)!=8 or row[7] in seen:continue
        seen.add(row[7]);q=feed.get('quality',{}).get(row[7],{})
        if q.get('link_status')=='direct_verified':continue
        yield row,q,route(row)
def due(record,now):
    last=dt(record.get('last_attempt_at'))
    if not last:return True
    if record.get('status')=='verified':return now-last>=timedelta(days=30)
    return now-last>=timedelta(hours=min(168,24*2**min(int(record.get('consecutive_failures',0)),3)))
def select(rows,records,now,limit):
    # Least recently attempted publisher first; oldest untouched record within
    # publisher; one record per publisher per run prevents dominant brands starving others.
    pending=[x for x in rows if x[2] and due(records.get(x[0][7],{}),now)]
    prior={}
    for r,q,s in rows:
        if not s:continue
        when=dt(records.get(r[7],{}).get('last_attempt_at'))
        if when:prior[s['name']]=max(when,prior.get(s['name'],when))
    start=datetime.min.replace(tzinfo=timezone.utc)
    pending.sort(key=lambda x:(prior.get(x[2]['name'],start),dt(records.get(x[0][7],{}).get('last_attempt_at')) or start,-int((exact_day(x[0][2]) or '1900-01-01').replace('-','')),x[0][7]))
    selected=[];seen=set();remaining=[]
    for x in pending:
        if x[2]['name'] not in seen:seen.add(x[2]['name']);selected.append(x)
        else:remaining.append(x)
        if len(selected)>=limit:break
    # If fewer publishers than the budget, reuse their own index responses
    # for up to a second distinct report. New publisher first; no monopolization.
    extra=set()
    for x in remaining:
        if len(selected)>=limit:break
        if x[2]['name'] not in extra:extra.add(x[2]['name']);selected.append(x)
    return selected
_ROBOTS={}
_ROBOTS_TEXT={}
_LAST_HOST_REQUEST={}
class BudgetExceeded(Exception):pass
class Budget:
    def __init__(self,maxwall=180,max_requests=30):
        self.deadline=time.monotonic()+maxwall;self.remaining=max_requests;self.exhausted=False
    def request(self,link,permit,timeout=10):
        left=self.deadline-time.monotonic()
        if self.remaining<=0 or left<1:
            self.exhausted=True;raise BudgetExceeded()
        self.remaining-=1
        return get_public(link,permit,timeout=min(timeout,max(1,left)))
_ACTIVE_BUDGET=None
def bounded_public(link,permit,timeout=10):
    if _ACTIVE_BUDGET:
        host=host_of(link);policy=_ROBOTS.get(host)
        delay=0.6
        if isinstance(policy,RobotFileParser):
            delay=max(delay,policy.crawl_delay('FinFirstIndexer') or policy.crawl_delay('*') or 0)
        pause=max(0,delay-(time.monotonic()-_LAST_HOST_REQUEST.get(host,0)))
        if time.monotonic()+pause+1>=_ACTIVE_BUDGET.deadline:
            _ACTIVE_BUDGET.exhausted=True;raise BudgetExceeded()
        if pause:time.sleep(pause)
        _LAST_HOST_REQUEST[host]=time.monotonic()
        return _ACTIVE_BUDGET.request(link,permit,timeout)
    return get_public(link,permit,timeout)

def permit_robots(link):
    """Fail closed, cache per exact HTTPS host for this short-lived process."""
    host=host_of(link)
    if not host:return False
    if host not in _ROBOTS:
        robots='https://'+host+'/robots.txt';rp=RobotFileParser()
        try:
            raw,final,_=bounded_public(robots,lambda x:host_of(x)==host,timeout=8)
            if b'<html' in raw[:200].lower():raise ValueError('non-robots page')
            _ROBOTS_TEXT[host]=raw.decode('utf8',errors='replace')
            rp.parse(_ROBOTS_TEXT[host].splitlines())
            _ROBOTS[host]=rp
        except HTTPError as err:
            _ROBOTS[host]=True if err.code in (404,410) else False
        except Exception:_ROBOTS[host]=False
    policy=_ROBOTS[host]
    return policy is True or (policy is not False and policy.can_fetch('FinFirstIndexer',link))
def check_new_public_access(link,permit,timeout=10):
    if not permit(link):raise ReadFailure('not_supported')
    if not permit_robots(link):
        raise ReadFailure('robots_unavailable' if _ROBOTS.get(host_of(link)) is False else 'robots_denied')
    # Redirects must independently satisfy allowlist and robots (same host only).
    return bounded_public(link,lambda target:permit(target) and host_of(target)==host_of(link) and permit_robots(target),timeout=timeout)
def robots_fetch():
    return check_new_public_access
def run(feed,old,now,limit=6,fetch=get_public,clock=None):
    cache={}
    def cached_fetch(link,permit,timeout=10):
        if not permit(link):raise ValueError('not permitted')
        if link not in cache:
            try:cache[link]=fetch(link,permit,timeout=timeout)
            except Exception as exc:cache[link]=ReadFailure(failure_reason(exc))
        result=cache[link]
        if isinstance(result,Exception):raise result
        if not result or not permit(result[1]):raise ReadFailure('not_supported')
        return result
    rows=list(eligible(feed));records=dict(old.get('records',{}));attempted=select(rows,records,now,limit)
    stats=dict(deferred=0,indexed=len(feed.get('rows',[])),existing_direct=len(feed.get('rows',[]))-len(rows),eligible=sum(bool(s) for _,_,s in rows),unsupported=sum(not s for _,_,s in rows),attempted=len(attempted),new_verified=0,not_found=0,ambiguous=0,unavailable=0)
    processed=0
    for row,q,src in attempted:
        if _ACTIVE_BUDGET and _ACTIVE_BUDGET.exhausted:break
        u=row[7];prev=records.get(u,{});started=clock() if clock else now
        data,(status,reason,hint)=resolve(row,q,src,cached_fetch);end=clock() if clock else now
        if _ACTIVE_BUDGET and _ACTIVE_BUDGET.exhausted:break
        out=dict(prev,last_attempt_at=started.isoformat(),checked_at=end.isoformat(),attempt_status=status,reason_code=reason)
        if data:
            out.update(data,status='verified',last_success_at=end.isoformat(),last_read_at=end.isoformat(),first_verified_at=prev.get('first_verified_at') or end.isoformat(),consecutive_failures=0)
            stats['new_verified']+=int(prev.get('status')!='verified')
        else:
            if prev.get('status')!='verified':
                out['status']=status
                if hint and reason in ('body_too_short','technical_error','publication_date_unknown','robots_unavailable','robots_denied','restricted'):
                    out.update(candidate_url=hint['url'],candidate_date=hint['date'],candidate_publication_date=hint['date'] if hint.get('date_kind')!='archive_day' else None,candidate_date_kind=hint.get('date_kind') or 'publication',
                    candidate_method=hint['method'],candidate_title=row[3],candidate_source_name=src['name'],
                    candidate_checked_at=end.isoformat(),candidate_article_type='publisher_article',
                    candidate_evidence=('发布者明确按日归档的栏目提供同标题及白名单文章路径；归档日期不等于正式发布日期，正文待核' if hint.get('date_kind')=='archive_day' else '发布者自有栏目、RSS或新闻站点地图提供同标题同日期及白名单文章路径；正文尚未核验'))
                else:
                    for key in list(out):
                        if key.startswith('candidate_'):out.pop(key,None)
            out['consecutive_failures']=int(prev.get('consecutive_failures',0))+1;stats[status]+=1
        records[u]=out;processed+=1
    stats['deferred']=len(attempted)-processed;stats['attempted']=processed
    stats['verified']=sum(records.get(r[7],{}).get('status')=='verified' for r,_,_ in rows)
    stats['status']='budget_deferred' if stats['deferred'] else ('no_due' if not attempted else ('failed' if stats['unavailable']==len(attempted) else 'partial' if stats['unavailable'] else 'completed'))
    return dict(schema_version=1,generated_at=(clock() if clock else now).isoformat(),records=records,stats=stats)
def main():
    global _ACTIVE_BUDGET
    p=argparse.ArgumentParser();p.add_argument('--feed',type=Path,default=ROOT/'finfirst/feed.json');p.add_argument('--output',type=Path,default=DEFAULT_OUTPUT);p.add_argument('--limit',type=int,default=6);a=p.parse_args()
    if not 1<=a.limit<=MAX_LIMIT:p.error('limit must be 1..10')
    feed=json.loads(a.feed.read_text(encoding='utf8'))
    if not isinstance(feed.get('rows'),list) or not feed['rows']:raise ValueError('invalid feed')
    old=json.loads(a.output.read_text(encoding='utf8')) if a.output.exists() else {}
    _ACTIVE_BUDGET=Budget()
    result=run(feed,old,datetime.now(TZ),a.limit,fetch=robots_fetch(),clock=lambda:datetime.now(TZ))
    temp=a.output.with_suffix('.tmp');temp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');os.replace(temp,a.output)
    print(json.dumps(result['stats'],ensure_ascii=False))
if __name__=='__main__':main()
