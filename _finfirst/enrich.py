"""Bounded automatic source-grounded detail extraction for public FinFirst records.

This task is deliberately independent of the collector: it never rewrites feed.json,
creates new case/event claims, or treats extracting a paragraph as a new real-world event.
"""
import argparse, json, re, os, hashlib, unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from html.parser import HTMLParser
from difflib import SequenceMatcher
from collect import BASE, TZ, source_for, host_of, get_public, clean, SOURCE_REGISTRY
from source_catalog import source_for_url

ROOT=BASE.parent
DEFAULT_FEED=ROOT/'finfirst/feed.json'
DEFAULT_OUTPUT=ROOT/'finfirst/details.json'
DEFAULT_LIMIT=6
MAX_LIMIT=10
VALID_STATUS={'ready','partial','insufficient'}
BLOCK_TAGS={'script','style','head','nav','header','footer','aside','form','button','iframe','noscript','svg'}
BLOCK_CLASS=re.compile(r'(^|[ _-])(nav|navigation|footer|header|sidebar|related|recommend|share|comment|advert|ads|copyright|breadcrumb|attachment)([ _-]|$)',re.I)
WALL=re.compile(r'登录后(?:查看|阅读)全文|付费阅读|订阅后继续阅读|会员专享|访问受限|验证码|访问过于频繁|跳转登录|访问被拒绝')
BAD_TITLE=re.compile(r'登录页面|用户登录|访问受限|错误页面|404|403|验证码|验证访问|请开启JavaScript',re.I)
TITLE_DOC=re.compile(r'[\u3400-\u9fffA-Za-z]{2,18}〔\s*20\d{2}\s*〕\s*\d+\s*号')
BODY_HINT=re.compile(r'发布|印发|施行|规定|要求|开展|试点|政策|金融|银行|财政|投资|融资|资金|保险|债券|企业|措施|通知|业务|交易|监管')
NOISE_P=re.compile(r'^(?:责任编辑|编辑|作者|来源|文章来源|发布时间|相关阅读|相关报道|附件下载|点击查看|扫一扫|网站地图|版权声明|分享到|打印|字号|【?附件[:：]?】?)\b|\.(?:pdf|ofd|docx?|xlsx?|zip)(?![a-zA-Z0-9])',re.I)
HOSTS_AGG={'news.google.com','www.bing.com','bing.com','cn.bing.com'}

def dt(value):
    if not isinstance(value,str):return None
    try:
        d=datetime.fromisoformat(value)
        return d if d.tzinfo is not None else None
    except (TypeError,ValueError,OverflowError):return None
def norm(s):return re.sub(r'[^a-zA-Z0-9\u3400-\u9fff]','',s or '').lower()
def eligible_rows(feed):
    q=feed.get('quality',{});aliases=feed.get('aliases',{})
    seen=set();eligible=[];unsupported=0;ineligible=0
    for r in feed.get('rows',[]):
        if not isinstance(r,list) or len(r)!=8 or not all(isinstance(v,str) for v in r):continue
        u=r[7]
        if u in seen or u in aliases:continue
        seen.add(u);meta=q.get(u,{})
        if host_of(u) in HOSTS_AGG or meta.get('link_status') not in ('direct_verified','publisher_unverified'):
            ineligible+=1;continue
        src=source_for_url(u,SOURCE_REGISTRY,article=True)
        if not src:unsupported+=1;continue
        # exact article URL; no arbitrary redirects to new hosts.
        eligible.append((r,meta,src))
    return eligible,unsupported,ineligible
def due(record,now):
    attempt=dt(record.get('last_attempt_at'))
    if not attempt:return True
    hours={'ready':336,'partial':120,'insufficient':48}.get(record.get('status'),48)
    if record.get('attempt_status')=='failed':
        failures=max(1,min(int(record.get('consecutive_failures',1) or 1),8))
        hours=min(168,12*(2**(failures-1)))
    if record.get('attempt_status')=='insufficient':hours=min(hours,48)
    return now-attempt>=timedelta(hours=hours)
