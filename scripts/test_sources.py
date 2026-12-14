"""Tests for scripts/sources.py. Run: python3 -m unittest discover -s scripts -p test_sources.py"""
import csv
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as s  # noqa: E402

TODAY = datetime.date(2026, 11, 11)


def fake_get(replies):
    """A `get` that answers each URL from the first key of `replies` that the URL contains.

    A reply that is an exception is raised, so that a test can give an HTTP error."""
    seen = []

    def get(url, headers=None):
        seen.append(url)
        for part, body in replies.items():
            if part in url:
                if isinstance(body, Exception):
                    raise body
                return body if isinstance(body, bytes) else json.dumps(body).encode()
        raise AssertionError(f'no reply for {url}')
    get.seen = seen
    return get


def read(path):
    with open(path, newline='', encoding='utf-8') as source:
        return list(csv.DictReader(source))


class JsonStatTest(unittest.TestCase):
    def test_position_gives_the_code_of_each_dimension_and_absent_cells_are_skipped(self):
        body = {'id': ['flow', 'time'], 'size': [2, 3],
                'dimension': {'flow': {'category': {'index': {'2': 1, '1': 0}}},
                              'time': {'category': {'index': ['2026-01', '2026-02', '2026-03']}}},
                'value': {'1': 10, '5': 20}}
        self.assertEqual(list(s.json_stat_cells(body)), [
            ({'time': '2026-02', 'flow': '1'}, 10), ({'time': '2026-03', 'flow': '2'}, 20)])


class EurostatTest(unittest.TestCase):
    def test_value_and_quantity_of_a_cell_join_in_one_row(self):
        body = {'id': ['freq', 'reporter', 'partner', 'product', 'flow', 'indicators', 'time'],
                'size': [1, 1, 2, 1, 1, 2, 1],
                'dimension': {
                    'freq': {'category': {'index': {'M': 0}}},
                    'reporter': {'category': {'index': {'EU27_2020': 0}}},
                    'partner': {'category': {'index': {'CN': 0, 'UA': 1}, 'label': {'CN': 'China', 'UA': 'Ukraine'}}},
                    'product': {'category': {'index': {'040900': 0}}},
                    'flow': {'category': {'index': {'1': 0}}},
                    'indicators': {'category': {'index': {'VALUE_IN_EUROS': 0, 'QUANTITY_IN_100KG': 1}}},
                    'time': {'category': {'index': {'2026-08': 0}}}},
                'value': {'0': 3000, '1': 15, '2': 900}}
        rows = s.eurostat_comext(fake_get({'DS-045409': body}), None, TODAY)
        self.assertEqual(rows, [
            {'month': '2026-08', 'flow': 'import', 'partner_code': 'CN', 'partner': 'China',
             'value_eur': 3000, 'quantity_kg': 1500, 'eur_per_kg': 2.0},
            {'month': '2026-08', 'flow': 'import', 'partner_code': 'UA', 'partner': 'Ukraine',
             'value_eur': 900, 'quantity_kg': None, 'eur_per_kg': None}])


class EurostatHoneyPriceTest(unittest.TestCase):
    def test_a_status_letter_sticks_to_the_cell_that_it_describes(self):
        body = {'id': ['freq', 'currency', 'prod_ani', 'geo', 'time'], 'size': [1, 1, 1, 2, 2],
                'dimension': {
                    'freq': {'category': {'index': {'A': 0}}},
                    'currency': {'category': {'index': {'EUR': 0}}},
                    'prod_ani': {'category': {'index': {'12920000': 0}, 'label': {'12920000': 'Honey'}}},
                    'geo': {'category': {'index': {'DE': 0, 'PL': 1}, 'label': {'DE': 'Germany', 'PL': 'Poland'}}},
                    'time': {'category': {'index': {'2023': 0, '2024': 1}}}},
                'value': {'0': 512.5, '2': 289.44, '3': 430.2},  # no value for Germany in 2024
                'status': {'2': 'p'}}                        # the status key is the position in the value map
        rows = s.eurostat_honey_price(fake_get({'apri_ap_anouta': body}), None, TODAY)
        self.assertEqual(rows, [
            {'year': 2023, 'country_code': 'DE', 'country': 'Germany', 'eur_per_100kg': 512.5,
             'eur_per_kg': 5.125, 'status': ''},
            {'year': 2023, 'country_code': 'PL', 'country': 'Poland', 'eur_per_100kg': 289.44,
             'eur_per_kg': 2.8944, 'status': 'p'},
            {'year': 2024, 'country_code': 'PL', 'country': 'Poland', 'eur_per_100kg': 430.2,
             'eur_per_kg': 4.302, 'status': ''}])

    def test_a_dataset_without_honey_stops(self):
        body = {'id': ['prod_ani'], 'size': [1],
                'dimension': {'prod_ani': {'category': {'index': {'11110000': 0}}}}, 'value': {'0': 1}}
        with self.assertRaisesRegex(s.SourceError, 'no honey'):
            s.eurostat_honey_price(fake_get({'apri_ap_anouta': body}), None, TODAY)


