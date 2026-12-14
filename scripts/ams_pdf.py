#!/usr/bin/env python3
"""Read the price tables of the USDA AMS "National Honey Report" (FVMHONEY) PDF files. No key.

Sources of the PDF files:
    ESMIS archive   https://esmis.nal.usda.gov/publication/national-honey-report (December 2018 on)
    Latest issue    https://www.ams.usda.gov/mnreports/fvmhoney.pdf

The script reads the 3 price tables of page 1 and 2, in US dollars for each pound:
    domestic   prices paid to beekeepers by packers and large users, by state, floral source and color
    canada     prices paid to Canadian beekeepers
    importer   prices paid to importers for bulk honey, by origin country, floral source and color

The layout changed over the years. Up to about 2019 the tables are in 2 columns on page 1; later
issues have 1 column. The script reads the position of each word (pdftotext -bbox) and splits a
2-column page at the start of the Canadian table. A file without the tables, or a table without
prices, stops the script: an empty result must never replace good data.

Needs the program pdftotext (poppler-utils). Run from the project directory:
    python3 scripts/ams_pdf.py FILE.pdf [FILE.pdf ...]     # print the rows of each file
"""
import datetime
import html
import os
import re
import subprocess
import sys

SECTIONS = (  # (key, words that start the table)
    ('domestic', 'Prices paid to beekeepers'),
    ('canada', 'Prices paid to Canadian'),
    ('importer', 'Prices paid to importers'),
)
# A line that starts with one of these ends the price tables.
STOP = re.compile(r'^(COLONY, HONEY PLANT|PRECIPITATION AND WEATHER|The export data|U\.?S\.? EXPORTS|'
                  r'U\.?S\.? IMPORTS|The import data|HONEY MARKET CONDITIONS)', re.I)
# A color, or a range of colors such as "Extra Light / Light" or "White/ Extra Light/ Light".
# "Dard" and "Whitte" are misprints in some issues.
COLOR_WORD = r'(?:Water White|Extra White|Extra Light Amber|Extra Light|Light Amber|Light Aber|Dark Amber|' \
             r'White|Whitte|Amber|Aber|Dark|Dard|Light|Extra)'
COLOR = re.compile(rf'(?:^|\s)({COLOR_WORD}(?:\s*/\s*{COLOR_WORD})*)$', re.I)
MISPRINTS = {'dard': 'Dark', 'whitte': 'White', 'light aber': 'Light Amber', 'aber': 'Amber'}
# A price or a range "$1.65 - $1.85". A few issues leave out the dash.
PRICE = re.compile(r'\$\s*(\d*\.\d+|\d+)(?:\s*-?\s*\$\s*(\d*\.\d+|\d+))?\s*[#+*]*\s*$')
# Overprinted ranges of 2024: "$1.45 $ - $1$1.60" and "$1.74 ---- $$2.35" are "$1.45 - $1.60", "$1.74 - $2.35".
GARBLED_RANGE = re.compile(r'(\$\s*[\d.]+)\s*\$?\s*-+\s*(?:\$\d)?\$+(?=[\d.])')
WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="[\d.]+">(.*?)</word>')
PAGE = re.compile(r'<page width="([\d.]+)"')
ISSUE_DATE = re.compile(r'(January|February|March|April|May|June|July|August|September|October|November|'
                        r'December)\s+(\d{1,2}),\s+(\d{4})')
MARKET_MONTH = re.compile(r'MONTH OF\s+([A-Z]+)\s+(\d{4})')
# The first 3 letters of the month: the reports misspell some months, for example "FEBURARY".
MONTHS = {m: i for i, m in enumerate(['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT',
                                      'NOV', 'DEC'], 1)}
NOT_PLACE = {'ORGANIC', 'MIXED'}  # upper-case words that are a floral source, not a state or country
LINE_GAP = 4.0  # points: words whose tops differ by less are on one line (lines are about 11 apart)
MAX_PAGES = 3
# A place name, as most issues print it. Some issues print the place in title case instead.
PLACE_UPPER = re.compile(r"[A-Z][A-Z.'()&/-]+")
# The places that a few issues print in title case. This list stops a floral source such as "Valley"
# or "White" from becoming a place.
TITLE_PLACES = frozenset('''
    Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho
    Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota
    Mississippi Missouri Montana Nebraska Nevada New Hampshire New Jersey New Mexico New York
    North Carolina North Dakota Ohio Oklahoma Oregon Pennsylvania Rhode Island South Carolina South Dakota
    Tennessee Texas Utah Vermont Virginia Washington West Virginia Wisconsin Wyoming Dakota Dakotas
    Argentina Brazil Canada Hungary India Mexico Ukraine Uruguay Vietnam Zambia
'''.split())
PLACE_TOLERANCE = 8.0  # points between the x of a word and the x of the place column of its table
# The floral sources that some issues print wrong, and the correct name. "CanoLight" is one word in
# the floral column of the 2026 issues, and the word "Amber" after it belongs to the floral source.
FLORAL_FIXES = {'CanoLight Amber': 'Canola', 'Capper': 'Canola', 'Coronil': 'Coronilla'}


