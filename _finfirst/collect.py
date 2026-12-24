"""FinFirst transparent, limited public-source intake. No inference from title alone."""
import json, re, html, urllib.request as net, urllib.parse as url, xml.etree.ElementTree as ET
from pathlib import Path
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import argparse, os, hashlib
from events import build_event_index
TZ = timezone(timedelta(hours=8))
BASE = Path(__file__).resolve().parent
FILE = BASE.parent / 'finfirst/feed.json'
SOURCE_REGISTRY = json.loads((BASE / 'sources.json').read_text(encoding='utf8'))
# Explicit regional publisher routes, with the same strict access/channel policy.
REGIONAL_REGISTRY = json.loads((BASE/'regional_sources.json').read_text(encoding='utf8'))
SOURCE_REGISTRY.extend(dict(src,catalogue_note=src.get('evidence','公开发布者栏目')) for src in REGIONAL_REGISTRY)
CLAIMS = r'全国首创|全国首单|全国首笔|全国首例|全国首个|全国首批|全国率先|国内首个|国内首单|国内首例|国内首笔|全球首单|全球首个|全球首笔|创新试点|先行先试|填补空白|突破性改革|可复制推广经验|试点|首单|首笔|首例'
TOPICS = '金融 财政 经济 银行 保险 债券 消费 融资 外贸 预算 资本市场 跨境支付 数字人民币 绿色金融'.split()
MISSING = '暂无独立摘要 · 请核对原报道'
AGG_DOMAINS={'news.google.com','bing.com','www.bing.com','cn.bing.com'}
SOURCE_STATUS = ('direct_verified','publisher_unverified','aggregator','unknown')
def key(t):
    return re.sub(r'[^一-龥a-z0-9]','',t.lower())
def clean(s):
    return re.sub(r'\s+',' ',re.sub('<[^>]+>',' ',html.unescape(s or ''))).strip()
def host_of(s):
    try:
        p=url.urlsplit(s)
        if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (443,None):return ''
        return p.hostname.lower().rstrip('.')
    except ValueError:return ''
def source_for(link):
    from source_catalog import source_for_url
    return source_for_url(url.urldefrag(link)[0] if isinstance(link,str) else '',SOURCE_REGISTRY)
def link_status(link):
    h=host_of(link)
    return 'aggregator' if h in AGG_DOMAINS else ('publisher_unverified' if source_for(link) else 'unknown')
def classify(t,policy=False):
    m=re.search(CLAIMS,t)
    official_policy=policy and bool(re.search(r'通知|公告|实施方案|指导意见|管理办法|政策',t))
    if not m and not official_policy:return None
    if re.search('财政|税收|税务|预算|政府采购|专项债|补贴|政府会计|消费税',t):cat='财政'
    elif re.search('金融|保险|银行|贷款|信贷|债券|科创债|融资|基金|资本市场|担保|证券|支付|保单|人民币|信托|外汇|理财|资产|期货',t):cat='金融'
    elif re.search('经济|消费|产业|外贸|贸易|跨境|电商|投资|营商环境|物流|流通|出口|进口|商贸|自由贸易|自贸|市场准入|内需|供应链|服务业|民营企业',t):cat='经济'
    else:return None
    return cat,(m.group()+ ('（范围待核）' if m.group() in ('首单','首笔','首例') else '')) if m else '政策（待核）'
def meaningful(text,title):
    text=clean(text)
    if len(text)<30 or key(text).startswith(key(title)) or key(text)==key(title):return False
    if re.search(r'点击|登录|订阅|记者联系|版权所有|网站地图|首创的业务范围|实施机构和落地条件|关注试点地区|暂无|标题导读|自动收录|来源：.{0,10}网$|\.(?:pdf|ofd|docx?|xlsx?|zip)(?![a-zA-Z0-9])',text,re.I):return False
    return bool(re.search('[。；，,.!?：]',text))
def source_excerpt(text,title):
    text=clean(text)
    if not meaningful(text,title) or not re.search('金融|财政|经济|银行|债券|贷款|融资|试点|首单|首笔|首个|首创|保险|投资|税|企业|政策',text):
        return None
    for sentence in re.split(r'(?<=[。！？!?；])',text):
        sentence=sentence.strip()
        if 20<=len(sentence)<=120:
            return sentence
    return None
def legacy_quality(r):
    s=source_for(r[7]);q=link_status(r[7])
    return dict(link_status=q,summary_status='missing' if not meaningful(r[4],r[3]) else 'legacy',
                checked_at=None,source_category=s['category'] if s else None,evidence='历史记录，未在此次运行重新核验')
