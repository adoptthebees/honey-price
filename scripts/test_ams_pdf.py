"""Tests for scripts/ams_pdf.py. Run: python3 -m unittest discover -s scripts -p test_ams_pdf.py

The pages are built from word positions, like the output of pdftotext -bbox, so the tests need no PDF.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ams_pdf as a  # noqa: E402

WIDTH = 612.0
HEAD = [
    'NATIONAL HONEY REPORT',
    'Volume XXXVIII - Number 12 Issued Monthly December 20, 2018',
    'HONEY MARKET FOR THE MONTH OF NOVEMBER 2018',
    'Prices paid to beekeepers for extracted, unprocessed honey in major producing states by packers, cents',
    '- REPORT INCLUDES BOTH NEW AND OLD CROP HONEY - (# Some in Small Lot)',
]


def words_of(cells, y0=0.0):
    """Words from [(row, x, text), ...]: each text is split in words 6 points apart per letter."""
    words = []
    for row, x, text in cells:
        y = y0 + row * 11.0
        for word in text.split():
            words.append((x, y, x + 5.0 * len(word), word))
            x += 5.0 * len(word) + 4.0
    return words


def head_words():
    return words_of([(i, 30.0, line) for i, line in enumerate(HEAD)])


def page(cells):
    return [(WIDTH, head_words() + words_of(cells, y0=11.0 * len(HEAD)))]


def parse(cells):
    pages = page(cells)
    return a.parse_lines(a.streams(pages), a.lines_of(pages[0][1]))


def table(rows):
    return [(r['section'], r['location'], r['floral_source'], r['color'], r['usd_per_lb_low'], r['usd_per_lb_high'])
            for r in rows]


class TwoColumnTest(unittest.TestCase):
    """The layout up to about 2019: the beekeeper table continues in the right column, then the Canadian
    and the importer tables follow it there."""

    CELLS = [
        (0, 30, 'CALIFORNIA'), (0, 330, 'Mixed Flower'), (0, 420, 'Light Amber'), (0, 500, '$1.65'),
        (1, 40, 'Orange Blossom'), (1, 150, 'Light Amber'), (1, 250, '$2.25'), (1, 320, 'TEXAS'),
        (2, 40, 'Valley'), (2, 150, 'Amber'), (2, 250, '$1.80 - $1.90'),
        (2, 330, 'Clover'), (2, 420, 'White'), (2, 500, '$2.05'),
        (3, 320, 'Prices paid to Canadian Beekeepers for unprocessed, bulk honey'),
        (4, 330, 'Canola'), (4, 420, 'White'), (4, 500, '$1.36 - $1.40'),
        (5, 320, 'Prices paid to importers for bulk honey, duty paid,'),
        (6, 320, 'ARGENTINA'),
        (7, 330, 'Mixed Flowers'), (7, 420, 'Extra Light'), (7, 500, '$.99 - $1.20'),
        (9, 30, 'COLONY, HONEY PLANT AND MARKET CONDITIONS DURING NOVEMBER 2018'),
        (10, 30, 'CALIFORNIA: Rain helped. Prices $3.00'),
    ]

    def test_left_column_then_right_column_and_the_state_continues(self):
        meta, rows = parse(self.CELLS)
        self.assertEqual(meta, {'issue_date': '2018-12-20', 'market_month': '2018-11'})
        self.assertEqual(table(rows), [
            ('domestic', 'California', 'Orange Blossom', 'Light Amber', 2.25, 2.25),
            ('domestic', 'California', 'Valley', 'Amber', 1.80, 1.90),
            ('domestic', 'California', 'Mixed Flower', 'Light Amber', 1.65, 1.65),
            ('domestic', 'Texas', 'Clover', 'White', 2.05, 2.05),
            ('canada', 'Canada', 'Canola', 'White', 1.36, 1.40),
            ('importer', 'Argentina', 'Mixed Flowers', 'Extra Light', 0.99, 1.20),
        ])

    def test_two_state_headings_on_one_line_split_the_page(self):
        cells = [
            (0, 30, 'COLORADO'), (0, 320, 'OREGON'),
            (1, 40, 'Clover'), (1, 150, 'White'), (1, 250, '$2.80'),
            (2, 330, 'Blueberry'), (2, 420, 'Light Amber'), (2, 500, '$2.61'),
            (3, 30, 'Prices paid to importers for bulk honey'),
            (4, 30, 'VIETNAM'), (5, 40, 'Mixed'), (5, 150, 'Amber'), (5, 250, '$.81'),
        ]
        _, rows = parse(cells)
        self.assertEqual([(r['location'], r['floral_source']) for r in rows],
                         [('Colorado', 'Clover'), ('Vietnam', 'Mixed'), ('Oregon', 'Blueberry')])


class OneColumnTest(unittest.TestCase):
    """The layout of 2025 and 2026: one table under the other, the floral source printed once."""

    def test_continuation_rows_misprints_and_reversed_range(self):
        cells = [
            (0, 150, 'WISCONSON'), (0, 220, 'Basswood, Linden'), (0, 330, 'White'), (0, 500, '$2.60'),
            (1, 330, 'Extra Light / Light'), (1, 500, '$2.23 - $2.60'),
            (2, 220, 'Gallberry'), (2, 330, 'Dard'), (2, 500, '$1.60'),
            (3, 30, 'Prices paid to Canadian Beekeepers for unprocessed, bulk honey'),
            (4, 150, 'CANADA'), (4, 260, 'No Sales Reported'),
            (5, 30, 'Prices paid to importers for bulk honey, duty paid'),
            (6, 80, 'URUGUARY'), (6, 330, 'Extra Light Amber'), (6, 500, '$1.25 - $1.47'),
            (7, 80, 'BRAZIL'), (7, 220, 'Mixed'), (7, 330, 'Amber'), (7, 500, '$2.15 - $1.45'),
            (8, 220, 'Mixed Flowers White'), (8, 500, '$1.45 $ - $1$1.60'),
            (10, 30, 'PRECIPITATION AND WEATHER SUMMARY'),
        ]
        _, rows = parse(cells)
        self.assertEqual(table(rows), [
            ('domestic', 'Wisconsin', 'Basswood, Linden', 'White', 2.60, 2.60),
            ('domestic', 'Wisconsin', 'Basswood, Linden', 'Extra Light / Light', 2.23, 2.60),
            ('domestic', 'Wisconsin', 'Gallberry', 'Dark', 1.60, 1.60),
            ('importer', 'Uruguay', '', 'Extra Light Amber', 1.25, 1.47),
            ('importer', 'Brazil', 'Mixed', 'Amber', 1.45, 2.15),
            ('importer', 'Brazil', 'Mixed Flowers', 'White', 1.45, 1.60),
        ])

    def test_an_issue_without_sales_has_no_rows(self):
        cells = [
            (1, 30, 'Prices paid to Canadian Beekeepers'), (2, 150, 'CANADA'), (2, 260, 'No Sales Reported'),
            (3, 30, 'Prices paid to importers for bulk honey'),
        ]
        self.assertEqual(parse(cells)[1], [])


class FixTest(unittest.TestCase):
    """The misprints, the title-case place names and the short continuation rows of some issues."""

    def test_floral_misprints_and_printed_repetitions_become_one_name(self):
        cells = [
            (0, 150, 'DAKOTA'), (0, 220, 'CanoLight Amber'), (0, 330, 'White'), (0, 500, '$1.85'),
            (1, 220, 'Capper'), (1, 330, 'Light Amber'), (1, 500, '$.70'),
            (2, 220, 'Sunflower Sunflower'), (2, 330, 'Extra Light'), (2, 500, '$.93'),
            (3, 30, 'Prices paid to importers for bulk honey, duty paid'),
            (4, 80, 'BRAZIL'), (4, 220, 'Coronil'), (4, 330, 'Light Amber'), (4, 500, '$1.71'),
        ]
        _, rows = parse(cells)
        self.assertEqual([(r['floral_source'], r['color']) for r in rows],
                         [('Canola', 'White'), ('Canola', 'Light Amber'), ('Sunflower', 'Extra Light'),
                          ('Coronilla', 'Light Amber')])

    def test_a_title_case_place_comes_from_the_column_of_the_state_headings(self):
        cells = [
            (0, 150, 'CALIFORNIA'), (0, 220, 'Buckwheat'), (0, 330, 'Light Amber'), (0, 500, '$2.23'),
            (1, 150, 'DAKOTA'), (1, 220, 'Canola'), (1, 330, 'White'), (1, 500, '$1.90'),
            (2, 150, 'California'), (2, 220, 'Valley'), (2, 330, 'Extra Light Amber'), (2, 500, '$2.15'),
            # In the floral column the same word is part of a floral source, not a place.
            (3, 220, 'California Buckwheat'), (3, 330, 'Light Amber'), (3, 500, '$2.30'),
            (4, 30, 'Prices paid to Canadian Beekeepers'), (5, 150, 'CANADA'), (5, 260, 'No Sales Reported'),
        ]
        _, rows = parse(cells)
        self.assertEqual(table(rows)[:2], [
            ('domestic', 'California', 'Buckwheat', 'Light Amber', 2.23, 2.23),
            ('domestic', 'Dakotas', 'Canola', 'White', 1.90, 1.90),
        ])
        self.assertEqual(table(rows)[2:], [
            ('domestic', 'California', 'Valley', 'Extra Light Amber', 2.15, 2.15),
            ('domestic', 'California', 'California Buckwheat', 'Light Amber', 2.30, 2.30),
        ])

    def test_a_color_only_continuation_keeps_the_floral_source(self):
        cells = [
            (0, 150, 'DAKOTA'), (0, 220, 'Clover'), (0, 330, 'White'), (0, 500, '$1.90'),
            (1, 330, 'WHITE'), (1, 500, '$1.90'),
            (2, 220, 'Mixed Flowers'), (2, 330, 'Light Amber. / Light'), (2, 500, '$1.90'),
            (3, 220, '(blank)'), (3, 330, 'Light Amber'), (3, 500, '$2.60'),
            (4, 30, 'Prices paid to Canadian Beekeepers'), (5, 150, 'CANADA'),
            (5, 260, 'Mixed Flower White $1.55 - $1.56'),
        ]
        _, rows = parse(cells)
        self.assertEqual(table(rows), [
            ('domestic', 'Dakotas', 'Clover', 'White', 1.90, 1.90),
            ('domestic', 'Dakotas', 'Clover', 'White', 1.90, 1.90),
            ('domestic', 'Dakotas', 'Mixed Flowers', 'Light Amber / Light', 1.90, 1.90),
            ('domestic', 'Dakotas', '', 'Light Amber', 2.60, 2.60),
            ('canada', 'Canada', 'Mixed Flower', 'White', 1.55, 1.56),
        ])

    def test_a_price_without_a_color_keeps_the_floral_source(self):
        cells = [
            (0, 150, 'FLORIDA'), (0, 220, 'Wildflower'), (0, 330, 'Light Amber'), (0, 500, '$2.15 - $2.35'),
            (1, 500, '$2.20'),
            (2, 500, '$2.25'),
            (3, 30, 'Prices paid to Canadian Beekeepers'), (4, 150, 'CANADA'), (4, 260, 'No Sales Reported'),
        ]
        _, rows = parse(cells)
        self.assertEqual([(r['location'], r['floral_source'], r['color'], r['usd_per_lb_low'])
                          for r in rows],
                         [('Florida', 'Wildflower', 'Light Amber', 2.15),
                          ('Florida', 'Wildflower', '', 2.20), ('Florida', 'Wildflower', '', 2.25)])

    def test_a_two_column_page_keeps_the_floral_word_after_a_price_out_of_the_column_split(self):
        cells = [
            (0, 30, 'CALIFORNIA'), (0, 150, 'Clover'), (0, 240, '$1.90'), (0, 260, 'White'),
            (1, 30, 'Prices paid to importer honey'), (1, 320, 'ARGENTINA'),
        ]
        self.assertIsNone(a.column_split(words_of(cells), WIDTH))


class ErrorTest(unittest.TestCase):
    def test_a_file_without_the_tables_stops(self):
        with self.assertRaisesRegex(a.ReportError, 'price tables'):
            parse([(0, 30, 'TEXAS'), (1, 40, 'Clover'), (1, 150, 'White'), (1, 250, '$2.05')])

    def test_another_report_is_named_as_such(self):
        words = words_of([(0, 30, 'NATIONAL WATERMELON REPORT'), (1, 30, 'September 5, 2025')])
        with self.assertRaises(a.NotHoneyReport):
            a.parse_lines(a.lines_of(words))

    def test_a_row_without_a_place_stops(self):
        with self.assertRaisesRegex(a.ReportError, 'cannot read'):
            parse([(0, 40, 'Clover'), (0, 150, 'White'), (0, 250, '$2.05'),
                   (1, 30, 'Prices paid to importers for bulk honey')])


if __name__ == '__main__':
    unittest.main()
