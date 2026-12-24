"""Conservative source-bound detail extraction (no model, request, or inference).

Caller must verify publisher allowlist, body and title. All locators are indices of
the supplied candidate paragraphs, not the source’s DOM or page numbering.
No full sentences copied; only short bounded excerpts/structured tokens.
"""
from __future__ import annotations

import html
import re
from urllib.parse import urlsplit

MAX_PARAGRAPHS = 64
MAX_PARAGRAPH = 2400
MAX_EXCERPT = 32
MAX_TOTAL_EXCERPT = 72

_BLOCKED_HOSTS = {"news.google.com", "bing.com", "www.bing.com", "cn.bing.com", "google.com", "www.google.com"}
_BOILER = re.compile(r"版权所有|免责声明|免责条款|网站地图|网页纠错|打印本页|点击查看|相关阅读|热门推荐|扫码|下载.{0,8}(?:APP|客户端)|登录|验证码|访问受限|请开启JavaScript|文章来源[:：]|记者联系|联系我们|联系电话|投诉电话|邮政编码|身份证(?:号|号码)|银行卡号|手机号码|个人住址|附件下载|暂无.+摘要|标题导读|自动收录|风险自担|不构成投资建议",re.I)
_DOMAIN_SIGNAL = re.compile(r"财政|金融|经济|外汇|融资|信贷|证券|信托|银行|保险|债券|科创债|贷款|预算|税收|税务|产业|企业|政策|试点|消费|投资|支付|人民币")
_MECHANISM = re.compile(r"实行|采取|探索|建立|构建|支持|推出|开展|扩大|实施|组织|推进|鼓励|安排|优化|纳入|通过|引导|提供|落地|试行|推行|联合|办理|发行|统筹|试点|设立|担保|增信")
_CONDITIONS = re.compile(r"适用范围|符合(?:下列|以下|条件|要求)|满足条件|适用于|符合条件|有条件|经.{2,12}(?:批准|审核|核准)|不得|禁止|限制|限于|不超过|不少于|应当|须经|需经|申报条件")
_BOUNDARY = re.compile(r"尚未|仍待|待批|有待|拟于|拟向|拟申请|计划(?:于|向|申请|开展)|预计|不代表|不等于|尚需|以.{1,10}(?:批复|批准|核准|公告|通知|为准)|未获(?:批|批准)|待.{1,8}(?:批准|批复|审核)|试行(?:期|一年|两年|三年|[0-9一二三四五六七八九十]+年)|试点初期")
_DOC = re.compile(r"[\u4e00-\u9fff]{1,14}[〔\[（(]20[0-9]{2}[〕\]）)]\s*\d{1,6}\s*号")
_DATE = re.compile(r"(?<!\d)20\d{2}\s*(?:年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?|[-/]\d{1,2}[-/]\d{1,2})(?!\d)")
_NUM = re.compile(r"(?<![\d.\-])(?:[0-9]+(?:\.[0-9]+)?|[一二三四五六七八九十百千万两]+)\s*(?:万亿元|亿元|万元|千元|万美元|亿美元|美元|人民币元|元(?:人民币)?|个百分点|％|%|个基点|基点|户|家|笔|单|只|万户|万人|人次|年期|个月|年|天|日(?:内)?)(?![\d年月日])")
_ORG = re.compile(r"([一-龥A-Za-z0-9]{2,26}(?:发展改革委|金融监督管理总局|人民银行(?:[一-龥]{1,6}分行)?|外汇管理局|财政[厅部局]|商务[厅部局]|税务[局总]|委员会办公室|地方金融管理局|保险公司|证券公司|银行|集团|股份有限公司))")
def _normal(value):
    # HTMLParser already decodes text, but remove accidental markup and controls.
    t=html.unescape(value or "")
    t=re.sub(r"<[^>]*>", " ", t)
    t=re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\ufeff]", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def _valid_url(url):
    try:
        parsed=urlsplit(url)
        host=(parsed.hostname or "").lower().rstrip(".")
        return (parsed.scheme=="https" and bool(host) and "." in host
                and not any(host==d or host.endswith("."+d) for d in _BLOCKED_HOSTS)
                and not parsed.username and not parsed.password
                and parsed.port in (None,443))
    except (ValueError, TypeError, AttributeError):
        return False

def _locator(i):
    return f"抽取正文第{i}段"

