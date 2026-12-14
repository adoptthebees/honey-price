"""Tests for scripts/ams_api.py. Run: python3 -m unittest discover -s scripts -p test_ams_api.py"""
import base64
import datetime
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ams_api as ams  # noqa: E402

KEY = 'secret-key-123'
D = datetime.date


class Handler(http.server.BaseHTTPRequestHandler):
    """Answers from `server.replies`, a list of (status, body). Keeps each request in `server.seen`."""

    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get('Authorization')))
        status, body = self.server.replies.pop(0)
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        self.server.replies, self.server.seen = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_key_is_the_basic_user_name_with_an_empty_password(self):
        self.server.replies = [(200, [])]
        ams.request_json(self.base + '/x', KEY)
        auth = self.server.seen[0][1]
        self.assertEqual(base64.b64decode(auth.split(' ', 1)[1]).decode(), KEY + ':')

    def test_refused_key_stops_at_once_and_the_message_has_no_key(self):
        self.server.replies = [(401, {'message': 'User is not found'})]
        with self.assertRaises(ams.ApiError) as caught:
            ams.request_json(self.base + '/x', KEY, sleep=lambda s: None)
        self.assertIn('401', str(caught.exception))
        self.assertNotIn(KEY, str(caught.exception))
        self.assertEqual(len(self.server.seen), 1)

    def test_busy_server_is_tried_again(self):
        self.server.replies = [(503, {}), (429, {}), (200, {'ok': 1})]
        self.assertEqual(ams.request_json(self.base + '/x', KEY, sleep=lambda s: None), {'ok': 1})
        self.assertEqual(len(self.server.seen), 3)

    def test_latest_reads_the_public_list_without_a_key(self):
        self.server.replies = [(200, {'numberOfReports': 1, 'reports': [{
            'id': 2901, 'reportBeginDate': '2026-10-30', 'publishedDate': '2026-10-30 16:18:17 MDT',
            'final': True, 'correction': False}]})]
        issue = ams.latest(self.base)
        self.assertEqual(issue['date'], '2026-10-30')
        self.assertIsNone(self.server.seen[0][1])
        self.server.replies = [(200, {'numberOfReports': 0, 'reports': []})]
        with self.assertRaises(ams.ApiError):
            ams.latest(self.base)

    def test_report_url_asks_for_all_sections_of_the_dates(self):
        url = ams.report_url(D(2026, 10, 1), D(2026, 10, 31), self.base)
        self.assertEqual(url, self.base + '/v1.2/reports/2901'
                         '?q=report_begin_date=10/01/2026:10/31/2026&allSections=true')


class MonthTest(unittest.TestCase):
    def test_ranges_are_cut_to_the_dates_and_cross_the_year(self):
        self.assertEqual(ams.month_ranges(D(2025, 11, 15), D(2026, 1, 10)), [
            (D(2025, 11, 15), D(2025, 11, 30)),
            (D(2025, 12, 1), D(2025, 12, 31)),
            (D(2026, 1, 1), D(2026, 1, 10))])
        self.assertEqual(ams.month_ranges(D(2024, 2, 1), D(2024, 2, 29)), [(D(2024, 2, 1), D(2024, 2, 29))])
        self.assertEqual(ams.month_ranges(D(2026, 3, 2), D(2026, 3, 1)), [])


class SectionTest(unittest.TestCase):
    def test_one_section_object_and_a_list_are_both_read(self):
        one = {'reportSection': 'Report Detail', 'stats': {'totalRows': 1, 'returnedRows': 1}, 'results': [{}]}
        self.assertEqual(ams.sections(one), [one])
        self.assertEqual(ams.sections([one, one]), [one, one])

    def test_a_cut_off_section_stops(self):
        cut = {'reportSection': 'Report Detail', 'stats': {'totalRows': 9000, 'returnedRows': 5000},
               'results': [{}] * 5000}
        with self.assertRaisesRegex(ams.ApiError, '5000 of 9000'):
            ams.sections([cut])

    def test_a_section_without_results_stops(self):
        with self.assertRaises(ams.ApiError):
            ams.sections({'message': 'Access is denied'})

    def test_rows_of_all_sections_keep_every_field_in_the_csv(self):
        found = [
            {'reportSection': 'Report Header', 'results': [{'report_date': '10/30/2026', 'narrative': 'Steady'}]},
            {'reportSection': 'Report Detail', 'results': [
                {'report_date': '10/30/2026', 'state': 'CALIFORNIA', 'low_price': 2.23, 'tags': ['a', 'b']}]},
        ]
        rows = ams.rows_of(found)
        self.assertEqual(ams.columns_of(rows), ['section', 'report_date', 'narrative', 'state', 'low_price', 'tags'])
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'rows.csv')
            ams.write_csv(rows, path)
            back = ams.read_csv(path)
        self.assertEqual(back[0]['state'], '')
        self.assertEqual(back[1]['section'], 'Report Detail')
        self.assertEqual(back[1]['low_price'], '2.23')
        self.assertEqual(json.loads(back[1]['tags']), ['a', 'b'])


class PriceTest(unittest.TestCase):
    ROWS = [
        {'report_date': '10/30/2026', 'state': 'DAKOTA', 'low_price': '1.75', 'high_price': '2.23'},
        {'report_date': '10/30/2026', 'state': 'TEXAS', 'low_price': '$2.35', 'high_price': ''},
        {'report_date': '10/30/2026', 'state': 'OHIO', 'low_price': 'too few prices', 'high_price': None},
    ]

    def test_range_middle_and_kilogram(self):
        found = ams.price_rows(self.ROWS, 'low_price', 'high_price')
        self.assertEqual([r['state'] for r in found], ['DAKOTA', 'TEXAS'])
        self.assertEqual(found[0]['usd_per_lb_mid'], 1.99)
        self.assertAlmostEqual(found[0]['usd_per_kg_mid'], 1.99 / 0.45359237, places=4)
        self.assertEqual((found[1]['usd_per_lb_low'], found[1]['usd_per_lb_high']), (2.35, 2.35))

    def test_missing_price_fields_name_the_fields_that_have_price(self):
        rows = [{'section': 'Report Detail', 'price_min': '1', 'price_max': '2'}]
        with self.assertRaisesRegex(ams.ApiError, 'price_min, price_max'):
            ams.price_rows(rows, 'low_price', 'high_price')


class KeyTest(unittest.TestCase):
    def test_environment_comes_before_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'key')
            with open(path, 'w') as out:
                out.write(' file-key \n')
            self.assertEqual(ams.read_key({}, path), 'file-key')
            self.assertEqual(ams.read_key({ams.KEY_VARIABLE: 'env-key'}, path), 'env-key')
            self.assertIsNone(ams.read_key({}, os.path.join(folder, 'none')))


if __name__ == '__main__':
    unittest.main()
