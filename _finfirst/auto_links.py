"""Identity-only, automatically collected formal-document group index.

Never merges rows or rewrites reviewed event membership. Only explicit publication
header identity from a directly verified government page qualifies. A group
is a duplicate-document link set, NOT corroboration or an inferred case event.
"""
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from urllib.parse import urlsplit


def normalize(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def valid_docket(value):
    # Precise issuer prefix, year and serial; never a bare serial/year.
    return bool(re.fullmatch(r"[\u3400-\u9fffA-Za-z]{2,35}〔(?:19|20)\d{2}〕[0-9]{1,8}号", value))


def valid_issuer(value):
    # Identity must be a full organization, not a broad geography, generic
    # label or abbreviated institution. Exact match, no fuzzy/alias matching.
    central = {"中华人民共和国财政部", "财政部", "中国人民银行",
               "国家金融监督管理总局", "中国证券监督管理委员会", "国家发展和改革委员会",
               "国家发展改革委", "国家外汇管理局", "国家税务总局", "商务部", "国家数据局"}
    return value in central or bool(re.fullmatch(
        r"[\u3400-\u9fff]{2,24}(?:委员会|管理局|人民政府|办公室|财政厅|财政局|人民银行|发展改革委|金融监管局|监督管理局|税务局|厅|部|局|委|分行)", value))


def direct_url(value):
    try:
        p = urlsplit(value)
        if (p.scheme != "https" or not p.hostname or p.username or p.password
                or p.port not in (443, None) or not p.path.rstrip("/")
                or p.fragment or not p.hostname.lower().endswith(".gov.cn")):
            return None
        # Query/fragment variants must never count as separate publications;
        # conservatively use host/path identity to collapse query-only aliases.
        return p.hostname.lower().rstrip(".") + p.path.rstrip("/")
    except (TypeError, ValueError):
        return None


def identity_of(record):
    if not isinstance(record, dict):
        return None
    url = record.get("url", record.get("source_url"))
    if record.get("source_url", url) != url:
        return None
    canonical = direct_url(url)
    q = record.get("quality", record)
    if not isinstance(q, dict):
        return None
    # Flattened and nested quality fields are both accepted for collect records.
    if (q.get("link_status", record.get("link_status")) != "direct_verified"
            or q.get("source_category", record.get("source_category")) not in ("中央机构", "地方政府")
            or q.get("content_type", record.get("content_type")) != "policy_document"):
        return None
    if not canonical:
        return None
    m = record.get("document_identity", q.get("document_identity"))
    if not isinstance(m, dict) or m.get("verified") is not True:
        return None
    if (m.get("origin") != "publication_header"
            or m.get("role") != "formal_publication"):
        return None
    # News, commentary, interpretation and syndicated reprints are never group
    # members even if they incidentally carry the number in metadata.
    role = record.get("role", q.get("role"))
    if role is not None and role not in ("official_origin", "publisher", "formal_publication"):
        return None
    title = record.get("title", "")
    if isinstance(title, str) and re.search(r"解读|答记者问|转载|转发|媒体报道|新闻发布会", title):
        return None
    issuer, docket = normalize(m.get("issuer")), normalize(m.get("docket"))
    if not valid_issuer(issuer) or not valid_docket(docket):
        return None
    ie, de = normalize(m.get("issuer_evidence")), normalize(m.get("docket_evidence"))
    # Strict dedicated field labels and exact values prevent interpreting mentions.
    if not re.fullmatch(r"(?:发文机关|发文单位|发文机构)[:：]" + re.escape(issuer), ie):
        return None
    if not re.fullmatch(r"(?:发文字号|文号)[:：]" + re.escape(docket), de):
        return None
    return issuer, docket, canonical, url


def iter_records(details):
    if isinstance(details, dict) and "records" in details:
        details = details["records"]
    if isinstance(details, list):
        return details
    if isinstance(details, dict):
        return [
            dict(v, url=k) for k, v in details.items()
            if isinstance(k, str) and k.startswith("https://")
            and isinstance(v, dict) and v.get("url", v.get("source_url", k)) == k
        ]
    return []


def document_groups(details):
    """Stable ID and exact evidence only; no group for unverified/unique records."""
    grouped = defaultdict(dict)
    # Reject same URL with conflicting identities, even if independently supplied.
    bycanonical = defaultdict(set)
    candidates = []
    for record in iter_records(details):
        accepted = identity_of(record)
        if accepted is None:
            continue
        issuer, docket, canonical, url = accepted
        candidates.append(accepted)
        bycanonical[canonical].add((issuer, docket))
    for issuer, docket, canonical, url in sorted(candidates):
        if len(bycanonical[canonical]) == 1:
            grouped[(issuer, docket)].setdefault(canonical, url)
    groups = []
    for (issuer, docket), urls in sorted(grouped.items()):
        if len(urls) < 2:
            continue
        ident = json.dumps([issuer, docket], ensure_ascii=False, separators=(",", ":"))
        groups.append({
            "id": "doc_" + hashlib.sha256(ident.encode("utf8")).hexdigest()[:24],
            "kind": "same_formal_document",
            "issuer": issuer,
            "docket": docket,
            "urls": sorted(urls.values()),
            "evidence_basis": "verified_publication_header_exact_issuer_and_docket",
            "independent_corroboration": False
        })
    return groups