def exact_day(value):
    if not isinstance(value,str) or not re.fullmatch(r'20\d{2}-\d{2}-\d{2}',value):return None
    try:return datetime.fromisoformat(value).date().isoformat()
    except ValueError:return None

def date_metadata(r,q):
    q=dict(q);day=exact_day(r[2])
    if q.get('date_status') is None:
        if day:
            # Historical row dates are not evidence of publication. A reviewed source can establish one.
            reviewed=q.get('provenance')=='public_article_web_review'
            sh_verified=(r[7]=='https://jrj.sh.gov.cn/ZXYW178/20261218/668535a6ec10446f911fdad13864fa41.html'
                         and day=='2026-12-18' and q.get('link_status')=='direct_verified')
            q.update(date_status='confirmed' if reviewed or sh_verified else 'unconfirmed',
                     date_kind='publication' if reviewed or sh_verified else 'unknown',
                     publication_date=day if reviewed or sh_verified else None,
                     date_evidence=('公开报道人工核对发布日期' if reviewed else '上海金融办公开栏目显示[2026-12-18]，原文直链已核验' if sh_verified else '历史索引日期，未独立确认原文发布日期'))
        elif isinstance(r[2],str) and re.fullmatch(r'20\d{2}',r[2]):
            q.update(date_status='year_only',date_kind='unknown',publication_date=None,date_evidence='历史记录仅有年份')
        else:q.update(date_status='unknown',date_kind='unknown',publication_date=None,date_evidence='没有可核验的发布日期')
    # Enforce the metadata contract: confirmed has a valid exact publication date.
    if q['date_status']=='confirmed' and not exact_day(q.get('publication_date')):
        q.update(date_status='unconfirmed',publication_date=None,date_kind='unknown',date_evidence='缺少有效发布日期')
    q.setdefault('reported_date',r[2])
    q.setdefault('updated_date',None)
    q.setdefault('document_date',None)
    q.setdefault('content_type','case_report');q.setdefault('policy_evidence',None)
    return q

def preserve_date(prev_r,prev_q,new_r,new_q):
    old=date_metadata(prev_r,prev_q);new=date_metadata(new_r,new_q);r=list(new_r)
    # Same title or same URL represents the same indexed report, not a new event.
    # First trusted publication day survives rescans, redirects, snippets and repost detection.
    if old.get('date_status')=='confirmed':
        for field in ('date_status','date_kind','publication_date','reported_date','date_evidence','updated_date'):
            new[field]=old.get(field)
        if old.get('document_date') and not new.get('document_date'):new['document_date']=old['document_date']
        r[2]=old['publication_date']
    elif new.get('date_status')!='confirmed':
        for field in ('date_status','date_kind','publication_date','reported_date','date_evidence','updated_date'):
            new[field]=old.get(field)
        r[2]=prev_r[2]
    return r,new

# These eight URLs appeared in the public curated seed before first-seen tracking.
# Keep the baseline even if an editor removes an old seed later. Match URL only;
# matching titles at different URLs do not justify suppressing a new report link.
HISTORICAL_SEED_URLS=frozenset((
    'https://tt.jxnews.com.cn/news/2912564',
    'https://finance.sina.com.cn/jjxw/2026-12-22/doc-inkeyxxu2594405.shtml',
    'https://online.foshanplus.com/FS_PLUS/1090052.html?alias=toutiao&cids=20&nav=district-sanshui-toutiao',
    'https://www.mofcom.gov.cn/zwgk/gztz/art/2026/art_266436c73dc441378f6600fcb2c264ee.html',
    'https://finance.eastmoney.com/a/202612183958955496.html',
    'https://www.gzw.sh.gov.cn/shgzw_zxzx_gqdt/20260907/e9e910bc6db7410c97da3eba715878e1.html',
    'https://www.mof.gov.cn/zhengwuxinxi/xinwenlianbo/yunnancaizhengxinxilianbo/202106/t20210603_3714133.htm',
    'https://www.mof.gov.cn/zhuantihuigu/2020bghb_15240/202103/P020210301594481371909.pdf#page=29',
))
def historical_seed_urls(path=BASE.parent/'finfirst'/'seed.js'):
    # Parse only a literal URL in the final array element, never execute JavaScript.
    urls=set(HISTORICAL_SEED_URLS)
    if path.exists():
        text=path.read_text(encoding='utf8')
        for _,link in re.findall(r""",\s*(['\"])(https://[^'\"]+)\1\s*\]""",text):
            if host_of(link):urls.add(link)
    return urls