# Misspelled place names of some issues, and the correct name.
PLACE_MISPRINTS = {
    'Dakota': 'Dakotas', 'Indiaia': 'India',
    'Flordia': 'Florida', 'Georiga': 'Georgia', 'Hawii': 'Hawaii', 'Louisana': 'Louisiana',
    'Louisianna': 'Louisiana', 'Miinnesota': 'Minnesota', 'Missippi': 'Mississippi', 'Nebrask': 'Nebraska',
    'New Jesery': 'New Jersey', 'Orgeon': 'Oregon', 'Uruguary': 'Uruguay', 'Whyoming': 'Wyoming',
    'Wisconson': 'Wisconsin',
}


class ReportError(Exception):
    """The file does not have the expected tables."""


class NotHoneyReport(ReportError):
    """ESMIS lists the file under the honey report, but it is a different report (a few are)."""


def bbox(path):
    """The pdftotext -bbox output of the first pages of `path`."""
    result = subprocess.run(['pdftotext', '-bbox', '-f', '1', '-l', str(MAX_PAGES), path, '-'],
                            capture_output=True, text=True, check=True)
    return result.stdout


def pages_of(xhtml):
    """[(page width, [(x, y, x_end, text), ...]), ...] from pdftotext -bbox output."""
    pages = []
    for chunk in xhtml.split('<page ')[1:]:
        width = float(PAGE.search('<page ' + chunk).group(1))
        words = [(float(a), float(b), float(c), html.unescape(t)) for a, b, c, t in WORD.findall(chunk)]
        pages.append((width, words))
    return pages


def grouped(words):
    """[(top, [(x, text), ...]), ...]: the words grouped into lines, top to bottom, left to right."""
    lines = []
    for x, y, x_end, text in sorted(words, key=lambda w: (w[1], w[0])):
        if lines and abs(lines[-1][0] - y) < LINE_GAP:
            lines[-1][1].append((x, text))
        else:
            lines.append([y, [(x, text)]])
    return [(y, sorted(items)) for y, items in lines]


def place_columns(words):
    """The x of each place column of the page: the x of the leading word of the priced lines.

    A column must occur on 2 lines or more, so that one all-caps floral source cannot make one."""
    xs = [items[0][0] for _, items in grouped(words) if any(t.startswith('$') for _, t in items)
          and PLACE_UPPER.fullmatch(items[0][1]) and items[0][1] not in NOT_PLACE]
    return [x for x in xs if sum(abs(other - x) <= PLACE_TOLERANCE for other in xs) >= 2]


def placed_lines(words, columns=()):
    """[(top, text), ...] of the lines of `words`.

    A few issues print the place in title case ("California Valley Extra Light Amber"). The word
    becomes a place only at the x of a place column, because the same words are floral sources in the
    floral column ("California Buckwheat")."""
    lines = []
    for top, items in grouped(words):
        x, text = items[0]
        if columns and text in TITLE_PLACES and min(abs(x - c) for c in columns) <= PLACE_TOLERANCE:
            items = [(x, text.upper())] + items[1:]
        lines.append((top, ' '.join(t for _, t in items)))
    return lines


def lines_of(words, columns=()):
    """The text of each line of `words`, top to bottom."""
    return [text for _, text in placed_lines(words, columns)]


def column_split(words, width):
    """The x where the right column starts on a 2-column page, or None for 1 column.

    A page has 2 columns when the Canadian or the importer table starts in the right part of the page,
    or when 2 lines or more have a word after a price (a second row beside the first)."""
    headers = []
    for i, (x, y, _, text) in enumerate(words):
        if text == 'Prices' and x > width * 0.35 and any(
                t in ('Canadian', 'importers') and abs(wy - y) < LINE_GAP and wx > x
                for wx, wy, _, t in words[i:i + 6]):
            headers.append(x)
    starts, pairs = [], []
    for _, items in grouped(words):
        priced = False
        for x, text in items:
            if text.startswith('$'):
                priced = True
            elif priced and PLACE_UPPER.fullmatch(text) and text not in NOT_PLACE:
                starts.append(x)
                break
        # Two state headings on one line far apart: "CALIFORNIA ... NEW YORK".
        for (x1, t1), (x2, t2) in zip(items, items[1:]):
            if x2 - x1 > width * 0.25 and all(re.fullmatch(r'[A-Z]{3,}', t) for t in (t1, t2)):
                pairs.append(x2)
    if headers or pairs or len(starts) >= 2:
        # The left edge of the right column: its state headings start left of its table headings.
        return min(headers + starts + pairs) - 2
    return None


