import json
from pathlib import Path
import unittest
from source_catalog import source_for_url, by_alias, date_index_urls, validate_registry

REGISTRY = json.loads(Path(__file__).with_name('sources.json').read_text(encoding='utf-8'))

class CatalogTests(unittest.TestCase):
    def test_registry(self):
        self.assertEqual(validate_registry(REGISTRY), [])

    def test_legacy_three(self):
        # Synthetic pathname fixtures; not seed articles.
        paths = [
            ('https://tt.jxnews.com.cn/news/1234567','大江新闻'),
            ('https://fjnews.fjsen.com/wap/2026-11/11/content_32123456.htm','东南网福建频道'),
            ('https://jr.jl.gov.cn/jrzx/sbdt/202612/t20261211_1234567.html','吉林省委金融办'),
        ]
        for u, name in paths:
            self.assertEqual(source_for_url(u,REGISTRY,article=True)['name'],name)

    def test_strict_article_shapes(self):
        for u in [
            'https://news.ifeng.com/', 'https://finance.sina.com.cn/',
            'https://news.ifeng.com/c/not/an/article','https://tt.jxnews.com.cn/JXNews?app=jxxbtk',
            'https://m.thepaper.cn/expressNews/2026-12-17','https://m.21jingji.com/article/20261217/herald/x.html',
            'https://www.mpaypass.com.cn/login','https://search.mpaypass.com.cn/search.asp?keywords=abc',
        ]:
            self.assertIsNone(source_for_url(u,REGISTRY,article=True),u)

    def test_host_scope(self):
        for u in [
            'https://unreviewed.ifeng.com/c/AbC',
            'https://news.ifeng.com.evil.test/c/AbC',
            'https://news.ifeng.com@evil.test/c/AbC',
            'https://news.ifeng.com:123/c/AbC',
            'https://news.ifeng.com./c/AbC',
            'https://pay.finance.eastmoney.com/a/2026122300123456.html',
            'https://news.ifeng.com/c/AbC#fragment',
            'https://news.ifeng.com/c/a%2fb',
            'https://jx.ifeng.com/c/../x',
            'http://news.ifeng.com/c/AbC',
        ]:
            self.assertIsNone(source_for_url(u,REGISTRY),u)
        self.assertEqual(source_for_url('https://jx.ifeng.com/c/AbC',REGISTRY,article=True)['name'],'凤凰网江西')
        self.assertEqual(source_for_url('https://news.ifeng.com/c/AbC',REGISTRY,article=True)['name'],'凤凰网')

    def test_alias_exact(self):
        self.assertEqual(by_alias(' ＴｈｅＰａｐｅｒ.cn ',REGISTRY)['name'],'澎湃新闻')
        self.assertEqual(by_alias('21财经',REGISTRY)['name'],'21世纪经济报道')
        self.assertIsNone(by_alias('某机构转自21财经',REGISTRY))
        self.assertIsNone(by_alias('凤凰',REGISTRY))
        self.assertIsNone(by_alias('腾讯新闻',REGISTRY))

    def test_daily_archive_window(self):
        src=by_alias('ThePaper.cn',REGISTRY)
        self.assertEqual(date_index_urls(src,'2026-12-17','2026-12-23'),['https://m.thepaper.cn/expressNews/2026-12-17'])
        for day in ('2026-01-01','2026-12-25','not-date'):
            self.assertEqual(date_index_urls(src,day,'2026-12-23'),[])

    def test_alias_or_host_collision_fails_closed(self):
        src=dict(name='sample',domains=['example.test'],aliases=['凤凰网'],exact_hosts=['news.ifeng.com'])
        bad=[*REGISTRY,src]
        self.assertTrue(validate_registry(bad))
        self.assertIsNone(by_alias('凤凰网',bad))
        self.assertIsNone(source_for_url('https://news.ifeng.com/c/AbC',bad))

if __name__ == '__main__':
    unittest.main()
