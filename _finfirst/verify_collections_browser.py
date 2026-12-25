"""Actual Chrome WebDriver QA on the official hosted runner: no browser downloads.
Runs only against a local HTTP server with the built, validated repository snapshot.
"""
import contextlib, json, socket, subprocess, os, shutil, time, urllib.request, urllib.parse
from functools import partial
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from threading import Thread

ROOT=Path(__file__).resolve().parents[1]/'finfirst'
def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
def wait(fn,timeout=12):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        try:
            if fn():return
        except (ValueError,AssertionError,RuntimeError):pass
        time.sleep(.15)
    raise AssertionError('condition did not become true')
class Driver:
    def __init__(self,base,noscript=False):
        self.base=base;self.sid=None
        opts=dict(args=['--headless=new','--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--no-default-browser-check'])
        binary=shutil.which('google-chrome') or shutil.which('google-chrome-stable')
        if binary:opts['binary']=binary
        if noscript:opts['prefs']={'profile.managed_default_content_settings.javascript':2}
        res=self.req('POST','/session',dict(capabilities=dict(alwaysMatch={'browserName':'chrome','goog:chromeOptions':opts,'goog:loggingPrefs':{'browser':'ALL'}})))
        self.sid=res['sessionId']
        print('Chrome',res['capabilities']['browserVersion'],'No JS' if noscript else 'JS enabled',flush=True)
    def req(self,method,path,data=None):
        body=None if data is None else json.dumps(data).encode()
        request=urllib.request.Request(self.base+(('/session/'+self.sid) if self.sid else '')+path,data=body,method=method,headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(request,timeout=30) as response:return json.load(response)['value']
        except urllib.error.HTTPError as e:raise RuntimeError(e.read().decode()[:1000]) from e
    def js(self,script,*args):return self.req('POST','/execute/sync',dict(script=script,args=args))
    def go(self,u):self.req('POST','/url',dict(url=u))
    def viewport(self,w,h):self.req('POST','/goog/cdp/execute',dict(cmd='Emulation.setDeviceMetricsOverride',params=dict(width=w,height=h,deviceScaleFactor=1,mobile=False)))
    def click(self,selector):self.js("const e=document.querySelector(arguments[0]);if(!e)throw Error('missing '+arguments[0]);e.click()",selector)
    def native_click(self,selector):
        # The production page uses smooth scrolling; scroll to the target
        # explicitly and wait for its hit-test before the real pointer click.
        self.js("document.querySelector(arguments[0])?.scrollIntoView({block:'center',behavior:'instant'})",selector)
        wait(lambda:self.js("const e=document.querySelector(arguments[0]);if(!e)return false;const r=e.getBoundingClientRect();const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return hit===e||e.contains(hit)",selector))
        result=self.req('POST','/element',dict(using='css selector',value=selector))
        self.req('POST','/element/'+result['element-6066-11e4-a52e-4f735466cecf']+'/click',{})
    def fill(self,selector,value):self.js("const e=document.querySelector(arguments[0]);e.value=arguments[1];e.dispatchEvent(new Event('input',{bubbles:true}));",selector,value)
    def text(self,selector):return self.js("return document.querySelector(arguments[0])?.innerText",selector)
    def count(self,selector):return self.js("return document.querySelectorAll(arguments[0]).length",selector)
    def ready(self):wait(lambda:self.js("return document.querySelector('#count').textContent.includes('张卡')&&!document.querySelector('#sync').textContent.includes('加载')"))
    def no_overflow(self,w):assert self.js("return document.documentElement.scrollWidth<=innerWidth && innerWidth===arguments[0]",w)
    def close(self):
        if self.sid:
            with contextlib.suppress(Exception):self.req('DELETE','')
            self.sid=None

def main():
    packet=json.load(open(ROOT/'collections.json')); feed=json.load(open(ROOT/'feed.json'))
    assert packet['groups'],'fixture has no collections'
    work=ThreadingHTTPServer(('127.0.0.1',0),partial(Quiet,directory=str(ROOT)))
    Thread(target=work.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{work.server_port}/'
    exe=shutil.which('chromedriver') or str(Path(os.environ.get('CHROMEWEBDRIVER','/missing'))/'chromedriver')
    if not Path(exe).is_file():raise RuntimeError('official runner preinstalled ChromeDriver unavailable')
    p=port();base=f'http://127.0.0.1:{p}'
    service=subprocess.Popen([exe,f'--port={p}','--allowed-ips=127.0.0.1'],stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
    driver=None
    try:
        def up():
            try:
                with urllib.request.urlopen(base+'/status',timeout=1) as r:return json.load(r)['value']['ready']
            except OSError:return False
        wait(up)
        driver=Driver(base)
        group=next((g for g in packet['groups'] if g['kind']=='title_only' and len(g['members'])>=2),packet['groups'][0])
        sel='[data-collection-id="'+group['id']+'"]'
        for width in (320,390,768,1440):
            driver.viewport(width,900);driver.go(url+'?date=all');driver.ready();driver.no_overflow(width)
            while driver.js("return !document.querySelector('#load-more').hidden"):driver.click('#load-more')
            assert driver.count('#list [data-collection-id]')==len(packet['groups'])
            assert driver.js("const a=[...document.querySelectorAll('#list [data-collection-id]')];return new Set(a.map(x=>x.dataset.collectionId)).size===a.length")
            # Find group via member's exact headline; all distinct links still appear.
            member=group['members'][0]
            driver.fill('#q',member['title'])
            assert driver.count('#list '+sel)==1
            driver.native_click(sel+' summary')
            assert driver.js("return document.querySelector(arguments[0]).open",sel+' details')
            assert driver.count(sel+' .related-source')==len(group['members'])
            if group['kind']=='title_only':assert '待核' in driver.text(sel)
            assert driver.js("return [...document.querySelectorAll(arguments[0])].every(a=>a.href.startsWith('https://'))",sel+' .related-source a')
            driver.no_overflow(width)
            driver.native_click(sel+' .star');assert '已收藏' in driver.text(sel+' .star')
            driver.native_click('#favorites-nav');assert driver.count('#list '+sel)==1
            driver.native_click(sel+' .star');assert driver.count('#list '+sel)==0
            print('PASS',width,'px: grouping, exact headline search, disclosure, every source link, favorite toggle, no overflow',flush=True)
        # Verify existing event URL, exact-alias bookmarked URL and member-only search.
        g=next((g for g in packet['groups'] if any(m['role']=='aggregator' for m in g['members']) and g['kind']=='confirmed'),None)
        if g:
            aliases=feed.get('aliases',{});m=next((m for m in g['members'] if m['url'] in aliases),None)
            if m:
                driver.go(url+'?date=all&event='+urllib.parse.quote(g['id']));driver.ready()
                assert driver.count('#event-panel .related-source')>=len(g['members'])
                driver.js("localStorage.setItem('stars',JSON.stringify([arguments[0]]))",m['url'])
                driver.go(url+'?date=all&report='+urllib.parse.quote(m['url'],safe=''));driver.ready()
                assert driver.count('#report-detail-panel .case')==1
                driver.fill('#q',m['source']);assert driver.count('#list [data-collection-id="'+g['id']+'"]')==1
                driver.native_click('#favorites-nav');assert driver.count('#list [data-collection-id="'+g['id']+'"]')==1
                print('PASS historical event/report URL, original-member search and bookmark migration',flush=True)
        if any(m.get('published_date') for g in packet['groups'] for m in g['members']):
            g=next(g for g in packet['groups'] if any(m.get('published_date') and m['published_date'] for m in g['members']))
            d=next(m['published_date'] for m in g['members'] if m.get('published_date'))
            driver.go(url+'?date='+d+'&by=publication');driver.ready()
            while driver.js("return !document.querySelector('#load-more').hidden"):driver.click('#load-more')
            assert driver.count('#list [data-collection-id="'+g['id']+'"]')==1
            assert driver.js("return new URL(location.href).searchParams.get('by')==='publication'")
            driver.go(driver.js("return location.href"));driver.ready()
            while driver.js("return !document.querySelector('#load-more').hidden"):driver.click('#load-more')
            assert driver.count('#list [data-collection-id="'+g['id']+'"]')==1
            print('PASS member publication date filter and reloadable date URL',flush=True)
        logs=driver.req('POST','/se/log',{'type':'browser'})
        errors=[x for x in logs if x.get('level')=='SEVERE' and 'Uncaught' in x.get('message','')]
        assert not errors,errors
        driver.close();driver=Driver(base,True);driver.viewport(320,740)
        driver.go(url)
        assert driver.text('#sync')=='正在加载报道…','JavaScript disabling not confirmed'
        assert driver.js("return document.querySelector('.collection-archive-link').href===arguments[0]+'collections.html'",url)
        driver.native_click('.collection-archive-link')
        wait(lambda:driver.count('details.collection')==len(packet['groups']))
        driver.native_click('details.collection summary')
        assert driver.js("return document.querySelector('details.collection').open")
        driver.no_overflow(320)
        print('PASS actual Chrome with JavaScript disabled: static archive, native disclosure, no overflow',flush=True)
    finally:
        if driver:driver.close()
        service.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):service.wait(timeout=5)
        work.shutdown()
if __name__=='__main__':main()