def streams(pages):
    """The lines of the report in reading order.

    On a 2-column page the band of the price tables starts after the heading of the beekeeper table
    and ends at a full-width heading such as "COLONY, HONEY PLANT ...". In the band: the left column,
    then the right column. Above and below it: the full width."""
    found = []
    for width, words in pages:
        columns = place_columns(words)
        split = column_split(words, width)
        if split is None:
            found += lines_of(words, columns)
            continue
        placed = placed_lines(words)
        heading = next((y for y, text in placed if 'OLD CROP HONEY' in text.upper()), None)
        if heading is not None:
            top = heading + LINE_GAP
        else:
            # A page that starts a table with its heading and no "OLD CROP HONEY" line.
            top = next((y for y, text in placed
                        if re.match(r'Prices paid to (?:beekeepers|Canadian|importers)', text)), 0.0)
        bottom = next((y for y, text in placed if y > top and STOP.match(text)), float('inf')) - LINE_GAP
        band = [w for w in words if top <= w[1] < bottom]
        found += lines_of([w for w in words if w[1] < top], columns)
        found += lines_of([w for w in band if w[0] < split], columns)
        found += lines_of([w for w in band if w[0] >= split], columns)
        found += lines_of([w for w in words if w[1] >= bottom], columns)
    return found


ESMIS_NODE, ESMIS_PAGE = 1570, 'national-honey-report'
LATEST_URL = 'https://www.ams.usda.gov/mnreports/fvmhoney.pdf'


def esmis_issues():
    """[(release date, PDF URL), ...] of every National Honey Report on ESMIS, oldest first."""
    import build_us_data as esmis  # the ESMIS helpers of the NASS script
    dom_id = esmis.view_dom_id(ESMIS_NODE, ESMIS_PAGE)
    found, number, last = [], 0, 0
    while number <= last:
        page = esmis.ajax_page(ESMIS_NODE, number, dom_id)
        if number == 0:
            last = esmis.last_page(page)
        rows = 0
        for row in esmis.ROW.findall(page):
            date = esmis.RELEASE_DATE.search(row)
            stamp = esmis.TIME_DATE.search(date.group(1)) if date else None
            files = esmis.RELEASE_FILES.search(row)
            pdfs = [h for h in esmis.HREF.findall(files.group(1) if files else '') if h.lower().endswith('.pdf')]
            if stamp and pdfs:
                found.append((stamp.group(1)[:10], esmis.BASE_URL + pdfs[0]))
                rows += 1
        if not rows:
            raise ReportError(f'ESMIS sent no release on page {number}')
        number += 1
    return sorted(found)


def price(text):
    return float(text if not text.startswith('.') else '0' + text)


def split_color(text):
    """(floral source, color) from text such as 'Western Wild Buckwheat Light Amber'."""
    match = COLOR.search(text)
    if not match:
        return text, ''
    parts = [MISPRINTS.get(p.strip().lower(), p.strip().title()) for p in match.group(1).split('/')]
    return text[:match.start()].strip(), ' / '.join(parts)


def clean_floral(text):
    """The floral source of a row, with the repetitions and the printed misprints removed."""
    words = text.split()
    while words and words[-1].rstrip('.`') != words[-1]:
        words[-1] = words[-1].rstrip('.`')
        if not words[-1]:
            words.pop()
    words = [word for i, word in enumerate(words) if i == 0 or word != words[i - 1]]
    floral = ' '.join(words)
    floral = FLORAL_FIXES.get(floral, floral)
    if floral.isalpha() and floral.islower():
        floral = floral.title()  # a misprint in one issue: "clover"
    return '' if floral == '(blank)' else floral  # a placeholder of the October 2026 issue


def split_place(text):
    """(place, rest): the leading upper-case words, such as 'NEW YORK' or 'ARGENTINA'.

    A color word is never a place: a continuation line of a few files is only "WHITE $1.90"."""
    words = text.split()
    i = 0
    while i < len(words) and PLACE_UPPER.fullmatch(words[i]) and words[i] not in NOT_PLACE \
            and not COLOR.fullmatch(words[i]):
        i += 1
    return ' '.join(words[:i]), ' '.join(words[i:])