def _excerpt(clause, match, limit=MAX_EXCERPT):
    """Return complete punctuation-bounded clauses only; never truncate."""
    if not 8<=len(clause)<=limit or not match:
        return None
    if re.match(r"^(?:其|该|这|上述|这些|他们|它|后者|前者|并|以及|此外)",clause) or re.search(r"工作开展情况|有关情况|有关事项|介绍情况|出席今天|请问|答记者问|欢迎|感谢|主持人",clause):
        return None
    # A comma before the operative verb can produce a merely preparatory
    # phrase ("鼓励企业面向……场景，开发……"). Do not display such a
    # dangling scope phrase as a complete condition or mechanism.
    scope_intro=re.match(r"^(?:鼓励|支持|引导|推动|指导|组织|要求)?[^，。；]{0,12}?(?:面向|针对|围绕|聚焦)",clause)
    if scope_intro and re.search(r"场景$|领域$|问题$|需求$|方向$|环节$|对象$",clause):
        tail=clause[scope_intro.end():]
        if not re.search(r"开展|实施|建立|构建|开发|提供|办理|完善|制定|组织|推行|探索|实行|加强|落实|推广",tail):
            return None
    return clause

def _clauses(p):
    # Semicolons, full stops and commas create conservative clause-local boundaries.
    # Do not split a number at decimal points (ASCII periods are preserved).
    return [x.strip(" :：、，。；！？!?") for x in re.split(r"[；。！？!?，,]+",p) if len(x.strip())>=6]

def _identify_header(title, paragraphs):
    """Only explicit, standalone formal publication headers. Never from body cites."""
    if not re.search(r"通知|公告|批复|决定|办法|规定|实施方案|意见", title):
        return None
    normal=[_normal(p) for p in paragraphs[:8] if isinstance(p,str)]
    # A DOI-like number mentioned in prose is not an identity. Require an exact
    # matching title in the header before the isolated document number, plus a
    # separate unambiguous issuer line. Paragraphs lacking headers cannot group.
    try:
        head=normal.index(title)
    except ValueError:
        return None
    government_name=(r"(?:中华人民共和国)?(?:国家发展改革委|国家发展和改革委员会|国家数据局|"
                     r"中国人民银行|财政部|商务部|国家金融监督管理总局|国家外汇管理局|"
                     r"[一-龥]{2,12}(?:人民政府|财政厅|财政局|地方金融管理局|金融监督管理局|"
                     r"发展和改革委员会|发展改革委|商务厅|商务局))")
    issuer_full=re.compile(rf"{government_name}(?:[、 ]+{government_name})*")
    candidates=[]
    issuers=[]
    for j,p in enumerate(normal):
        if abs(j-head)>2:continue
        m=re.fullmatch(r"(?:发文字号|文号)\s*[:：]\s*(.+)",p)
        if m and _DOC.fullmatch(m.group(1)):candidates.append((m.group(1),p))
        m=re.fullmatch(r"发文机关\s*[:：]\s*(.+)",p)
        if m and issuer_full.fullmatch(m.group(1)):issuers.append((m.group(1),p))
    if len(candidates)!=1 or len(issuers)!=1:return None
    docket, docket_evidence=candidates[0]
    issuer, issuer_evidence=issuers[0]
    return {"issuer":issuer,"docket":re.sub(r"\s+","",docket),
            "evidence":[title,issuer_evidence,docket_evidence],"verified":True,
            "issuer_evidence":issuer_evidence,"docket_evidence":docket_evidence,
            "origin":"publication_header","role":"formal_publication"}


