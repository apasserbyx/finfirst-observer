"""Explicit publisher routes. URLs are hints, never proof of article provenance.

No automatic discovery of new subdomains or form submission. The caller verifies
robots/access, source headline, date, canonical and body before treating a
candidate as direct. Existing configured sources remain recognized for legacy
records; automatic promotion is strict when article=True and article_paths exist.
"""
import re
import unicodedata
from datetime import date, datetime
from urllib.parse import urlsplit


def alias_key(label):
    return ' '.join(unicodedata.normalize('NFKC', str(label or '')).strip().casefold().split())


def by_alias(label, registry):
    key = alias_key(label)
    if not key:
        return None
    hits = [s for s in registry if key in {alias_key(v) for v in [s['name'], *s.get('aliases', [])]}]
    return hits[0] if len(hits) == 1 else None


def split_url(link):
    if not isinstance(link, str) or any(c.isspace() or ord(c) < 32 for c in link) or '\\' in link:
        return None
    try:
        p = urlsplit(link)
        if (p.scheme != 'https' or not p.hostname or p.username or p.password
                or p.port not in (None, 443) or p.fragment or p.hostname.endswith('.')
                or '%' in p.path or '..' in p.path.split('/')):
            return None
        return p
    except ValueError:
        return None


def source_for_url(link, registry, *, article=False):
    p = split_url(link)
    if p is None:
        return None
    host = p.hostname.lower()
    # Explicit host wins over legacy a.b.c domain suffix matches.
    explicit = [s for s in registry if host in s.get('exact_hosts', [])]
    if explicit:
        if len(explicit) != 1:
            return None
        src = explicit[0]
    else:
        legacy = [s for s in registry if 'exact_hosts' not in s and any(
            host == d or host.endswith('.'+d) for d in s.get('domains', []))]
        if len(legacy) != 1:
            return None
        src = legacy[0]
    if article and 'article_paths' in src:
        if not any(re.fullmatch(pat, p.path) for pat in src['article_paths'].get(host, [])):
            return None
    return src


def date_index_urls(src, publication_date, today, *, max_days=8):
    """Exact public daily archive URL only, no pagination or backfill crawl."""
    def as_date(v):
        if isinstance(v, datetime):
            return v.date()
        return v if isinstance(v, date) else date.fromisoformat(v)
    try:
        day, current = as_date(publication_date), as_date(today)
        if not 0 <= (current-day).days <= max_days:
            return []
    except (TypeError, ValueError):
        return []
    result = []
    for template in src.get('date_indexes', []):
        if template.count('{date}') != 1:
            continue
        candidate = template.replace('{date}', day.isoformat())
        if source_for_url(candidate, [src]) == src:
            result.append(candidate)
    return result


def validate_registry(registry):
    """Return complete configuration error list (fail closed on collisions)."""
    errors = []
    aliases, hosts = {}, {}
    for src in registry:
        name = src.get('name', '')
        if not name or not src.get('domains'):
            errors.append('missing source name/domain')
            continue
        for label in [name, *src.get('aliases', [])]:
            a = alias_key(label)
            if not a or a in aliases:
                errors.append('duplicate/empty source alias: '+a)
            aliases[a] = name
        for host in src.get('exact_hosts', []):
            if host in hosts:
                errors.append('duplicate exact host: '+host)
            hosts[host] = name
        for host, patterns in src.get('article_paths', {}).items():
            if host not in src.get('exact_hosts', []) or not patterns:
                errors.append('article pattern without exact host: '+host)
            for pat in patterns:
                try:
                    re.compile(pat)
                except re.error:
                    errors.append('invalid article pattern: '+name)
        for i in [*src.get('indexes', []), *src.get('feeds', []), *[x.replace('{date}', '2026-01-01') for x in src.get('date_indexes', [])]]:
            if source_for_url(i, [src]) != src:
                errors.append('index outside source: '+name)
    return errors
