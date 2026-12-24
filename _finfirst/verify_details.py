"""Fail closed on corrupted detail data, not on a publisher outage."""
import json
import sys
from datetime import datetime
from pathlib import Path
from collect import host_of, source_for
from auto_links import document_groups

def ensure(test, message):
    if not test:
        raise ValueError(message)

def stamp(value):
    ensure(isinstance(value, str), 'expected an ISO timestamp')
    date = datetime.fromisoformat(value)
    ensure(date.tzinfo is not None, 'timestamp missing timezone')
    return date

def verify(packet, feed):
    ensure(packet.get('schema_version') == 1 and isinstance(packet.get('records'), dict), 'invalid detail format')
    generated = stamp(packet['generated_at'])
    ensure(isinstance(feed.get('rows'), list) and isinstance(feed.get('quality'), dict), 'missing source index')
    records = packet['records']
    for key, row in records.items():
        ensure(bool(host_of(key)) and key == row.get('source_url'), 'bad source identity')
        kinds = set()
        status = row.get('status')
        last = stamp(row['last_attempt_at'])
        ensure(last <= generated, 'future last attempt')
        ensure(status in ('ready','partial','insufficient'), 'invalid status')
        ensure(row.get('attempt_status') in ('ok','failed','insufficient'), 'invalid retrieval state')
        final = row.get('verified_final_url')
        if final:
            ensure(host_of(final) and source_for(key) and source_for(key) == source_for(final), 'unverified final publisher')
        sections = row.get('sections')
        ensure(isinstance(sections,list) and len(sections) <= 6, 'invalid sections')
        require_text = status in ('ready','partial')
        ensure(bool(sections) == require_text, 'detail state/evidence mismatch')
        if require_text:
            first = stamp(row['first_detail_at'])
            success = stamp(row['last_success_at'])
            ensure(first <= success <= generated and final, 'invalid detail evidence history')
            ensure((last <= success if row.get('attempt_status') == 'ok' else success <= last), 'contradictory attempt history')
        for section in sections:
            ensure(all(isinstance(section.get(k), str) and section[k].strip() for k in ('label','text','locator','kind')), 'empty fact or provenance')
            ensure(len(section['text']) <= 150 and len(section['locator']) <= 90, 'unbounded detail')
            ensure(section.get('source_url',key) in (key, final), 'unlinked citation')
            ensure(section['kind'] not in kinds, 'duplicate detail field')
            kinds.add(section['kind'])
    stats = packet.get('stats', {})
    ensure(stats.get('status') in ('idle','failed','partial','ok'), 'unknown run state')
    names = ('attempted','succeeded','failed','insufficient','new_details','changed_details')
    ensure(all(type(stats.get(k)) is int and stats[k] >= 0 for k in names), 'bad scan counters')
    ensure(stats['attempted'] == stats['succeeded'] + stats['failed'] + stats['insufficient'], 'invalid scan totals')
    ensure(stats['new_details'] <= stats['changed_details'] <= stats['succeeded'] <= stats['attempted'] <= 10, 'detail observations cannot exceed attempts')
    ensure(packet.get('document_groups', []) == document_groups(packet), 'unsupported document links')
    return sum(r.get('status') in ('ready','partial') for r in records.values())

if __name__ == '__main__':
    packet, feed = (json.loads(Path(p).read_text(encoding='utf-8')) for p in sys.argv[1:3])
    print(f'{verify(packet,feed)} source-backed records; {len(packet["records"])} recorded entries.')