class SidraTest(unittest.TestCase):
    HEAD = {'NC': 'x'}

    def item(self, year, variable, unit, value, area='1', name='Brasil'):
        return {'D3C': str(year), 'D1C': area, 'D1N': name, 'D2C': variable, 'MN': unit, 'V': value}

    def test_value_only_in_reais_and_a_dash_is_no_value(self):
        body = [self.HEAD,
                self.item(1990, '106', 'Quilogramas', '1000'),
                self.item(1990, '215', 'Mil Cruzeiros', '50'),
                self.item(2025, '106', 'Quilogramas', '2000'),
                self.item(2025, '215', 'Mil Reais', '30'),
                self.item(2025, '106', 'Quilogramas', '-', '11', 'Rondônia')]
        rows = s.ibge_sidra(fake_get({'apisidra': body}), None, TODAY)
        self.assertEqual([(r['year'], r['area'], r['production_kg'], r['value_brl'], r['brl_per_kg']) for r in rows], [
            (1990, 'Brasil', 1000, None, None), (2025, 'Brasil', 2000, 30000, 15.0), (2025, 'Rondônia', None, None, None)])

    def test_a_new_unit_of_production_stops(self):
        body = [self.HEAD, self.item(2025, '106', 'Toneladas', '2')]
        with self.assertRaisesRegex(s.SourceError, 'Toneladas'):
            s.ibge_sidra(fake_get({'apisidra': body}), None, TODAY)


class StatcanTest(unittest.TestCase):
    def test_scale_is_applied_and_an_empty_value_stays_empty(self):
        text = ('\ufeff"REF_DATE","GEO","Estimates","UOM","SCALAR_ID","VALUE","STATUS"\n'
                '"2025","Canada","Colonies","Number","0","812000",""\n'
                '"2025","Canada","Production of natural honey, total","Pounds","3","95000.5",""\n'
                '"2025","Yukon","Colonies","Number","0","","x"\n')
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as out:
            out.writestr(s.STATCAN_FILE, text)
        get = fake_get({'getFullTableDownloadCSV': {'status': 'SUCCESS', 'object': 'https://x/32100353-eng.zip'},
                        '32100353-eng.zip': archive.getvalue()})
        rows = s.statcan(get, None, TODAY)
        self.assertEqual([r['value'] for r in rows], [812000, 95000500, None])
        self.assertEqual(rows[2]['status'], 'x')


class FederalRegisterTest(unittest.TestCase):
    def test_all_pages_are_read_and_only_honey_titles_are_kept(self):
        def doc(number, title):
            return {'document_number': number, 'publication_date': '2026-09-14', 'type': 'Notice', 'title': title,
                    'docket_ids': ['A-351-857'], 'html_url': 'h', 'pdf_url': None}
        get = fake_get({
            'page=2': {'results': [doc('2', 'Raw Honey From Brazil: Final Results')]},
            'documents.json': {'results': [doc('1', 'Steel Nails From Oman'), doc('3', 'Raw Honey From India')],
                               'next_page_url': 'https://www.federalregister.gov/api/v1/documents?page=2'},
        })
        rows = s.federal_register(get, None, TODAY)
        self.assertEqual([r['document_number'] for r in rows], ['3', '2'])
        self.assertEqual(rows[0]['cases'], 'A-351-857')