def jobs():
    signal=' OR '.join(CLAIMS.split('|'))
    # Moderate public discovery; publisher domain scope is an aid, not an attribution.
    for term in TOPICS[:8]:
        for name in ('Google','Bing'):
            yield term+' ('+signal+')', name, None
    for s in SOURCE_REGISTRY:
        if not s.get('catalogue_note'):
            yield '('+signal+') (金融 OR 财政 OR 经济) site:'+s['domains'][0], 'Google', s
        for link in s.get('feeds',[]):
            yield link,'RSS',s
        for link in s.get('indexes',[]):
            yield link,'INDEX',s
class GuardRedirect(net.HTTPRedirectHandler):
    def __init__(self,test):self.test=test
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not self.test(newurl):raise ValueError('redirect outside source allowlist')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def get_public(link,permit,timeout=9):
    if not permit(link):raise ValueError('URL not allowed')
    req=net.Request(link,headers={'User-Agent':'FinFirstIndexer/1.1 (public article index; low-volume)','Accept':'text/html,application/rss+xml,application/xml,text/xml;q=0.8'})
    opener=net.build_opener(GuardRedirect(permit))
    with opener.open(req,timeout=timeout) as r:
        return r.read(1000000),r.geturl(),r.headers
def read(job):
    term,name,s=job
    if name in ('RSS','INDEX'):link=term
    else:
        q=url.quote(term)
        link=('https://news.google.com/rss/search?hl=zh-CN&gl=CN&ceid=CN:zh-Hans&q='+q+'%20when%3A7d' if name=='Google' else 'https://www.bing.com/news/search?format=rss&setlang=zh-cn&mkt=zh-CN&q='+q)
    try:
        permit=(lambda x:source_for(x)==s) if name in ('RSS','INDEX') else (lambda x:host_of(x) in AGG_DOMAINS)
        fetch=get_public
        if name in ('RSS','INDEX') and s.get('catalogue_note'):
            from resolve_sources import check_new_public_access
            fetch=check_new_public_access
        content,final,headers=fetch(link,permit)
        if name=='INDEX':
            index=PublicIndex(final,s);index.feed(content.decode(headers.get_content_charset() or 'utf8',errors='replace'))
            if not index.candidates:raise ValueError('no dated article links parsed')
            items=[(item,name,s) for item in index.items]
            mark_observed(items)
            return job,items,None,index.candidates
        root=ET.fromstring(content)
        if root.find('channel') is None:raise ValueError('not an RSS feed')
        items=root.findall('.//item')
        result=[(item,name,s) for item in items]
        mark_observed(result)
        return job,result,None,len(items)
    except Exception:return job,[],'unavailable_or_unparseable',0
def mark_observed(items):
    stamp=datetime.now(TZ).isoformat()
    for item,_,_ in items:item.set('_finfirstObservedAt',stamp)
class PublicIndex(HTMLParser):
    # Use only a known index and dated article href; no pagination, no crawling links.
    def __init__(self,base,source):
        super().__init__(convert_charrefs=True);self.base=base;self.source=source;self.items=[];self.href=None;self.buf=[];self.seen=set();self.candidates=0
    def handle_starttag(self,tag,attrs):
        if tag=='a':self.href=dict(attrs).get('href');self.buf=[]
    def handle_data(self,data):
        if self.href:self.buf.append(data)
    def handle_endtag(self,tag):
        if tag!='a' or not self.href:return
        link=url.urljoin(self.base,self.href);title=clean(''.join(self.buf));self.href=None
        display_date=re.search(r'\[(20[0-9]{2})-([01][0-9])-([0-3][0-9])\]$',title)
        date=display_date or re.search(r'(20[0-9]{2})[-/]?([01][0-9])[-/]?([0-3][0-9])',url.urlsplit(link).path)
        if not date or source_for(link)!=self.source or link in self.seen or not (12<=len(title)<=180):return
        try:
            dt=datetime(int(date[1]),int(date[2]),int(date[3]),tzinfo=TZ)
        except ValueError:return
        self.seen.add(link);self.candidates+=1
        if not classify(title,policy=self.source['category'] in ('中央机构','地方政府')):return
        item=ET.Element('item')
        for k,v in {'title':title,'link':link,'pubDate':dt.strftime('%a, %d %b %Y %H:%M:%S %z'),'source':self.source['name']}.items():ET.SubElement(item,k).text=v
        ET.SubElement(item,'finfirstDateEvidence').text='index_visible_date' if display_date else 'url_path_date'
        if len(self.items)<30:self.items.append(item)