LEADING_PRICE = re.compile(r'^\s*(\$\s*[\d.]+(?:\s*-\s*\$\s*[\d.]+)?)\s+(\S.*\$.*)$')


def split_leading_prices(lines):
    """Split "$2.25 Mixed Flowers White $2.28 - $2.38" in 2 lines: the first price belongs to the row
    above it, which a few files print a little higher than its price."""
    for line in lines:
        match = LEADING_PRICE.match(line)
        if match:
            yield match.group(1)
            yield match.group(2)
        else:
            yield line


def parse_lines(lines, head_lines=None):
    """Return ({'issue_date', 'market_month'}, rows) from the lines of a report.

    `head_lines` are the lines of the whole first page (both columns), which hold the dates."""
    head = ' '.join((head_lines or lines)[:40])
    if 'NATIONAL HONEY REPORT' not in head.upper():
        raise NotHoneyReport('the file is not a National Honey Report')
    issue = ISSUE_DATE.search(head)
    market = MARKET_MONTH.search(head.upper())
    if not issue or not market or market.group(1)[:3] not in MONTHS:
        raise ReportError('the report has no issue date or market month on page 1')
    meta = {
        'issue_date': datetime.datetime.strptime(' '.join(issue.groups()), '%B %d %Y').date().isoformat(),
        'market_month': f'{market.group(2)}-{MONTHS[market.group(1)[:3]]:02d}',
    }
    rows, section, place, floral, seen, pending = [], None, '', '', set(), ''
    for line in split_leading_prices(lines):
        line = line.strip()
        if STOP.match(line):
            if section:
                break
            continue
        started = next((key for key, words in SECTIONS if line.startswith(words)), None)
        if started:
            section, place, floral, pending = started, ('CANADA' if started == 'canada' else ''), '', ''
            seen.add(started)
            continue
        if not section or not line or line.startswith('National Honey Report'):
            continue
        line = GARBLED_RANGE.sub(r'\1 - $', line)
        match = PRICE.search(line)
        if match and not line[:match.start()].strip() and pending:
            line = pending + ' ' + line  # the price is a little lower than its row in a few files
            match = PRICE.search(line)
        pending = '' if match else line
        text = line[:match.start()].strip() if match else line
        # A row can share its line with the end of a table heading, for example
        # "cents per pound, ex-dock or point of entry unless otherwise stated. Mixed Flower White".
        text = re.sub(r'^.*\b(?:otherwise stated|per pound)\.\s*', '', text)
        text = re.sub(r'(?<=[A-Za-z])\.(?=\s|$)', '', text)  # "Light Amber. / Light" is one color
        text = re.sub(r'^([A-Z]{3,})([A-Z][a-z])', r'\1 \2', text)  # "CALIFORNIABuckwheat"
        new_place, rest = split_place(text)
        if new_place:
            place, floral = new_place, ''
            if section == 'canada' and place != 'CANADA':
                section = 'importer'  # a few issues leave out the heading of the importer table
        if not match:
            continue  # a heading of a state or country, a note, or "No Sales Reported"
        rest_floral, color = split_color(rest)
        if rest_floral:
            floral = clean_floral(rest_floral)
        first = price(match.group(1))
        second = price(match.group(2)) if match.group(2) else first
        low, high = min(first, second), max(first, second)  # a few issues print the range high to low
        if not place or not (color or floral) or len(floral) > 40:
            raise ReportError(f'{section}: cannot read the line {line!r}')
        location = PLACE_MISPRINTS.get(place.title(), place.title())
        rows.append(dict(meta, section=section, location=location, floral_source=floral, color=color,
                         usd_per_lb_low=low, usd_per_lb_high=high))
    # Some issues have no sales at all (April 2025). The table headings must be there all the same:
    # without them the layout is new and the script cannot know if it missed the prices.
    if 'domestic' not in seen or ('canada' not in seen and 'importer' not in seen):
        raise ReportError(f'issue {meta["issue_date"]}: the price tables are not where they are expected')
    return meta, rows


def parse_pdf(path):
    pages = pages_of(bbox(path))
    if not pages:
        raise ReportError(f'{path}: pdftotext found no page')
    return parse_lines(streams(pages), lines_of(pages[0][1]))


def main(argv):
    for path in argv:
        meta, rows = parse_pdf(path)
        print(f"{os.path.basename(path)}: issue {meta['issue_date']}, market {meta['market_month']}, {len(rows)} rows")
        for row in rows:
            print(f"  {row['section']:9} {row['location']:16} {row['floral_source']:26} {row['color']:18} "
                  f"{row['usd_per_lb_low']:.2f}-{row['usd_per_lb_high']:.2f}")


if __name__ == '__main__':
    main(sys.argv[1:])
