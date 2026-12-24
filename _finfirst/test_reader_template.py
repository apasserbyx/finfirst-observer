import unittest
from copy import deepcopy
from daily_template import render_report, render_index

class ReaderReportTemplate(unittest.TestCase):
    def test_backend_detail_evidence_is_not_a_reader_section(self):
        row = dict(url='https://example.org/article', title='示例政策报道', source='示例发布者',
                   published_date='2026-12-24', date_status='confirmed', summary='公开来源的简要说明。',
                   link_status='direct_verified', content_type='policy_document', role='official_origin',
                   document_date='2026-12-23')
        payload = dict(date='2026-12-24', generated_at='2026-12-24T11:02:48+08:00',
                       sections=dict(published=[dict(reports=[row], event_id='demo', review_status='explicit',
                                                      event_title='示例事件')],new_discoveries=[],new_evidence=[]),
                       counts=dict(publication_reports=1,publication_events=1,new_reports=0,progress_reports=0),
                       previous_date='2026-12-23',
                       automatic_details=dict(available=True,count=1,newly_readable=[dict(
                           url='https://example.org/evidence',title='仅后台自动提取数据')]))
        unchanged=deepcopy(payload)
        html=render_report(payload)
        self.assertEqual(payload,unchanged)
        for removed in ('automatic-details','自动详解补充','#report-detail-panel','查看当前自动详解','仅后台自动提取数据'):
            self.assertNotIn(removed,html)
        for preserved in ('https://example.org/article','?event=demo','#event-panel','2026-12-23/','2026-12-24T11:02:48+08:00'):
            self.assertIn(preserved,html)

    def test_archive_retains_date_links_without_coverage_control(self):
        html=render_index(dict(dates=[dict(date='2026-12-24',publication_reports=1)],latest_date='2026-12-24'))
        self.assertIn('2026-12-24/',html)
        self.assertNotIn('#coverage',html)
