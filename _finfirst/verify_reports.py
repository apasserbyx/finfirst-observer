"""Validate the published, script-independent daily archive before committing it."""
import json
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.hrefs, self.h1, self.ids, self.text = set(), 0, set(), []
        self.feed(path.read_text(encoding='utf-8'))
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.h1 += tag == 'h1'
        if tag == 'a' and a.get('href'):
            self.hrefs.add(a['href'])
        if a.get('id'):
            require(a['id'] not in self.ids, 'duplicate HTML id')
            self.ids.add(a['id'])
    def handle_data(self, s):
        self.text.append(s)

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def verify(root):
    index=read(root/'index.json')
    archive=Page(root/'index.html')
    require(archive.h1 == 1, 'archive heading missing or duplicated')
    entries=index['dates']
    keys=[e['date'] for e in entries]
    require(len(set(keys)) == len(keys) and len(keys) > 0, 'empty/duplicate dates')
    require(index['latest_date'] == max(keys), 'latest entry mismatch')
    for entry in entries:
        d=entry['date']
        require(date.fromisoformat(d).isoformat() == d, 'invalid date')
        day=root/d
        payload=read(day/'data.json')
        page=Page(day/'index.html')
        require(payload['date']==d and page.h1==1, 'report/heading mismatch on '+d)
        require(any(urlsplit(h).path.rstrip('/').split('/')[-1] == d for h in archive.hrefs), 'date not in static archive: '+d)
        seen=set()
        for section,metric in [('published','publication_reports'),('new_discoveries','new_reports'),('new_evidence','progress_reports')]:
            reports=[r for group in payload['sections'][section] for r in group['reports']]
            n=len(reports)
            require(payload['counts'][metric]==n, 'count mismatch: '+d+' '+section)
            if metric in entry:
                require(entry[metric]==n, 'archive count mismatch: '+d+' '+section)
            for r in reports:
                k=r.get('report_id') or r['url']
                require(k not in seen,'link counted twice on '+d)
                seen.add(k)
                require(urlsplit(r['url']).scheme=='https' and r['url'] in page.hrefs, 'missing static source link')
                if section=='published':
                    require(r['published_date']==d and r['date_status']=='confirmed', 'publication provenance missing')
                if section=='new_discoveries':
                    require(bool(r.get('first_seen_at')), 'discovery provenance missing')
        require('日报' in ''.join(page.text), 'missing readable document')
    return len(keys)

if __name__=='__main__':
    root=Path(sys.argv[1] if len(sys.argv)>1 else 'finfirst/reports')
    feed=Path(sys.argv[2] if len(sys.argv)>2 else 'finfirst/feed.json')
    if not (root/'index.json').exists() and read(feed).get('scan',{}).get('status')=='failed':
        print('No previous daily archive; collection outage will be reported independently.')
    else:
        print(f'Validated {verify(root)} static reports with dates, counts and clickable source evidence.')