def select(eligible,records,now,limit):
    """Fair alternation of never-attempted and overdue checks; one per publisher."""
    due_candidates=[(r,q,s) for r,q,s in eligible if due(records.get(r[7],{}),now)]
    new=[];retry=[]
    for item in due_candidates:
        r,q,s=item;old=records.get(r[7],{})
        (retry if dt(old.get('last_attempt_at')) else new).append(item)
    new.sort(key=lambda x:(x[2]['category'] in ('中央机构','地方政府'),x[1].get('link_status')=='direct_verified',x[0][2],x[0][7]),reverse=True)
    retry.sort(key=lambda x:(dt(records[x[0][7]]['last_attempt_at']),x[0][7]))
    result=[];publishers=set()
    while len(result)<limit and (new or retry):
        # On a one-slot run, alternate when old pending material exists; use
        # the last-attempt time to prefer an overdue check over starvation.
        queues=(retry,new) if len(result)%2 or (limit==1 and retry and now-dt(records[retry[0][0][7]]['last_attempt_at'])>=timedelta(days=7)) else (new,retry)
        selected=None
        for queue in queues:
            while queue:
                candidate=queue.pop(0)
                if candidate[2]['name'] in publishers:continue
                selected=candidate;break
            if selected:break
        if selected is None:break
        publishers.add(selected[2]['name']);result.append(selected)
    return result,len(due_candidates)

class PublicArticle(HTMLParser):
    """Collect paragraph candidates in document order; omit explicit page chrome and scripts."""
    def __init__(self):
        super().__init__(convert_charrefs=True);self.stack=[];self.title='';self.og_title='';self.h1='';self.parts=[];self.active=None;self.buf=[];self.meta={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);void=tag in ('meta','link','br','hr','img','input','source','area','wbr','embed','param')
        parent_block=bool(self.stack and self.stack[-1][1])
        blocked=parent_block or (tag in BLOCK_TAGS and tag not in ('head',)) or bool(BLOCK_CLASS.search(a.get('class','')+' '+a.get('id','')))
        if tag=='meta':
            if a.get('property','').lower()=='og:title':self.og_title=a.get('content','')
            for key in ('name','property','itemprop'):
                if a.get(key) and a.get('content'):self.meta[a[key].lower()]=clean(a['content'])
        if not void:self.stack.append((tag,blocked))
        if self.active is None and tag in ('title','h1','p') and not blocked:
            self.active=tag;self.buf=[]
    def handle_endtag(self,tag):
        if self.active==tag:
            value=clean(''.join(self.buf));self.active=None
            if tag=='title':self.title=value
            elif tag=='h1' and not self.h1:self.h1=value
            elif tag=='p':
                if len(self.parts)<90:self.parts.append(value[:5000])
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                self.stack=self.stack[:i];break
    def handle_data(self,data):
        if self.active and not (self.stack and self.stack[-1][1]):self.buf.append(data)
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs);self.handle_endtag(tag)
class ScopedParagraphs(HTMLParser):
    # Explicit article-body containers only. Some official notices use spans + BR
    # rather than paragraph tags. Never collect arbitrary div or navigation text.
    BODY_CLASSES={'article_con','article-content','article_content','trs_editor','detail-content','detailcontent'}
    def __init__(self):
        super().__init__(convert_charrefs=True);self.stack=[];self.buf=[];self.parts=[]
    def flush(self):
        value=clean(''.join(self.buf));self.buf=[]
        if value and len(self.parts)<90:self.parts.append(value[:5000])
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);parent_scope=self.stack[-1][1] if self.stack else False;parent_block=self.stack[-1][2] if self.stack else False
        tokens=set(re.split(r'\s+',a.get('class','').lower()+' '+a.get('id','').lower()))
        scoped=parent_scope or bool(tokens & self.BODY_CLASSES)
        blocked=parent_block or tag in BLOCK_TAGS or bool(BLOCK_CLASS.search(a.get('class','')+' '+a.get('id','')))
        if scoped and tag in ('br','p','div','li','section'):self.flush()
        if tag not in ('meta','link','br','hr','img','input','source','area','wbr','embed','param'):
            self.stack.append((tag,scoped,blocked))
    def handle_endtag(self,tag):
        if self.stack and self.stack[-1][1] and tag in ('p','div','li','section'):self.flush()
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:self.stack=self.stack[:i];break
    def handle_data(self,text):
        if self.stack and self.stack[-1][1] and not self.stack[-1][2]:self.buf.append(text)
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs);self.handle_endtag(tag)
def document_numbers(text):
    return {norm(x) for x in TITLE_DOC.findall(text or '')}