class ComtradeTest(unittest.TestCase):
    REPORTERS = {'results': [{'id': 842, 'text': 'USA', 'reporterCodeIsoAlpha3': 'USA'},
                             {'id': 238, 'text': 'Falkland Isds', 'PartnerCodeIsoAlpha3': 'FLK'}]}

    def test_names_come_from_the_reference_list_and_the_unit_value_is_computed(self):
        data = {'data': [{'reporterCode': 842, 'netWgt': 200.0, 'primaryValue': 500.0, 'isReported': True},
                         {'reporterCode': 238, 'netWgt': 0, 'primaryValue': 5.0, 'isReported': False}]}
        get = fake_get({'Reporters.json': self.REPORTERS, 'preview': data})
        rows = s.comtrade(get, None, datetime.date(2011, 6, 1), pause=0)
        self.assertEqual(len(rows), 4)  # one year, two flows
        self.assertEqual((rows[0]['reporter'], rows[0]['usd_per_kg'], rows[0]['flow']), ('USA', 2.5, 'import'))
        self.assertEqual((rows[1]['reporter_iso3'], rows[1]['usd_per_kg']), ('FLK', None))

    def test_a_full_preview_page_stops_because_rows_can_be_missing(self):
        data = {'data': [{'reporterCode': 842, 'netWgt': 1, 'primaryValue': 1}] * s.COMTRADE_LIMIT}
        get = fake_get({'Reporters.json': self.REPORTERS, 'preview': data})
        with self.assertRaisesRegex(s.SourceError, 'limit'):
            s.comtrade(get, None, datetime.date(2011, 6, 1), pause=0)


class CensusTest(unittest.TestCase):
    def test_table_header_names_the_fields_of_each_flow(self):
        get = fake_get({
            'imports/hs': [['CTY_CODE', 'CTY_NAME', 'GEN_VAL_MO', 'GEN_QY1_MO', 'UNIT_QY1', 'I_COMMODITY', 'time'],
                           ['5330', 'INDIA', '1000', '500', 'KG', '040900', '2026-08']],
            'exports/hs': [['CTY_CODE', 'CTY_NAME', 'ALL_VAL_MO', 'QTY_1_MO', 'UNIT_QY1', 'E_COMMODITY', 'time'],
                           ['1220', 'CANADA', '300', '', 'KG', '040900', '2026-07']],
        })
        rows = s.census_trade(get, 'k', TODAY)
        self.assertEqual([(r['month'], r['flow'], r['country'], r['usd_per_unit']) for r in rows],
                         [('2026-07', 'export', 'CANADA', None), ('2026-08', 'import', 'INDIA', 2.0)])
        self.assertTrue(all('key=k' in url for url in get.seen))


class RunTest(unittest.TestCase):
    def test_one_failure_keeps_the_old_file_redacts_the_key_and_does_not_stop_the_others(self):
        def good(get, key, today):
            return [{'a': 1}]

        def bad(get, key, today):
            raise s.SourceError(f'HTTP 500 from https://x/?key={key}')

        sources = {'good': (good, None, ['a']), 'bad': (bad, 'BAD_KEY', ['a']), 'locked': (good, 'NO_KEY', ['a'])}
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'bad.csv'), 'w') as out:
                out.write('a\nold\n')
            with open(os.path.join(folder, s.STATUS_NAME), 'w') as out:
                json.dump({'bad': {'result': 'ok', 'updated': '2026-11-04'},
                           'other': {'result': 'ok', 'updated': '2026-10-01'}}, out)
            found = s.run(['bad', 'good', 'locked'], folder, {'BAD_KEY': 'abc123'}, TODAY, sources=sources)
            s.write_status(folder, found, TODAY)
            with open(os.path.join(folder, s.STATUS_NAME)) as source:
                status = json.load(source)
            self.assertEqual(read(os.path.join(folder, 'bad.csv')), [{'a': 'old'}])
            self.assertEqual(read(os.path.join(folder, 'good.csv')), [{'a': '1'}])
        self.assertEqual(status['bad']['result'], 'error')
        self.assertNotIn('abc123', status['bad']['message'])
        self.assertEqual(status['bad']['updated'], '2026-11-04')
        self.assertEqual(status['good']['updated'], TODAY.isoformat())
        self.assertEqual(status['locked']['result'], 'no key')
        self.assertEqual(status['other'], {'result': 'ok', 'updated': '2026-10-01'})


