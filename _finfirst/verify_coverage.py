"""Publication gates: stable benchmark; self-consistent counts, links and evidence."""
from collections import Counter
import copy, json, hashlib, sys
from pathlib import Path
from coverage_bridge import valid_resolution
from coverage_metrics import build_metrics
from collect import host_of, AGG_DOMAINS
from source_catalog import validate_registry
ROOT=Path(__file__).resolve().parent.parent
BENCH='47b2ef0225f804faffe6053a013de4d48ed7ea5a'
def must(cond,msg):
    if not cond: raise ValueError(msg)
def verify(bench, feed, coverage, details, metrics):
    b=bench['records']
    must(bench['source_commit']==BENCH and bench.get('source_blobs',{}).get('feed')=='51fe2f4aef86563a14806848445f521aa34c7d15','benchmark source must not drift')
    digest=hashlib.sha256(json.dumps(b,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    must(digest=='1522f1728f52bc80804edb207b2da68fd6efc7422b967b2b2c7fedcc37ab1f91','frozen corpus payload changed')
    must(len(b)==len({r['id'] for r in b})==len({r['url'] for r in b})==92,'fixed corpus changed')
    must(dict(Counter(r['original_group'] for r in b))=={'attemptable':15,'unsupported':3,'no_direct':74},'baseline breakdown changed')
    lookup={r[7]:r for r in feed['rows']}
    for key,r in coverage['records'].items():
        if r.get('status')=='verified':
            must(bool(host_of(r.get('source_url',''))) and host_of(r['source_url']) not in AGG_DOMAINS,'aggregate is not a verified direct link')
            if key in lookup:must(valid_resolution(lookup[key],r),'incomplete or non-equivalent original: '+key[:60])
    for name in ['baseline','rolling']:
        m=metrics[name]; rs=metrics['records'][name]
        must(m['total']==len(rs) and (name!='baseline' or m['total']==92),'cohort marker mismatch')
        for key in ('current_direct','eligible_now','readable_ever','detail_readable_ever'):
            must(type(m[key]) is int and 0<=m[key]<=m['total'],'invalid '+key)
        must(m['readable_ever']>=m['detail_readable_ever'],'detail exceeds positive reading evidence')
        must(sum(m['reason_counts'].values())==m['total'],'root-cause denominator mismatch')
        seen=set()
        for row in rs:
            must(row['id'] not in seen,'duplicate article identity');seen.add(row['id'])
    return {k:metrics['baseline'][k] for k in ('total','eligible_now','readable_ever','detail_readable_ever')}
if __name__=='__main__':
    read=lambda p:json.loads((ROOT/p).read_text(encoding='utf8'))
    must(not validate_registry(read('_finfirst/sources.json')+read('_finfirst/regional_sources.json')),'invalid source registry')
    print(verify(read('_finfirst/baseline_v1.json'),*(read('finfirst/'+s+'.json') for s in ('feed','coverage','details','coverage_metrics'))))