def decode_body(content,headers):
    charset=headers.get_content_charset()
    if not charset:
        hint=re.search(rb'<meta[^>]+charset\s*=\s*["\']?([a-zA-Z0-9-]+)',content[:4096],re.I)
        charset=hint.group(1).decode('ascii') if hint else 'utf-8'
    try:return content.decode(charset,errors='replace')
    except LookupError:return content.decode('utf-8',errors='replace')
def title_matches(expected,actual,verified):
    a,b=norm(expected),norm(actual)
    if not a or not b or BAD_TITLE.search(actual):return False
    expected_docs=document_numbers(expected);actual_docs=document_numbers(actual)
    if expected_docs and actual_docs and expected_docs.isdisjoint(actual_docs):return False
    if len(a)>=10 and a in b:return True
    if len(b)>=10 and b in a:return True
    if expected_docs and actual_docs and not expected_docs.isdisjoint(actual_docs):return True
    if not verified:return False
    # A previously manually verified exact URL may have an editorial headline.
    # Accept only substantial contiguous overlap of the live source headline.
    common=SequenceMatcher(None,a,b,autojunk=False).find_longest_match().size
    return common>=12 and common/min(len(a),len(b))>=.45
def candidates_have_body(parts):
    usable=[p for p in parts if isinstance(p,str) and len(norm(p))>=30 and not NOISE_P.search(p) and BODY_HINT.search(p)]
    return len(usable)>=1 and sum(min(len(norm(p)),350) for p in usable)>=70
def reviewed_source_context(row):
    path=BASE/'event_review.json'
    if path.exists():
        try:
            review=json.loads(path.read_text(encoding='utf8'))
            for group in review.get('groups',[]):
                for source in group.get('sources',[]):
                    if source.get('url')==row[7] and source.get('evidence') and source.get('title'):return group,source
        except (ValueError,TypeError,OSError):pass
    return None,None
def scoped_parts(row,parts):
    # The pure extractor itself limits narrow-title entity values. Existing
    # source review metadata only adds an explanatory scope note, never selects
    # the article queue or changes the candidate text.
    group,source=reviewed_source_context(row)
    if group and source and re.search(r'本页.{0,10}(?:同时|还).{0,8}(?:覆盖|涉及|包含)|多主体|多案例|发布会.{0,8}(?:其他|多个|全市)',source.get('evidence','')):
        return parts,'原文覆盖多个主体；规则抽取按标题主体限制数值，不能把整篇其他企业或全地区指标当作本案例事实。'
    return parts,'以下为原文范围内的短事实线索，不能单独证明个案首创或实际成效。'
def expected_titles(row,feed):
    result=[row[3]]
    rid=feed.get('report_url_index',{}).get(row[7])
    rp=feed.get('reports',{}).get(rid,{})
    if rp.get('url')==row[7] and rp.get('title'):result.append(rp['title'])
    # Existing curator-reviewed exact source titles are not a manually maintained enrichment queue.
    group,source=reviewed_source_context(row)
    if source:result.append(source['title'])
    return result
