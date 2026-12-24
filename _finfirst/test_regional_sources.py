import json
from pathlib import Path
from unittest import TestCase,main
from source_catalog import validate_registry,source_for_url,by_alias

BASE=Path(__file__).parent
NEW=json.loads((BASE/'regional_sources.json').read_text(encoding='utf8'))

class RegionSources(TestCase):
    def test_registry_and_small_budget(self):
        self.assertEqual(len(NEW),4)
        self.assertFalse(validate_registry(NEW))
        for src in NEW:
            self.assertTrue(1<=len(src['indexes'])<=2)
            for page in src['indexes']:
                self.assertEqual(source_for_url(page,NEW),src)
                self.assertIsNone(source_for_url(page,NEW,article=True))
            self.assertEqual(by_alias(src['name'],NEW),src)

    def test_generic_paths_and_refusal(self):
        cases=[
            ('威海新闻网','https://www.whnews.cn/news/node/2026-12/01/content_123.htm'),
            ('威海新闻网','https://www.whnews.cn/2013news/2026-12/01/content_123.htm'),
            ('中国宁波网','https://news.cnnb.com.cn/system/2026/12/01/123456789.shtml'),
            ('中国宁波网','https://www.cnnb.com.cn/yongpai/static_pages/news/2026/12/01/'+'a'*24+'.html'),
            ('大武夷新闻网','https://www.greatwuyi.com/bdxw/content/202612/01/c123.html'),
            ('粤港澳都市网','https://www.ygacity.com/news/20261201/123.html')
        ]
        for name,url in cases:
            self.assertEqual(source_for_url(url,NEW,article=True),by_alias(name,NEW))
        for url in ('https://news.whnews.cn/news/node/2026-12/01/content_123.htm',
                    'https://www.whnews.cn.evil.example/news/node/2026-12/01/content_123.htm',
                    'https://nbnews.cnnb.com.cn/sz/',
                    'https://www.ygacity.com/unknown/20261201/123.html',
                    'https://www.greatwuyi.com/../bdxw/content/202612/01/c123.html'):
            self.assertIsNone(source_for_url(url,NEW,article=True))

if __name__=='__main__':main()