def parse(item,name,s,now):
    t=re.sub(r'\s*\[20[0-9]{2}-[0-9]{2}-[0-9]{2}\]$','',clean(item.findtext('title'))).split(' - ')[0][:180]
    link=(item.findtext('link') or '').strip()
    if name=='Bing':
        target=url.parse_qs(url.urlsplit(link).query).get('url',[''])[0]
        if host_of(target):link=target
    result=classify(t,policy=name=='INDEX' and s is not None and s['category'] in ('中央机构','地方政府'))
    if not result or not host_of(link):return
    cat,claim=result
    dt=parsedate_to_datetime(item.findtext('pubDate'))
    if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
    dt=dt.astimezone(TZ)
    if not timedelta(0)<=now-dt<=timedelta(days=8):return
    source=clean(item.findtext('source') or item.findtext('{http://www.bing.com/news}Source') or ((s['name']+' RSS') if name=='RSS' and s else name+' 新闻'))[:60]
    publisher=source_for(link)
    # Only an actual publisher-owned RSS description can be treated as a source excerpt.
    desc=clean(item.findtext('description'))
    q=dict(link_status=link_status(link),summary_status='missing',checked_at=now.isoformat(),source_category=publisher['category'] if publisher else None,evidence=('来源公开栏目/未核实正文' if name=='INDEX' else '聚合检索/未核实正文'))
    explicit=(name=='RSS' and publisher==s) or (name=='INDEX' and publisher==s and item.findtext('finfirstDateEvidence')=='index_visible_date')
    q.update(date_status='confirmed' if explicit else 'unconfirmed',date_kind='publication' if explicit else 'unknown',
             publication_date=dt.date().isoformat() if explicit else None,reported_date=dt.date().isoformat(),
             date_evidence='来源自有RSS pubDate' if name=='RSS' and explicit else ('发布者栏目明示日期' if explicit else '聚合检索/URL推断日期，原文日期待核'),
             updated_date=None,content_type='case_report',policy_evidence=None)
    excerpt=source_excerpt(desc,t) if name=='RSS' and publisher==s else None
    if excerpt:
        q.update(summary_status='source_excerpt',evidence='来源自有 RSS 完整短句摘录；正文未核验')
    else:desc=MISSING
    item_observed=item.get('_finfirstObservedAt')
    if item_observed:q['_observed_at']=item_observed
    return [cat,claim,dt.date().isoformat(),t,excerpt or desc,'自动收录，首创范围待核实',source,link],q
class Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.title='';self.description='';self.parts=[];self.active=None;self.buf=[];self.published=[];self.stack=[];self.jsonld=False;self.jsonbuf=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        classes=a.get('class','')+' '+a.get('id','')
        blocked=bool(self.stack and self.stack[-1][1]) or tag in ('nav','header','footer','aside','form','button','iframe','noscript','svg') or bool(re.search(r'(^|[ _-])(nav|navigation|footer|header|sidebar|related|recommend|share|comment|advert|ads|breadcrumb)([ _-]|$)',classes,re.I))
        if tag=='meta' and (a.get('name','').lower()=='description' or a.get('property','').lower()=='og:description'):
            self.description=a.get('content','')
        if tag=='meta' and any(a.get(k,'').lower() in ('article:published_time','og:published_time','datepublished','pubdate','pub_date','publishdate','publish_date','publication_date','published_time','date.published') for k in ('property','name','itemprop')):
            self.published.append(a.get('content',''))
        if tag=='time' and (a.get('itemprop','').lower()=='datepublished' or re.search(r'(^|[ _-])(?:pub(?:lication)?[-_ ]?date|publish[-_ ]?time|published)([ _-]|$)',classes,re.I)):
            self.published.append(a.get('datetime',''))
        if tag=='script' and a.get('type','').lower()=='application/ld+json':
            self.jsonld=True;self.jsonbuf=[]
        if tag not in ('meta','link','br','hr','img','input','source','area','wbr','embed','param'):self.stack.append((tag,blocked))
        if tag in ('title','p') and not blocked:
            self.active=tag;self.buf=[]
    def handle_data(self,data):
        if self.active:self.buf.append(data)
        if self.jsonld:self.jsonbuf.append(data)
    def handle_endtag(self,tag):
        if tag==self.active:
            s=clean(''.join(self.buf))
            if tag=='title':self.title=s
            elif s:self.parts.append(s)
            self.active=None
        if tag=='script' and self.jsonld:
            try:
                def dates(value):
                    if isinstance(value,dict):
                        kind=value.get('@type',[])
                        kinds={kind} if isinstance(kind,str) else set(kind) if isinstance(kind,list) else set()
                        if kinds & {'Article','NewsArticle','Report','BlogPosting'} and isinstance(value.get('datePublished'),str):
                            self.published.append(value['datePublished'])
                        for child in value.values():dates(child)
                    elif isinstance(value,list):
                        for child in value:dates(child)
                dates(json.loads(''.join(self.jsonbuf)))
            except (ValueError,TypeError):
                pass
            self.jsonld=False;self.jsonbuf=[]
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                self.stack=self.stack[:i];break
def enrich(r,q,now):
    src=source_for(r[7])
    if not src:return r,q
    try:
        fetch=get_public
        if src.get('catalogue_note'):
            from resolve_sources import check_new_public_access
            from source_catalog import source_for_url
            if source_for_url(r[7],SOURCE_REGISTRY,article=True)!=src:return r,q
            fetch=check_new_public_access
        content,final,headers=fetch(r[7],lambda u:source_for(u)==src,timeout=14)
        if 'html' not in headers.get('Content-Type','').lower():return r,q
        charset=headers.get_content_charset() or 'utf-8'
        document=Article();document.feed(content.decode(charset,errors='replace'))
        kt=key(r[3]);kt2=key(document.title)
        if not kt or not kt2 or not (kt in kt2 or kt2 in kt or kt[:20] in kt2):return r,q
        # Require actual article-like paragraph and title match; avoid home/login/error/splash.
        paragraphs=[x for x in document.parts if meaningful(x,r[3]) and len(x)>=36]
        notice_line=next((x for x in document.parts[:24] if len(x)>=20 and re.search('现予印发|现印发给你们|请认真贯彻执行',x) and not re.search(r'\.(?:pdf|ofd|docx?)',x,re.I)),None) if src['category'] in ('中央机构','地方政府') else None
        if notice_line and not paragraphs:paragraphs=[notice_line]
        if not paragraphs or re.search('登录|访问受限|错误页面|验证码|请开启JavaScript',document.title):return r,q
        excerpt=next((value for x in paragraphs[:12]+[document.description] if (value:=source_excerpt(x,r[3]))),None)
        q.update(link_status='direct_verified',checked_at=now.isoformat(),source_category=src['category'],evidence='来源网页标题与正文段落核对成功')
        pubdays={exact_day(v[:10]) for v in document.published if exact_day(v[:10])}
        if len(pubdays)==1 and q.get('date_status')!='confirmed':
            published=next(iter(pubdays));r=list(r);r[2]=published
            q.update(date_status='confirmed',date_kind='publication',publication_date=published,date_evidence='来源页明示 publication metadata')
        # Only classify policy documents when official publisher and explicit issuance both exist.
        if src['category'] in ('中央机构','地方政府') and re.search(r'^关于.{3,}的通知(?:[（(].*[）)])?$|^(?:.{2,12})?关于印发.{3,}(?:通知|办法|方案)(?:[（(].*[）)])?$',r[3]) and (notice_line or any(re.search('现印发给你们|请认真贯彻执行|自.{0,20}起施行',p) for p in paragraphs[:12])):
            q.update(content_type='policy_document',policy_evidence='官方发布者，标题及正文明确通知/规范性文件发布；不代表有效性认定')
        elif re.search('政策解读|政策说明|答记者问',r[3]) and src['category'] in ('中央机构','地方政府'):
            q.update(content_type='policy_explainer',policy_evidence='官方页面标题明示政策解读/说明')
        if excerpt and q['summary_status']!='legacy':
            # short attributed excerpt, never pretend to produce a synthesized summary
            r=list(r);r[4]=excerpt
            q.update(summary_status='source_excerpt',evidence='来源网页完整短句摘录；首创口径未独立认定')
        return r,q
    except Exception:return r,q