def fetch_article(row,q,src,feed,on_http=None):
    u=row[7]
    fetch=get_public
    if src.get('catalogue_note'):
        from resolve_sources import check_new_public_access
        fetch=check_new_public_access
    content,final,headers=fetch(u,lambda candidate:source_for_url(candidate,SOURCE_REGISTRY,article=True)==src,timeout=14)
    if on_http:on_http()  # An HTTP response is not a verified article or a readable body.
    # A redirect within the publisher is allowed only when the target matches
    # the expected headline. No PDF downloads, auth prompts or paywall routes.
    if 'html' not in headers.get('Content-Type','').lower():raise ValueError('not_html')
    body=decode_body(content,headers);doc=PublicArticle();doc.feed(body)
    verified=q.get('link_status')=='direct_verified'
    actuals=[doc.h1,doc.og_title,doc.title]
    if any(BAD_TITLE.search(t) for t in actuals if t):raise ValueError('access_or_error_page')
    expected=expected_titles(row,feed)
    expected_docs={d for title in expected for d in document_numbers(title)}
    actual_docs={d for title in actuals for d in document_numbers(title)}
    if expected_docs and actual_docs and expected_docs.isdisjoint(actual_docs):raise ValueError('title_not_matched')
    doc.verified_title=next((t for t in actuals if any(title_matches(title,t,verified) for title in expected)),None)
    if not doc.verified_title:raise ValueError('title_not_matched')
    if q.get('resolution_origin'):
        from resolve_sources import same_title
        if not same_title(row[3],doc.verified_title,src) or (doc.h1 and len(norm(doc.h1))>=14 and not same_title(row[3],doc.h1,src)):
            raise ValueError('title_not_matched')
    if WALL.search(' '.join(doc.parts[:25])):raise ValueError('restricted_page')
    if not doc.parts or not candidates_have_body(doc.parts):
        fallback=ScopedParagraphs();fallback.feed(body);fallback.flush()
        if not candidates_have_body(fallback.parts):
            short=[clean(p) for p in (fallback.parts or doc.parts) if p and not NOISE_P.search(p) and BODY_HINT.search(p)]
            if short and sum(len(norm(p)) for p in short)<70:raise ValueError('body_too_short')
            raise ValueError('no_public_body')
        doc.parts=fallback.parts
        if WALL.search(' '.join(doc.parts[:25])):raise ValueError('restricted_page')
    doc.content_complete_candidate=len(content)<1000000 and len(doc.parts)<90 and all(len(p)<5000 for p in doc.parts)
    return doc,final

def content_identity(doc):
    """Exact long verified paragraph content only, never a title/summary fingerprint."""
    if not getattr(doc,'content_complete_candidate',False):return None
    parts=[re.sub(r'\s+','',unicodedata.normalize('NFC',p)).strip()
           for p in doc.parts if isinstance(p,str) and not NOISE_P.search(p)]
    parts=[p for p in parts if p]
    if len({p for p in parts if len(p)>=40})<3 or sum(len(p) for p in parts)<500 or sum(bool(BODY_HINT.search(p)) for p in parts)<2:return None
    text='\n'.join(parts)
    return dict(version=1,sha256=hashlib.sha256(text.encode('utf8')).hexdigest(),
                chars=sum(len(p) for p in parts),paragraphs=len(parts))

def formal_document_identity(doc,row,q,src):
    if src.get('category') not in ('中央机构','地方政府') or q.get('content_type')!='policy_document':return None
    if re.search('转载|转引|转述|据.{1,10}报道',row[6]+str(q.get('evidence',''))):return None
    issuer_keys=('发文机关','发文单位','发文机构')
    docket_keys=('发文字号','文号')
    issuer_key=next((k for k in issuer_keys if doc.meta.get(k)),None);docket_key=next((k for k in docket_keys if doc.meta.get(k)),None)
    if not issuer_key or not docket_key:return None
    issuer=doc.meta[issuer_key];docket=doc.meta[docket_key]
    # The original publisher must match the explicit issuing authority field.
    if norm(src['name']) not in norm(issuer) or not re.search(r'〔\s*20\d{2}\s*〕\s*\d+\s*号',docket):return None
    return dict(issuer=issuer,docket=docket,verified=True,origin='publication_header',role='formal_publication',
                issuer_evidence=issuer_key+'：'+issuer,docket_evidence=docket_key+'：'+docket)