def extract_detail(title, paragraphs, url, source=""):
    result={"status":"insufficient","sections":[],"source_url":url if _valid_url(url) else "",
            "source":_normal(source)[:100],"method":"extractive_structured",
            "notice":"从可访问原文抽取短分句和结构化事实，不作首创认定或效果预测。原文段落保留相关业务、时间和适用范围，不能将拟实施措施视为已落地。"}
    if not result["source_url"] or not isinstance(title,str) or not title.strip():
        return result
    if isinstance(paragraphs,str):
        paragraphs=paragraphs.splitlines()
    if not isinstance(paragraphs,(list,tuple)):
        return result
    title=_normal(title)
    material=[]
    seen=set()
    for i,raw in enumerate(paragraphs[:MAX_PARAGRAPHS],1):
        if not isinstance(raw,str):continue
        p=_normal(raw)
        if not p or p==title or p in seen or len(p)>MAX_PARAGRAPH:
            continue
        # Reject boilerplate as a whole to err toward omitting. Do not return links,
        # contact numbers or disclosure footer scraped from navigation.
        if _BOILER.search(p) or re.search(r"https?://|[\w.+-]+@[\w.-]+\.[a-z]{2,}",p,re.I):
            continue
        if len(p)<22 and not _DOC.search(p) and not _DATE.search(p):
            continue
        seen.add(p);material.append((i,p))
    # Never turn a title, snippet, publication timestamp, or isolated identifier into
    # a ready detail. Require sufficiently long topical prose in source paragraphs.
    prose=[(i,p) for i,p in material if len(p)>=32 and _DOMAIN_SIGNAL.search(p)
           and re.search(r"[，。；,.]",p)]
    if sum(len(p) for _,p in prose)<85:
        return result
    # Scope-specific curated headlines can name just one participant in a broader
    # publication. Identify an explicit institutional/enterprise-name substring
    # present in the actual prose. Do not attribute aggregate figures or another
    # actor's actions to that named event when the source paragraph omits it.
    # No per-article exception and no claim of comprehensive Chinese NER.
    anchors=set()
    for m in re.finditer(r"(?:制药|证券|银行|集团|科技公司|股份有限公司|保险公司)",title):
        for n in range(6,1,-1):
            start=m.start()-n
            if start<0:continue
            name=title[start:m.end()]
            if not re.fullmatch(r"[一-龥A-Za-z0-9]{4,16}",name):continue
            if re.search(r"发布|关于|推进|支持|发行|机构|多家|首批|试点|拟|申请|成为|开展",name):continue
            if any(name in p for _,p in prose):
                anchors.add(name);break
    if anchors:
        result["scope_note"]="标题明确涉及特定主体，仅保留正文中提及相关主体的段落，省略其他主体或全域合计数据。"
    candidates={}
    def propose(kind,label,text,i,score,quote=False):
        if not text or len(text)>60 or text.strip("… ")=="":
            return
        sec={"kind":kind,"label":label,"text":text,"locator":_locator(i),
             "source_url":url,"excerpt":quote}
        bucket=candidates.setdefault(kind,[])
        if any(v[1]["text"]==text and v[1]["locator"]==sec["locator"] for v in bucket):
            return
        bucket.append((score,sec))

    for i,p in material:
        scoped=(not anchors or any(a in p for a in anchors))
        if not scoped:
            continue
        for m in _DOC.finditer(p):
            if _DOC.fullmatch(p):
                propose("document_id","正文独立文号（非自动文件认定）",re.sub(" ","",m.group()),i,10)
            elif m.group() in title:
                propose("document_id","标题与正文一致文号",re.sub(" ","",m.group()),i,11)
            else:
                propose("document_id","正文引用文号（非本案文号确认）",re.sub(" ","",m.group()),i,2)
        for clause in _clauses(p):
            m=_DATE.search(clause)
            if m and re.search(r"发布|印发|施行|实施|召开|公布|启动|截至|落款|起始|开始|期满|结束|生效|颁布|有效期",clause):
                phrase=_excerpt(clause,m)
                if phrase:propose("date","原文明确时间及事项",phrase,i,8,True)
        if _DATE.fullmatch(p):
            # A standalone date could be signature or heading; label uncertainty.
            propose("date","正文独立日期（用途未注明）",p,i,2)
        if not _DOMAIN_SIGNAL.search(p):
            continue
        for clause in _clauses(p):
            if len(clause)<7:continue
            if anchors and not any(a in clause for a in anchors):
                continue
            if anchors and any(re.search(re.escape(a)+r"等(?:企业|机构|主体|公司)",clause) for a in anchors):
                # Lists do not make the following aggregate metric a single-actor
                # metric. Keep only directly attributed clauses for narrow headlines.
                continue
            # Never convert a number found next to a policy title to a performance
            # metric; explicitly attach an immediate qualitative/temporal context.
            # Require an explicit named metric and adjacent unit, not an isolated
            # digit, "首单", a calendar date, or incidental numeral in institution names.
            metric_pattern=re.compile(r"(?:发行规模|募集(?:资金|金额)|贷款(?:金额|余额|额度)|授信额度|融资(?:规模|金额)|"
                                      r"拟发行规模|拟募集资金|预计首期(?:规模|金额)|首期(?:规模|金额)|"
                                      r"累计(?:发放|偿还)贷款|累计提前偿还(?:专项债|地方债|金额)|"
                                      r"建设周期|试点期限|建设期|试行期限|贷款期限|债券期限|票面利率|"
                                      r"认购倍数|资金总额|注册资本|成交金额|单户额度|项目数量|涉及企业|"
                                      r"入选单位|试点单位|覆盖企业|授信金额|额度|贷款额度|政策实施期)\\s*(?:为|达到|达|约|超过|超|不超过|不少于|预计|拟|共计|共)?\\s*$".replace("\\\\s","\\s"))
            for m in _NUM.finditer(clause):
                if anchors and re.search(r"全市|全省|全国累计|全部企业|全行业|全辖|累计共|各地",clause):
                    continue
                token=m.group()
                if re.fullmatch(r"20\d{2}\s*年",token) or re.search(r"20\d{2}年\d{1,2}月",clause):
                    continue
                before=clause[:m.start()]
                metric=metric_pattern.search(before)
                if not metric or not re.search(r"\d|[二三四五六七八九十百千万两]",token):
                    continue
                contextual=_excerpt(clause,m)
                if contextual is None:
                    # Metric token is a source phrase, not a whole clause. Retain
                    # modal words verbatim only when no intervening context matters;
                    # otherwise omit rather than imply a plan was already realized.
                    if re.search(r"拟|预计|计划|尚未|力争|目标|不超过|不少于",before[:metric.start()]) or re.match(r"^(?:其|该|这|上述|这些|他们|它|后者|前者)",clause):
                        continue
                    contextual=clause[metric.start():m.end()]
                if len(contextual)<=MAX_EXCERPT:
                    propose("number","原文明确指标与数值",contextual,i,9,True)
            # Object only from an explicit short role-labelled name, not a greedy
            # substring that might include narrative verbs or a previous clause.
            labelled=re.fullmatch(r"(?:发行人|试点主体|涉及机构|适用对象|牵头单位|发文机关)\s*[:：]\s*([一-龥A-Za-z0-9、]{2,26})",clause)
            if labelled:
                propose("entity","原文明确对象",labelled.group(0),i,9,True)
            for kind,label,pattern,score in (
                ("boundary","状态与披露边界（原文短分句）",_BOUNDARY,12),
                ("condition","条件或行为要求（原文分句，非资格认定）",_CONDITIONS,11),
                ("mechanism","实施机制（原文短分句）",_MECHANISM,8),
            ):
                m=pattern.search(clause)
                if m and len(clause)>=10:
                    fragment=_excerpt(clause,m)
                    propose(kind,label,fragment,i,score+2*bool(_DOMAIN_SIGNAL.search(clause))+bool(len(clause)>=16)+2*bool(re.search(r"金融机构|企业|发行|试点|贷款|融资|担保|风险|监管|投资|证券",clause)),True)
    sections=[]
    quoted=0
    quote_fragments=[]
    used_paragraphs=set()
    kind_count={}
    # Stable deterministic ranked evidence. First preserve key caveats, action
    # and explicit numbers, then use any remaining budget for distinct clauses
    # from different paragraphs of multi-item policy documents.
    for bucket in candidates.values():
        bucket.sort(key=lambda v:-v[0])
    def take(kind,sec,extra=False):
        nonlocal quoted
        fragment=sec["text"].strip("…")
        if any(fragment in x or x in fragment for x in quote_fragments):
            return False
        if extra and sec["locator"] in used_paragraphs:
            return False
        size=len(fragment)
        if sec["excerpt"] and quoted+size>MAX_TOTAL_EXCERPT:
            return False
        if len(sections)>=6:return False
        if sec["excerpt"]:
            quote_fragments.append(fragment);quoted+=size
            used_paragraphs.add(sec["locator"])
        n=kind_count.get(kind,0)+1
        kind_count[kind]=n
        entry=dict(sec)
        if n>1:
            entry["kind"]=kind+"_"+str(n)
            entry["label"] += f" {n}"
        sections.append(entry)
        return True
    # Primary sections with explicit high-value qualifiers before optional
    # metadata. A missing qualifier never becomes a fabricated one.
    for kind in ("document_id","boundary","condition","mechanism","number","entity"):
        for _,sec in candidates.get(kind,[]):
            if take(kind,sec):break
    for kind in ("mechanism","condition"):
        for _,sec in candidates.get(kind,[]):
            if kind_count.get(kind,0)>=2:break
            if take(kind,sec,extra=True):break
    for _,sec in candidates.get("date",[]):
        if take("date",sec):break
    result["sections"]=sections
    identity=_identify_header(title,paragraphs)
    if identity is not None:result["document_identity"]=identity
    kinds={s["kind"].split("_")[0] for s in sections}
    substantive=[s for s in sections if s["kind"].split("_")[0] in {"mechanism","condition","boundary","number","entity"}]
    result["status"]=("ready" if len(substantive)>=3 and len({s["locator"] for s in substantive})>=2
                      and kinds&{"mechanism","condition","boundary"}
                      else "partial" if sections else "insufficient")
    return result
