import unittest
from publisher_sitemaps import discover_news,declarations
SRC=dict(name='Publisher',domains=['example.com'],exact_hosts=['news.example.com'],article_paths={'news.example.com':[r'/a/[0-9]+\.html']})
TOP='https://news.example.com/sitemap.xml'
CHILD='https://news.example.com/news-map-20261223.xml'
ROBOTS={'news.example.com':f'User-agent: *\nSitemap: {TOP}'}
NS='xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9"'
URL='https://news.example.com/a/123.html'
def urlset(inner):return f'<urlset {NS}>{inner}</urlset>'.encode()
def article(url=URL,title='首单创新金融业务公开报告',day='2026-12-23'):
    return f'<url><loc>{url}</loc><news:news><news:title>{title}</news:title><news:publication_date>{day}</news:publication_date></news:news></url>'
class SitemapTests(unittest.TestCase):
    def obtain(self,files,robots=ROBOTS,day='2026-12-23'):
        calls=[]
        def fetch(url):calls.append(url);return files[url]
        result=discover_news(SRC,robots,fetch,day,'2026-12-23')
        return result,calls
    def test_real_metadata_format(self):
        rows,calls=self.obtain({TOP:urlset(article())})
        self.assertEqual(rows,[('首单创新金融业务公开报告',URL,'2026-12-23')]);self.assertEqual(calls,[TOP])
    def test_no_title_or_date(self):
        body=urlset(f'<url><loc>{URL}</loc><lastmod>2026-12-23</lastmod><title>首单金融业务公开案例</title></url>'+article(day='2026-12-22'))
        self.assertEqual(self.obtain({TOP:body})[0],[])
    def test_child_one_explicit(self):
        root=f'<sitemapindex {NS}><sitemap><loc>https://news.example.com/archive.xml</loc><lastmod>2026-12-23</lastmod></sitemap><sitemap><loc>{CHILD}</loc></sitemap><sitemap><loc>https://news.example.com/news-older.xml</loc><lastmod>2026-12-21</lastmod></sitemap></sitemapindex>'.encode()
        rows,calls=self.obtain({TOP:root,CHILD:urlset(article())})
        self.assertEqual(calls,[TOP,CHILD]);self.assertTrue(rows)
    def test_no_recurse(self):
        root=f'<sitemapindex {NS}><sitemap><loc>{CHILD}</loc></sitemap></sitemapindex>'.encode()
        self.assertEqual(self.obtain({TOP:root,CHILD:root}),([],[TOP,CHILD]))
    def test_robots_attribution(self):
        self.assertEqual(declarations(SRC,{'wrong.example.com':f'Sitemap: {TOP}'}),[])
        self.assertEqual(declarations(SRC,{'news.example.com':'Sitemap: https://bad.example.com/news.xml'}),[])
        self.assertEqual(declarations(SRC,f'Sitemap: {TOP}'),[])
    def test_urls_strict(self):
        body=urlset(article('https://bad.example.com/a/123.html')+article('https://news.example.com/login')+article(URL+'#x'))
        self.assertEqual(self.obtain({TOP:body})[0],[])
    def test_reject_malicious_or_oversize(self):
        for body in [b'<!DOCTYPE urlset [<!ENTITY a "test">]>'+urlset(article()),b'x'*1_000_001,b'\x00']:
            self.assertEqual(self.obtain({TOP:body})[0],[])
    def test_no_backfill_and_dates(self):
        self.assertEqual(self.obtain({},day='2026-01-01'),([],[]))
        self.assertEqual(self.obtain({TOP:urlset(article(day='2026-12-22T16:05:00Z'))})[0][0][2],'2026-12-23')
    def test_fetch_budget_propagates(self):
        def fetch(url):raise RuntimeError('budget')
        with self.assertRaisesRegex(RuntimeError,'budget'):
            discover_news(SRC,ROBOTS,fetch,'2026-12-23','2026-12-23')
if __name__=='__main__':unittest.main()