def sanitized_detail(detail,row):
    if not isinstance(detail,dict) or detail.get('status') not in VALID_STATUS or detail.get('source_url',row[7])!=row[7]:raise ValueError('bad_detail_result')
    safe=[];total=0
    for sec in detail.get('sections',[]):
        if not isinstance(sec,dict):continue
        if len(safe)>=6:break
        label=clean(str(sec.get('label','')))[:40];text=clean(str(sec.get('text','')))[:150];locator=clean(str(sec.get('locator','')))[:90]
        if not label or not text or not locator:continue
        if total+len(text)>480:break
        total+=len(text)
        value={'label':label,'text':text,'locator':locator}
        if isinstance(sec.get('kind'),str):value['kind']=clean(sec['kind'])[:40]
        if isinstance(sec.get('excerpt'),bool):value['excerpt']=sec['excerpt']
        value['source_url']=row[7]
        safe.append(value)
    status=detail['status']
    if not safe:status='insufficient'
    return dict(status=status,sections=safe,source_url=row[7],source=row[6],title=row[3],
                method=clean(str(detail.get('method') or '规则抽取 · 原文候选段证据'))[:100],notice=clean(str(detail.get('notice') or '原文规则抽取，不作独立首创认定。'))[:180])
def fingerprint(detail):
    return (detail.get('status'),detail.get('sections'),detail.get('source_url'),detail.get('scope_note'))
def attempt(row,q,src,feed,old,now,extractor=None,clock=None):
    """Preserve prior evidence payload on read/parse failure or insufficient new content."""
    clock=clock or (lambda:now)
    attempt_at=now.isoformat()
    existing=dict(old or {})
    base=dict(status='insufficient',sections=[],source_url=row[7],source=row[6],title=row[3],method='规则抽取 · 原文候选段证据',
              checked_at=None,last_attempt_at=None,last_success_at=None,first_detail_at=None,
              last_read_at=None,detail_updated_at=None,attempt_status='failed',consecutive_failures=0)
    base.update(existing)
    base['last_attempt_at']=attempt_at
    try:
        doc,final=fetch_article(row,q,src,feed,on_http=lambda:base.update(last_http_success_at=clock().isoformat()))
        base.update(last_read_at=clock().isoformat(),read_verified_final_url=final,body_chars=sum(len(norm(p)) for p in doc.parts),article_type='publisher_article')
        body_identity=content_identity(doc)
        # A verified changed/short read cannot keep asserting old exact-body
        # identity. Existing extracted facts remain under their prior policy.
        if existing.get('content_identity') != body_identity:base.pop('content_identity',None)
        if extractor is None:
            from auto_detail import extract_detail
            extractor=extract_detail
        parts,scope_note=scoped_parts(row,doc.parts)
        extraction_title=doc.verified_title if q.get('content_type')=='policy_document' and hasattr(doc,'verified_title') else row[3]
        raw_detail=extractor(extraction_title,parts,row[7],row[6]);detail=sanitized_detail(raw_detail,row)
        detail['scope_note']=scope_note
        if detail['status']=='insufficient':
            if existing.get('status') not in ('ready','partial'):base.update(detail)
            base.update(attempt_status='insufficient',consecutive_failures=0,last_error_code=None)
            return base
        completed_at=clock().isoformat()
        first=existing.get('first_detail_at') or completed_at
        changed=fingerprint(existing)!=fingerprint(detail)
        # Do not replace a complete previous payload by a poorer partial result.
        if existing.get('status')=='ready' and detail['status']=='partial':
            base.update(attempt_status='insufficient',consecutive_failures=0,last_error_code=None)
            return base
        base.update(detail,link_status='direct_verified',source_category=src['category'],content_type=q.get('content_type','case_report'),checked_at=completed_at,last_success_at=completed_at,first_detail_at=first,
                    detail_updated_at=completed_at if changed else existing.get('detail_updated_at',first),
                    attempt_status='ok',consecutive_failures=0,last_error_code=None,verified_final_url=final)
        # Hash only the verified long body; no source text is added to the archive.
        if body_identity:base['content_identity']=body_identity
        else:base.pop('content_identity',None)
        identity=formal_document_identity(doc,row,q,src)
        # Alternatively accept the pure extractor's explicitly labelled header,
        # only when the known official source matches the stated issuer. No title/body inference.
        proposed=raw_detail.get('document_identity')
        if not identity and isinstance(proposed,dict) and q.get('content_type')=='policy_document' and src['category'] in ('中央机构','地方政府') and not re.search('转载|转引|转述',row[6]+str(q.get('evidence',''))):
            if proposed.get('verified') is True and norm(src['name']) in norm(proposed.get('issuer','')):identity=proposed
        if identity:base['document_identity']=identity
        return base
    except Exception as failure:
        # Source response/exception bodies never copied into public JSON.
        known={'not_html','title_not_matched','access_or_error_page','restricted_page','no_public_body','body_too_short','bad_detail_result'}
        from resolve_sources import failure_reason
        code=str(failure) if type(failure) is ValueError and str(failure) in known else failure_reason(failure)
        if code not in known|{'technical_error','restricted','robots_unavailable','robots_denied'}:code='technical_error'
        base.update(attempt_status='failed',consecutive_failures=int(existing.get('consecutive_failures',0) or 0)+1,last_error_code=code)
        return base