def merge(old,found,now):
    index={}
    oq=old.get('quality',{})
    for r in old.get('rows',[]):
        if isinstance(r,list) and len(r)==8 and all(isinstance(s,str) for s in r) and host_of(r[7]):
            q=date_metadata(r,oq.get(r[7],legacy_quality(r)))
            r=list(r);r[3]=re.sub(r'\s*\[20[0-9]{2}-[0-9]{2}-[0-9]{2}\]$','',r[3])
            if q.get('summary_status')=='missing':r[4]=MISSING
            index[r[7]]=(r,q)
    byurl={r[7]:k for k,(r,q) in index.items()}
    score=lambda q: (q.get('summary_status') in ('source_excerpt','legacy'),q.get('link_status')=='direct_verified',q.get('summary_origin')=='editorial',q.get('link_status')=='publisher_unverified')
    for r,q in found:
        if r[7] in old.get('aliases',{}) and old['aliases'][r[7]] in byurl:continue
        q=date_metadata(r,q)
        k=r[7];prev=index.get(k)
        if prev:
            if score(prev[1])>score(q):
                # Better old summary/source can still gain trustworthy date only for same URL.
                if prev[0][7]==r[7] and prev[1].get('date_status')!='confirmed' and q.get('date_status')=='confirmed':
                    oldr,oldq=prev;oldr=list(oldr);oldr[2]=q['publication_date'];oldq=dict(oldq)
                    for field in ('date_status','date_kind','publication_date','reported_date','date_evidence','updated_date'):oldq[field]=q.get(field)
                    index[k]=(oldr,oldq)
                continue
            if prev[0][7]==r[7] or prev[1].get('date_status')=='confirmed':
                r,q=preserve_date(*prev,r,q)
            elif prev[1].get('date_status')!='confirmed' and q.get('date_status')!='confirmed':
                r,q=preserve_date(*prev,r,q)
        index[k]=(r,q);byurl[r[7]]=k
    records=sorted(index.values(),key=lambda v:(v[0][2],score(v[1])),reverse=True)
    return [r for r,q in records],{r[7]:q for r,q in records}
def apply_reviewed_aliases(rows,quality,curated,old_aliases=None):
    aliases=dict(old_aliases or {})
    related={}
    byurl={r[7]:r for r in curated.get('rows',[])}
    present={r[7] for r in rows}
    kept=[]
    for r in rows:
        link=r[7]
        target=None
        # Alias only unreviewed aggregator URLs; never merge independent source pages.
        if link_status(link)=='aggregator' and quality.get(link,{}).get('summary_status')!='source_excerpt':
            explicit=aliases.get(link) or curated.get('exact_aliases',{}).get(link)
            # Only existing or review-confirmed exact URL aliases; a title pattern alone
            # never proves a newly discovered report belongs to a previously reviewed event.
            if explicit in present and quality.get(explicit,{}).get('link_status')=='direct_verified':
                target=explicit
        if target:
            aliases[link]=target
            related.setdefault(target,[]).append(r)
        else:kept.append(r)
    return kept,{r[7]:quality[r[7]] for r in kept},aliases,related
METRICS=('attempted','succeeded','failed','candidates','matched','verified')
def channel_for(job):
    term,transport,src=job;source_name=src['name'] if src else None
    kind='direct' if transport in ('INDEX','RSS','DETAIL') else 'discovery'
    # Stable strategy identifiers; never publish raw query values or error bodies.
    label=(term if transport in ('INDEX','RSS') else (source_name+' 范围检索' if source_name and transport!='DETAIL' else term.split(' (')[0] if not source_name else '公开文章正文核验'))
    ident=hashlib.sha256((transport+'|'+(source_name or '')+'|'+str(label)).encode('utf8')).hexdigest()[:20]
    return dict(id=ident,source_name=source_name,kind=kind,transport=transport,label=label)
def initialize_health(schedule, previous, active):
    prior={x['id']:x for x in previous.get('channels',[]) if isinstance(x,dict) and 'id' in x}
    out={}
    for job in schedule:
        ch=channel_for(job);old=prior.get(ch['id'],{})
        ch.update({k:0 for k in METRICS},status='not_checked',last_attempt_at=old.get('last_attempt_at'),last_success_at=old.get('last_success_at'),consecutive_failures=int(old.get('consecutive_failures',0)))
        if not active and old:ch.update(old)
        out[ch['id']]=ch
    return out
def record_channel(ch,now,success,candidates=0,matched=0,verified=0):
    ch['attempted']+=1;ch['succeeded']+=int(success);ch['failed']+=int(not success);ch['candidates']+=candidates
    ch['matched']+=matched;ch['verified']+=verified;ch['last_attempt_at']=now.isoformat()
    if success:ch.update(last_success_at=now.isoformat(),consecutive_failures=0)
    else:ch['consecutive_failures']+=1
    ch['status']=('partial' if ch['succeeded'] and ch['failed'] else 'ok' if ch['succeeded'] else 'error')