class AmsReportTest(unittest.TestCase):
    ESMIS = [('2025-07-01', 'esmis/a.pdf'), ('2025-07-02', 'esmis/b.pdf'), ('2025-08-01', 'esmis/tomato.pdf'),
             ('2025-09-30', 'esmis/c.pdf')]

    def parse_by_body(self, issues, bad=()):
        """A parser that reads the issue from the bytes of the fake download."""
        def parse(path):
            with open(path) as source:
                body = source.read()
            if body == 'tomato':
                raise s.ams_pdf.NotHoneyReport('not honey')
            if body in bad:
                raise s.ams_pdf.ReportError('new layout')
            return issues[body]
        return parse

    def row(self, issue, price):
        return {'issue_date': issue, 'market_month': issue[:7], 'section': 'domestic', 'location': 'Texas',
                'floral_source': 'Clover', 'color': 'White', 'usd_per_lb_low': price, 'usd_per_lb_high': price}

    def issues(self):
        return {
            'a': ({'issue_date': '2025-06-30'}, [self.row('2025-06-30', 1.0)]),
            'b': ({'issue_date': '2025-06-30'}, [self.row('2025-06-30', 1.5)]),  # a corrected copy
            'c': ({'issue_date': '2025-09-30'}, [self.row('2025-09-30', 2.0)]),
            'latest': ({'issue_date': '2026-10-30'}, [self.row('2026-10-30', 2.5)]),
        }

    def get(self):
        return fake_get({'amazonaws.com': s.SourceError('HTTP 403 from the mirror'),  # no mirror issues
                         'a.pdf': b'a', 'b.pdf': b'b', 'tomato.pdf': b'tomato', 'c.pdf': b'c',
                         'fvmhoney.pdf': b'latest'})

    def test_new_issues_join_the_old_rows_and_a_corrected_copy_wins(self):
        previous = [{k: str(v) for k, v in self.row('2025-09-30', 9.0).items()}]  # kept, not downloaded again
        get = self.get()
        rows, note = s.ams_report(get, None, TODAY, previous=previous, esmis_issues=lambda: self.ESMIS,
                                  parse=self.parse_by_body(self.issues()))
        self.assertEqual([(r['issue_date'], r['usd_per_lb_low']) for r in rows],
                         [('2025-06-30', 1.5), ('2025-09-30', 9), ('2026-10-30', 2.5)])
        self.assertNotIn('esmis/c.pdf', ' '.join(get.seen))
        self.assertEqual(note, '2 new issues, 1 files that are not the honey report')

    def test_an_unreadable_old_issue_is_named_and_an_unreadable_latest_issue_stops(self):
        rows, note = s.ams_report(self.get(), None, TODAY, esmis_issues=lambda: self.ESMIS,
                                  parse=self.parse_by_body(self.issues(), bad=('c',)))
        self.assertIn('skipped: 2025-09-30: new layout', note)
        self.assertEqual(len(rows), 2)
        with self.assertRaisesRegex(s.SourceError, 'latest issue'):
            s.ams_report(self.get(), None, TODAY, esmis_issues=lambda: self.ESMIS,
                         parse=self.parse_by_body(self.issues(), bad=('latest',)))

    def test_the_mirror_fills_the_gap_after_the_archive_and_a_403_is_a_skip(self):
        issues = self.issues()
        issues['m'] = ({'issue_date': '2026-08-31'}, [self.row('2026-08-31', 2.6)])
        get = fake_get({'20260831-fvmhoney.pdf': b'm',  # the only day of the mirror with an issue
                        'amazonaws.com': s.SourceError('HTTP 403 from the mirror'),
                        'a.pdf': b'a', 'b.pdf': b'b', 'tomato.pdf': b'tomato', 'c.pdf': b'c',
                        'fvmhoney.pdf': b'latest'})
        rows, note = s.ams_report(get, None, TODAY, esmis_issues=lambda: self.ESMIS,
                                  parse=self.parse_by_body(issues))
        self.assertEqual([(r['issue_date'], r['usd_per_lb_low']) for r in rows],
                         [('2025-06-30', 1.5), ('2025-09-30', 2), ('2026-08-31', 2.6), ('2026-10-30', 2.5)])
        self.assertEqual(note, '4 new issues, 1 from the mirror, 1 files that are not the honey report')
        self.assertIn('20251031-fvmhoney.pdf', ' '.join(get.seen))
        self.assertIn('20261030-fvmhoney.pdf', ' '.join(get.seen))
        self.assertNotIn('20261130-fvmhoney.pdf', ' '.join(get.seen))  # that day is after today

    def test_the_mirror_names_the_last_workday_of_each_month_after_the_newest_issue(self):
        found = s.mirror_issues(datetime.date(2025, 9, 30), datetime.date(2025, 11, 12))
        self.assertEqual([d.isoformat() for d, _ in found], ['2025-10-31'])  # 30 November is not here yet
        self.assertEqual(found[0][1],
                         'https://s3.amazonaws.com/barchart-news-store-prod/external_links/USDA/'
                         '20251031-fvmhoney.pdf')


if __name__ == '__main__':
    unittest.main()
