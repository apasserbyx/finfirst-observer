"""Bounded news-sitemap discovery, not generic crawling.

Only Sitemap: declarations from real robots.txt and explicit sitemap news
namespace title/publication date qualify. Fetch is supplied by resolver's shared
cache, and MUST enforce source allowlist and robots on every URL/redirect.
No retries, gzip, recursive traversal, or article URL lookups.
"""
from datetime import date, datetime, timedelta, timezone
import re
import xml.etree.ElementTree as ET
from source_catalog import split_url, source_for_url

SM = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
NEWS = '{http://www.google.com/schemas/sitemap-news/0.9}'
MAX_BYTES = 1_000_000
TZ = timezone(timedelta(hours=8))
NEWS_PATH = re.compile(r'(?:^|[/_.-])(?:news|newsmap|newssitemap|sitemapnews|news-sitemap)(?:[/_.-]|$)',re.I)


def _date(value):
    if isinstance(value, datetime):
        return value.astimezone(TZ).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r'20\d{2}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))?', value.strip()):
        return None
    try:
        value=value.strip()
        if 'T' in value:
            return datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(TZ).date()
        return date.fromisoformat(value)
    except ValueError:
        return None


def _xml_link(link, src):
    p = split_url(link)
    return bool(p and not p.query and p.path.lower().endswith('.xml')
                and p.hostname in src.get('exact_hosts', [])
                and source_for_url(link,[src]) == src)


def declarations(src, robots_text, robots_host=None):
    if isinstance(robots_text,str):
        robots_text={robots_host:robots_text}
    if not isinstance(robots_text,dict):
        return []
    found=set()
    for host, raw in robots_text.items():
        if host not in src.get('exact_hosts',[]) or not isinstance(raw,str) or len(raw)>MAX_BYTES:
            continue
        for line in raw.splitlines():
            m=re.fullmatch(r'\s*sitemap\s*:\s*(https://\S+)\s*',line,re.I)
            if m and _xml_link(m[1],src) and split_url(m[1]).hostname == host:
                found.add(m[1])
    return sorted(found,key=lambda u:(not bool(NEWS_PATH.search(split_url(u).path)),u))


def _parse(raw):
    # No external/substituted entities, oversized compressed input, or malformed XML.
    if not isinstance(raw, bytes) or len(raw)>MAX_BYTES or b'\0' in raw:
        return None
    if re.search(rb'<!\s*(?:DOCTYPE|ENTITY)\b',raw,re.I):
        return None
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        return None


def _children(root,top,src,expected,today):
    ranked=[]
    for node in root.findall(SM+'sitemap'):
        loc=node.findtext(SM+'loc','').strip()
        if not _xml_link(loc,src) or loc==top:
            continue
        p=split_url(loc)
        if not NEWS_PATH.search(p.path):
            continue
        # Only news-specific child, never pick a full historical archive. A
        # matching date token or its explicit recent lastmod is required;
        # lastmod is used ONLY to choose a child, not as article publication.
        explicit=any(x in p.path for x in (expected.isoformat(),expected.strftime('%Y%m%d'),expected.strftime('%Y/%m/%d')))
        changed=_date(node.findtext(SM+'lastmod',''))
        if not explicit and (not changed or not timedelta(0)<=today-changed<=timedelta(days=8)):
            continue
        ranked.append((not explicit,-(changed.toordinal() if changed else 0),loc))
    return [entry[2] for entry in sorted(set(ranked))[:1]]


def _news_items(root,src,expected,limit):
    results=[]; seen=set()
    for node in root.findall(SM+'url'):
        loc=node.findtext(SM+'loc','').strip()
        news=node.find(NEWS+'news')
        if news is None or not loc or source_for_url(loc,[src],article=True)!=src:
            continue
        title=' '.join(news.findtext(NEWS+'title','').split())
        pub=_date(news.findtext(NEWS+'publication_date',''))
        # Never use sitemap:lastmod or ordinary title (not publication proof).
        if pub!=expected or not 8<=len(title)<=240 or loc in seen:
            continue
        seen.add(loc);results.append((title,loc,pub.isoformat()))
        if len(results)>=limit:break
    return results


def discover_news(src,robots_text,fetch,publication_date,today,limit=100,*,robots_host=None):
    """Return (news:title, loc, Beijing publication day); exactly 0–2 fetches."""
    expected,current=_date(publication_date),_date(today)
    if not expected or not current or not timedelta(0)<=current-expected<=timedelta(days=8):
        return []
    if not 1<=limit<=200:
        raise ValueError('invalid news sitemap result budget')
    declared=declarations(src,robots_text,robots_host)
    if not declared:
        return []
    top=declared[0]
    root=_parse(fetch(top))  # fetch errors (including caller budget) propagate.
    if root is None:
        return []
    if root.tag==SM+'sitemapindex':
        children=_children(root,top,src,expected,current)
        if not children:
            return []
        root=_parse(fetch(children[0]))
    return _news_items(root,src,expected,limit) if root is not None and root.tag==SM+'urlset' else []
