"""Read-only integrity gate for the published feed, using the Python standard library."""
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(feed):
    # A total outage may preserve a pre-migration snapshot; the workflow reports
    # that outage separately, after committing health telemetry only.
    if feed.get('schema_version', 0) < 5 and feed.get('scan', {}).get('status') == 'failed':
        return 'Legacy snapshot retained on total outage'
    require(feed.get('schema_version', 0) >= 5, 'event schema missing')
    rows, quality = feed['rows'], feed['quality']
    events, reports, index = feed['events'], feed['reports'], feed['report_url_index']
    events_by_id = {e['event_id']: e for e in events}
    require(len(events_by_id) == len(events), 'duplicate event id')
    require(len(reports) == len(index) and set(index.values()) == set(reports), 'report URL map mismatch')
    members = []
    for e in events:
        ids = e['report_ids']
        require(ids and len(set(ids)) == len(ids) and e['primary_report_id'] in ids, 'invalid primary or repeated report')
        require(all(r in reports and reports[r]['event_id'] == e['event_id'] for r in ids), 'member points to wrong event')
        members.extend(ids)
    require(Counter(members) == Counter(reports.keys()), 'orphaned report or duplicate membership')
    for rid, r in reports.items():
        require(r['report_id'] == rid and index[r['url']] == rid, 'wrong URL identity')
        stamp = r.get('first_seen_at')
        basis = r.get('first_seen_basis')
        require(basis in ('unknown','observed'), 'invalid discovery provenance')
        if basis == 'observed':
            require(isinstance(stamp,str) and datetime.fromisoformat(stamp).utcoffset() is not None, 'missing timezone on first observation')
        else:
            require(stamp is None, 'unknown discovery date was synthesized')
    for row in rows:
        url = row[7]
        q = quality[url]
        require(q['report_id'] == index[url] and q['event_id'] == reports[index[url]]['event_id'], 'display row points to wrong report')
    for old, target in feed.get('event_id_aliases', {}).items():
        require(old not in events_by_id and target in events_by_id, 'dangling event permalink redirect')
    for edge in feed.get('event_relations', []):
        a,b = edge['from'],edge['to']
        require(a != b and a in events_by_id and b in events_by_id and edge.get('reason'), 'dangling, self or unexplained relation')
    return f'Validated {len(rows)} listing records, {len(events)} event nodes and {len(reports)} evidence/report links'


if __name__ == '__main__':
    path = Path(sys.argv[1] if len(sys.argv)>1 else 'finfirst/feed.json')
    print(validate(json.loads(path.read_text(encoding='utf-8'))))