def valid_snapshot(feed):
    return isinstance(feed,dict) and isinstance(feed.get('rows'),list) and isinstance(feed.get('quality'),dict) and bool(feed['rows'])
def run(feed,old,now,limit=DEFAULT_LIMIT,extractor=None,clock=None,coverage=None):
    clock=clock or (lambda:now)
    if not valid_snapshot(feed):raise ValueError('missing valid original feed')
    if not 1<=limit<=MAX_LIMIT:raise ValueError('limit must be 1..10')
    if old and (not isinstance(old,dict) or old.get('schema_version')!=1 or not isinstance(old.get('records'),dict)):raise ValueError('invalid prior detail archive; refusing to overwrite')
    from coverage_bridge import overlay
    feed,origins=overlay(feed,coverage or {})
    records=dict(old.get('records',{}));eligible,unsupported,ineligible=eligible_rows(feed)
    choices,due_count=select(eligible,records,now,limit)
    stats=dict(status='idle',eligible=len(eligible),unsupported=unsupported,ineligible=ineligible,due=due_count,attempted=0,succeeded=0,ready=0,partial=0,failed=0,insufficient=0,new_details=0,changed_details=0,attempted_at=None)
    if not choices:
        # Avoid rewriting the last real attempt if no record was due or none eligible.
        if old:return old
        return dict(schema_version=1,generated_at=now.isoformat(),coverage_started_at=None,records=records,stats=stats,document_groups=[])
    stats['attempted_at']=now.isoformat()
    for row,q,src in choices:
        previous=records.get(row[7],{})
        result=attempt(row,q,src,feed,previous,clock(),extractor,clock)
        if row[7] in origins:result['indexed_url']=origins[row[7]]
        records[row[7]]=result;stats['attempted']+=1
        if result['attempt_status']=='ok':
            stats['succeeded']+=1;stats[result['status']]+=1
            if not previous.get('first_detail_at'):stats['new_details']+=1
            if fingerprint(previous)!=fingerprint(result):stats['changed_details']+=1
        elif result['attempt_status']=='insufficient':stats['insufficient']+=1
        else:stats['failed']+=1
    stats['status']='failed' if stats['failed']==stats['attempted'] else 'partial' if stats['failed'] or stats['insufficient'] else 'ok'
    result=dict(schema_version=1,generated_at=clock().isoformat(),coverage_started_at=old.get('coverage_started_at') or now.isoformat(),records=records,stats=stats)
    from auto_links import document_groups
    result['document_groups']=document_groups(result)
    return result
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--feed',type=Path,default=DEFAULT_FEED);ap.add_argument('--output',type=Path,default=DEFAULT_OUTPUT);ap.add_argument('--limit',type=int,default=DEFAULT_LIMIT)
    ap.add_argument('--coverage',type=Path,default=None)
    args=ap.parse_args()
    feed=json.loads(args.feed.read_text(encoding='utf8'));old=json.loads(args.output.read_text(encoding='utf8')) if args.output.exists() else {}
    cpath=args.coverage or args.feed.with_name('coverage.json')
    coverage=json.loads(cpath.read_text(encoding='utf8')) if cpath.exists() else {}
    result=run(feed,old,datetime.now(TZ),args.limit,clock=lambda:datetime.now(TZ),coverage=coverage)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    if result!=old or not args.output.exists():
        temporary=args.output.with_suffix(args.output.suffix+'.tmp')
        temporary.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf8')
        os.replace(temporary,args.output)
    print(json.dumps(result.get('stats',{}),ensure_ascii=False))
if __name__=='__main__':main()