def group_channels(channels):
    g={metric:sum(c.get(metric,0) for c in channels) for metric in METRICS}
    g['status']='partial' if g['succeeded'] and g['failed'] else 'ok' if g['succeeded'] else 'error' if g['failed'] else 'not_checked'
    g['last_success_at']=max((c['last_success_at'] for c in channels if c.get('last_success_at')),default=None)
    g['last_attempt_at']=max((c['last_attempt_at'] for c in channels if c.get('last_attempt_at')),default=None)
    g['consecutive_failures']=max((c['consecutive_failures'] for c in channels),default=0)
    return g
def sources_from_health(health):
    result=[]
    for s in SOURCE_REGISTRY:
        own=[x for x in health.values() if x.get('source_name')==s['name']]
        direct=group_channels([x for x in own if x['kind']=='direct'])
        discovery=group_channels([x for x in own if x['kind']=='discovery'])
        total=group_channels(own)
        st=dict(name=s['name'],category=s['category'],enabled=True,direct=direct,discovery=discovery,checked_at=total['last_attempt_at'],status=total['status'])
        for transport in ('Google','Bing','RSS','INDEX','DETAIL'):
            chosen=[x for x in own if x['transport']==transport]
            if chosen:st[transport.lower()+'_status']=group_channels(chosen)['status']
        result.append(st)
    return result
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--file',type=Path,default=FILE);ap.add_argument('--migrate-only',action='store_true');ap.add_argument('--quick',action='store_true');args=ap.parse_args()
    now=datetime.now(TZ);file=args.file
    old=json.loads(file.read_text(encoding='utf8')) if file.exists() else {}
    found=[];ok=0;scanned=0;failures=0;observed_urls=set();observed_at={};seed_history=historical_seed_urls()
    schedule=list(jobs())
    detail_jobs=[('detail','DETAIL',src) for src in SOURCE_REGISTRY]
    health=initialize_health(schedule+detail_jobs,old.get('health',{}),active=not args.migrate_only)
    if not args.migrate_only:
        if args.quick:schedule=[x for x in schedule if x[1] in ('RSS','INDEX')]+[x for x in schedule if x[1]=='Bing'][:3]
        with ThreadPoolExecutor(4) as pool:
            results=list(pool.map(read,schedule))
        old_quality=old.get('quality',{});old_aliases=old.get('aliases',{})
        source_job=[]
        known_urls={r[7] for r in old.get('rows',[])}|set(old_aliases)|seed_history
        new_seen=set()
        for job,items,error,candidate_count in results:
            if error:failures+=1
            else:ok+=1;scanned+=candidate_count
            matches=0;new_matches=0
            for item,n,ss in items:
                try:record=parse(item,n,ss,now)
                except (TypeError,ValueError,OverflowError,AttributeError):continue
                if record:
                    found.append(record);observed_urls.add(record[0][7]);source_job.append(channel_for(job)['id']);matches+=1
                    row,quality=record
                    stamp=quality.pop('_observed_at',None)
                    if stamp and (row[7] not in observed_at or stamp<observed_at[row[7]]):observed_at[row[7]]=stamp
                    if row[7] not in known_urls and row[7] not in new_seen:
                        new_seen.add(row[7]);new_matches+=1
            record_channel(health[channel_for(job)['id']],now,not error,candidate_count,matches)
            health[channel_for(job)['id']]['new_matches']=new_matches
        # Retry a small number of old pending direct publisher candidates in addition to today's matching results.
        # At most eight direct article attempts, one per publisher. Never re-check already verified URLs.
        eligible=[];seen=set();known=set()
        for i,(r,q) in enumerate(found):
            src=source_for(r[7])
            if src and src['name'] not in seen and r[7] not in old_aliases and old_quality.get(r[7],{}).get('link_status')!='direct_verified' and len(eligible)<8:
                seen.add(src['name']);known.add(r[7]);eligible.append((i,r,q,src))
        if ok:
            for r in old.get('rows',[]):
                src=source_for(r[7]);q=old_quality.get(r[7],legacy_quality(r))
                if not src or src['name'] in seen or r[7] in known or r[7] in old_aliases or q.get('link_status')=='direct_verified' or len(eligible)>=8:continue
                seen.add(src['name']);eligible.append((None,r,q,src))
        for i,r,q,src in eligible:
            r2,q2=enrich(r,dict(q),now)
            verified=q2['link_status']=='direct_verified'
            ch=health[channel_for(('detail','DETAIL',src))['id']]
            record_channel(ch,now,verified,1,1, int(verified))
            if i is not None:
                found[i]=(r2,q2)
                # Originating discovery/list channel may gain evidence, but only DETAIL is direct publisher access.
                health[source_job[i]]['verified']+=int(verified)
            elif verified:found.append((r2,q2))
    matched_auto=len(found)
    # All discovery/list jobs failed. Retain previous rows, quality, aliases and checked
    # without remerging or mutating the article set. No usable prior snapshot => fail closed.
    if not args.migrate_only and not ok:
        valid=old.get('rows')
        if not isinstance(valid,list) or not valid or any(not isinstance(r,list) or len(r)!=8 or not host_of(r[7]) for r in valid):
            raise RuntimeError('No usable prior index; all collection channels failed')
        total=group_channels(list(health.values()))
        result=dict(old,sources=sources_from_health(health),health=dict(as_of=now.isoformat(),channels=list(health.values())),
                    scan=dict(status='failed',attempted_at=now.isoformat(),attempted=total['attempted'],succeeded=0,failed=total['failed'],items=0,matched=0,reviewed_seeded=0,verified=0))
        temp=file.with_suffix(file.suffix+'.tmp');temp.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':')),encoding='utf8');os.replace(temp,file)
        print('all collection channels failed; preserved article snapshot and recorded failure')
        return
    # Independently reviewed cases are retained on every run.
    curated=BASE/'verified_cases.json';c={}
    if curated.exists():
        c=json.loads(curated.read_text(encoding='utf8'))
        found+=list((r,c['quality'][r[7]]) for r in c.get('rows',[]) if r[7] in c.get('quality',{}))
    rows,quality=merge(old,found,now)
    rows,quality,aliases,related=apply_reviewed_aliases(rows,quality,c,old.get('aliases',{}))
    # A same-title merge can replace an aggregator before aliasing. Preserve that old
    # exact URL as a favourite migration and original report-date record anyway.
    current={r[7] for r in rows}
    old_byurl={r[7]:r for r in old.get('rows',[])}
    for src,dest in c.get('exact_aliases',{}).items():
        if link_status(src)=='aggregator' and dest in current and quality[dest]['link_status']=='direct_verified':
            aliases[src]=dest
            if src in old_byurl:related.setdefault(dest,[]).append(old_byurl[src])
    alias_provenance=dict(old.get('alias_provenance',{}))
    alias_provenance.update({src:meta for src,meta in c.get('alias_provenance',{}).items() if src in aliases})
    for dest,old_related in old.get('related',{}).items():
        merged={r[7]:r for r in old_related+related.get(dest,[])}
        related[dest]=list(merged.values())
    related={dest:list({r[7]:r for r in rs}.values()) for dest,rs in related.items()}
    result=dict(old,schema_version=5,rows=rows,quality=quality,aliases=aliases,alias_provenance=alias_provenance,related=related,sources=sources_from_health(health),health=dict(as_of=now.isoformat() if not args.migrate_only else old.get('health',{}).get('as_of'),channels=list(health.values())))
    review_file=BASE/'event_review.json'
    review=json.loads(review_file.read_text(encoding='utf8')) if review_file.exists() else {}
    result.update(build_event_index(old,rows,quality,aliases,related,review,observed_urls-seed_history if not args.migrate_only else set(),now,record_memberships=bool(not args.migrate_only and ok and scanned),observed_at=observed_at))
    if not args.migrate_only:
        total=group_channels(list(health.values()))
        result['scan']=dict(status='failed' if not ok else 'partial' if total['failed'] else 'ok',attempted_at=now.isoformat(),attempted=total['attempted'],succeeded=total['succeeded'],failed=total['failed'],items=scanned,matched=matched_auto,new_matches=len(new_seen),reviewed_seeded=len(found)-matched_auto,verified=sum(c['verified'] for c in health.values() if c['transport']=='DETAIL'))
        if ok:result.update(checked=now.strftime('%Y-%m-%d %H:%M'),feeds=ok,scanned=scanned)
    else:result.setdefault('scan',{'status':'legacy_snapshot','failed':None})
    temp=file.with_suffix(file.suffix+'.tmp')
    temp.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    os.replace(temp,file)
    print(json.dumps(dict(feeds=ok,scanned=scanned,matched=len(found),rows=len(rows),direct_verified=sum(q['link_status']=='direct_verified' for q in quality.values())),ensure_ascii=False))
if __name__=='__main__':main()
