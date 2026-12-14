#!/usr/bin/env python3
"""Download honey data from public APIs into one CSV file for each source.

Sources (HS 0409 is natural honey):
    comtrade          UN Comtrade, public preview API. Imports and exports of each country, each year. No key.
                      Local only: the UN Comtrade license forbids re-dissemination, so the default run
                      and the workflow skip it, and .gitignore keeps its file out of the repository.
    eurostat_comext   Eurostat Comext. EU imports and exports by partner country, each month. No key.
    ibge_sidra        IBGE SIDRA table 74. Production and value of honey in Brazil and its states. No key.
                      Local only until IBGE's reuse terms are confirmed.
    statcan           Statistics Canada table 32-10-0353-01. Beekeepers, colonies, production, value. No key.
    federal_register  Federal Register API. The notices of the US trade remedy cases on honey. No key.
    usitc_hts         USITC HTS REST API. The US tariff lines of heading 0409. No key.
    census_trade      US Census international trade API. US imports and exports by country, each month.
                      Key: CENSUS_API_KEY (free: https://api.census.gov/data/key_signup.html).
    ams_mars          USDA AMS MyMarketNews, "National Honey Report" (2901). Key: MARS_API_KEY.
                      See scripts/ams_api.py.
    ams_report        USDA AMS "National Honey Report", the price tables of the PDF files: December 2018 on
                      from ESMIS, and the latest issue from ams.usda.gov. No key. Needs pdftotext.
                      See scripts/ams_pdf.py.

Run from the project directory:
    python3 scripts/sources.py                         # all sources except the local-only ones
    python3 scripts/sources.py --only comtrade,statcan

Each run writes data/sources/<name>.csv for each source that worked, and data/sources/status.json
with the date, the result and the number of rows of each source. A source without its key is
skipped. A source that fails keeps its previous file. The script then ends with the exit code 1,
after it has run all the other sources. It uses only the Python standard library.
"""
import argparse
import calendar
import csv
import datetime
import io
import json
import inspect
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ams_api  # noqa: E402
import ams_pdf  # noqa: E402

USER_AGENT = 'honey-price/1.0 (+https://github.com/adoptthebees/honey-price)'
ATTEMPTS = 4
PAUSE = 5  # seconds between two attempts
RETRY_STATUS = {429, 500, 502, 503, 504}
HS6 = '040900'
STATUS_NAME = 'status.json'


class SourceError(Exception):
    """A response that the script cannot use."""


def http_get(url, headers=None, sleep=time.sleep):
    """The body at `url`. A network error, 429 or 5xx is tried again, ATTEMPTS times in all."""
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, **(headers or {})})
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in RETRY_STATUS or attempt == ATTEMPTS - 1:
                raise SourceError(f'HTTP {error.code} from {url}') from None
        except urllib.error.URLError:
            if attempt == ATTEMPTS - 1:
                raise
        sleep(PAUSE)


def get_json(get, url):
    body = get(url)
    try:
        return json.loads(body.decode('utf-8-sig'))
    except ValueError:
        raise SourceError(f'{url} did not send JSON: {body[:200]!r}') from None


def ratio(numerator, denominator, digits=4):
    if numerator is None or not denominator:
        return None
    return round(numerator / denominator, digits)


def whole(number):
    """An int for a float with no fraction, so that the CSV file has 22205 and not 22205.0."""
    return int(number) if isinstance(number, float) and number.is_integer() else number


# ---- UN Comtrade --------------------------------------------------------------------------------

COMTRADE_URL = 'https://comtradeapi.un.org/public/v1/preview/C/A/HS'
COMTRADE_REPORTERS = 'https://comtradeapi.un.org/files/v1/app/reference/Reporters.json'
COMTRADE_FIRST_YEAR = 2010
COMTRADE_LIMIT = 500  # the preview API sends 500 rows or less
FLOWS = {'M': 'import', 'X': 'export'}


def comtrade(get, key, today, pause=1.0, sleep=time.sleep):
    # The reference list keys most entries by reporterCode, a few by PartnerCode. `id` is the code of each.
    reporters = {r['id']: r for r in get_json(get, COMTRADE_REPORTERS)['results']}
    rows = []
    for year in range(COMTRADE_FIRST_YEAR, today.year):
        for flow, flow_name in FLOWS.items():
            query = urllib.parse.urlencode({'period': year, 'cmdCode': '0409', 'flowCode': flow,
                                            'partnerCode': 0, 'partner2Code': 0, 'customsCode': 'C00',
                                            'motCode': 0})
            body = get_json(get, f'{COMTRADE_URL}?{query}')
            if body.get('error'):
                raise SourceError(f'Comtrade {year} {flow}: {body["error"]}')
            data = body.get('data') or []
            if len(data) >= COMTRADE_LIMIT:
                raise SourceError(f'Comtrade {year} {flow}: {len(data)} rows, the limit of the preview API')
            for item in data:
                reporter = reporters.get(item['reporterCode'], {})
                weight, value = item.get('netWgt'), item.get('primaryValue')
                rows.append({
                    'year': year, 'flow': flow_name, 'reporter_code': item['reporterCode'],
                    'reporter_iso3': reporter.get('reporterCodeIsoAlpha3') or reporter.get('PartnerCodeIsoAlpha3', ''),
                    'reporter': reporter.get('text', ''),
                    'net_weight_kg': weight, 'value_usd': value, 'usd_per_kg': ratio(value, weight),
                    'reported': item.get('isReported'),
                })
            sleep(pause)
    return rows


# ---- Eurostat Comext -----------------------------------------------------------------------------

COMEXT_URL = 'https://ec.europa.eu/eurostat/api/comext/dissemination/statistics/1.0/data/DS-045409'
COMEXT_YEARS = 3  # the months of the last 3 years and of this year
COMEXT_FLOWS = {'1': 'import', '2': 'export'}


def json_stat_cells(body):
    """(dict of dimension -> category code, value) for each cell of a JSON-stat 2.0 dataset."""
    for cell, value, _ in json_stat_positions(body):
        yield cell, value


def json_stat_positions(body):
    """(cell, value, position) for each cell of a JSON-stat 2.0 dataset. `position` is the key of the
    flat `value` map, which the `status` map also uses."""
    ids, sizes = body['id'], body['size']
    codes = []
    for dim in ids:
        index = body['dimension'][dim]['category']['index']
        by_position = sorted(index, key=index.get) if isinstance(index, dict) else list(index)
        codes.append(by_position)
    values = body.get('value') or {}
    items = values.items() if isinstance(values, dict) else enumerate(values)
    for position, value in items:
        if value is None:
            continue
        key = str(position)
        position = int(position)
        cell = {}
        for dim, size, dim_codes in zip(reversed(ids), reversed(sizes), reversed(codes)):
            cell[dim] = dim_codes[position % size]
            position //= size
        yield cell, value, key


def eurostat_comext(get, key, today):
    query = urllib.parse.urlencode([
        ('format', 'JSON'), ('lang', 'en'), ('reporter', 'EU27_2020'), ('product', HS6),
        ('flow', '1'), ('flow', '2'), ('indicators', 'VALUE_IN_EUROS'), ('indicators', 'QUANTITY_IN_100KG'),
        ('freq', 'M'), ('sinceTimePeriod', f'{today.year - COMEXT_YEARS}-01')])
    body = get_json(get, f'{COMEXT_URL}?{query}')
    if 'error' in body:
        raise SourceError(f'Eurostat: {body["error"]}')
    partners = body['dimension']['partner']['category']['label']
    cells = {}
    for cell, value in json_stat_cells(body):
        row = cells.setdefault((cell['time'], cell['flow'], cell['partner']), {
            'month': cell['time'], 'flow': COMEXT_FLOWS[cell['flow']], 'partner_code': cell['partner'],
            'partner': partners.get(cell['partner'], ''), 'value_eur': None, 'quantity_kg': None})
        if cell['indicators'] == 'VALUE_IN_EUROS':
            row['value_eur'] = value
        elif cell['indicators'] == 'QUANTITY_IN_100KG':
            row['quantity_kg'] = whole(round(value * 100, 3))
    rows = [cells[k] for k in sorted(cells)]
    for row in rows:
        row['eur_per_kg'] = ratio(row['value_eur'], row['quantity_kg'])
    return rows


# ---- Eurostat honey producer prices --------------------------------------------------------------

EUROSTAT_HONEY_URL = 'https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/apri_ap_anouta'
EUROSTAT_HONEY_CODE = '12920000'  # "Honey - prices per 100 kg" in the dimension prod_ani


def eurostat_honey_price(get, key, today):
    """The selling price of honey for each EU country, each year from 2000. The value is in euros for 100 kg."""
    query = urllib.parse.urlencode([('format', 'JSON'), ('lang', 'EN'), ('prod_ani', EUROSTAT_HONEY_CODE),
                                    ('currency', 'EUR')])
    body = get_json(get, f'{EUROSTAT_HONEY_URL}?{query}')
    if 'error' in body:
        raise SourceError(f'Eurostat: {body["error"]}')
    if EUROSTAT_HONEY_CODE not in body['dimension']['prod_ani']['category']['index']:
        raise SourceError('Eurostat: the dataset has no honey')
    countries = body['dimension']['geo']['category'].get('label', {})
    status = body.get('status', {})
    rows = []
    for cell, value, position in json_stat_positions(body):
        hundred_kg = whole(round(float(value), 4))
        rows.append({'year': int(cell['time']), 'country_code': cell['geo'],
                     'country': countries.get(cell['geo'], ''),
                     'eur_per_100kg': hundred_kg, 'eur_per_kg': ratio(hundred_kg, 100),
                     'status': status.get(position, '')})
    rows.sort(key=lambda r: (r['year'], r['country_code']))
    return rows


# ---- IBGE SIDRA ----------------------------------------------------------------------------------

SIDRA_URL = 'https://apisidra.ibge.gov.br/values/t/74/n1/all/n3/all/v/106,215/p/all/c80/2687'
SIDRA_PRODUCTION, SIDRA_VALUE = '106', '215'


def ibge_sidra(get, key, today):
    """Production in kg for all years. The value only in reais (from 1994): older currencies are left out."""
    body = get_json(get, SIDRA_URL)
    rows = {}
    for item in body[1:]:
        row = rows.setdefault((item['D3C'], item['D1C']), {
            'year': int(item['D3C']), 'area_code': item['D1C'], 'area': item['D1N'],
            'production_kg': None, 'value_brl': None})
        try:
            number = float(item['V'])
        except ValueError:  # "-", "..", "X": no value
            continue
        if item['D2C'] == SIDRA_PRODUCTION:
            if item['MN'] != 'Quilogramas':
                raise SourceError(f'SIDRA: production unit {item["MN"]!r} is not Quilogramas')
            row['production_kg'] = whole(number)
        elif item['D2C'] == SIDRA_VALUE and item['MN'] == 'Mil Reais':
            row['value_brl'] = whole(number * 1000)
    found = [rows[k] for k in sorted(rows, key=lambda k: (int(k[0]), k[1]))]
    for row in found:
        row['brl_per_kg'] = ratio(row['value_brl'], row['production_kg'])
    return found


# ---- Statistics Canada ---------------------------------------------------------------------------

STATCAN_URL = 'https://www150.statcan.gc.ca/t1/wds/rest/getFullTableDownloadCSV/32100353/en'
STATCAN_FILE = '32100353.csv'


def statcan(get, key, today):
    """One row for each year, area and series. `value` is multiplied by the scale (thousands and so on)."""
    link = get_json(get, STATCAN_URL)
    if link.get('status') != 'SUCCESS':
        raise SourceError(f'Statistics Canada: {link}')
    with zipfile.ZipFile(io.BytesIO(get(link['object']))) as archive:
        text = archive.read(STATCAN_FILE).decode('utf-8-sig')
    rows = []
    for item in csv.DictReader(io.StringIO(text)):
        value = item['VALUE'].strip()
        scale = 10 ** int(item['SCALAR_ID'] or 0)
        rows.append({
            'year': int(item['REF_DATE']), 'area': item['GEO'], 'series': item['Estimates'],
            'unit': item['UOM'], 'value': whole(round(float(value) * scale, 3)) if value else None,
            'status': item['STATUS'],
        })
    return rows


# ---- Federal Register ----------------------------------------------------------------------------

FEDERAL_REGISTER_URL = 'https://www.federalregister.gov/api/v1/documents.json'


def federal_register(get, key, today):
    params = [('conditions[term]', 'honey'),
              ('conditions[agencies][]', 'international-trade-administration'),
              ('per_page', '1000'), ('order', 'newest')]
    params += [('fields[]', f) for f in ('document_number', 'publication_date', 'type', 'title',
                                         'docket_ids', 'html_url', 'pdf_url')]
    url = f'{FEDERAL_REGISTER_URL}?{urllib.parse.urlencode(params)}'
    rows = []
    while url:
        body = get_json(get, url)
        for item in body.get('results') or []:
            if 'honey' not in item['title'].lower():  # the search also finds notices that name honey once
                continue
            rows.append({
                'publication_date': item['publication_date'], 'document_number': item['document_number'],
                'type': item['type'], 'cases': ';'.join(item.get('docket_ids') or []),
                'title': item['title'], 'html_url': item['html_url'], 'pdf_url': item.get('pdf_url') or '',
            })
        url = body.get('next_page_url')
    return rows


# ---- USITC HTS -----------------------------------------------------------------------------------

HTS_URL = 'https://hts.usitc.gov/reststop/search?keyword=0409'


def usitc_hts(get, key, today):
    rows = []
    for item in get_json(get, HTS_URL):
        number = item.get('htsno') or ''
        if not number.startswith('0409'):
            continue
        rows.append({
            'hts_number': number, 'suffix': item.get('statisticalSuffix') or '', 'indent': item.get('indent'),
            'description': item.get('description') or '', 'general': item.get('general') or '',
            'special': item.get('special') or '', 'other': item.get('other') or '',
            'units': ';'.join(item.get('units') or []),
        })
    return rows


# ---- US Census international trade --------------------------------------------------------------

CENSUS_URL = 'https://api.census.gov/data/timeseries/intltrade'
CENSUS_YEARS = 3
CENSUS_FLOWS = {
    'import': ('imports/hs', 'I_COMMODITY', 'GEN_VAL_MO', 'GEN_QY1_MO'),
    'export': ('exports/hs', 'E_COMMODITY', 'ALL_VAL_MO', 'QTY_1_MO'),
}


def census_trade(get, key, today):
    """US general imports and total exports of HS 040900 by country, each month. The unit is in `unit`."""
    rows = []
    for flow, (path, commodity, value_field, quantity_field) in CENSUS_FLOWS.items():
        query = urllib.parse.urlencode({
            'get': f'CTY_CODE,CTY_NAME,{value_field},{quantity_field},UNIT_QY1',
            commodity: HS6, 'COMM_LVL': 'HS6', 'SUMMARY_LVL': 'DET',
            'time': f'from {today.year - CENSUS_YEARS}-01', 'key': key})
        table = get_json(get, f'{CENSUS_URL}/{path}?{query}')
        if not isinstance(table, list) or not table:
            raise SourceError(f'Census {flow}: the response is not a table')
        header = table[0]
        for line in table[1:]:
            item = dict(zip(header, line))
            value = float(item[value_field]) if item.get(value_field) else None
            quantity = float(item[quantity_field]) if item.get(quantity_field) else None
            rows.append({
                'month': item['time'], 'flow': flow, 'country_code': item['CTY_CODE'],
                'country': item['CTY_NAME'], 'value_usd': value, 'quantity': quantity,
                'unit': item.get('UNIT_QY1', ''), 'usd_per_unit': ratio(value, quantity),
            })
    rows.sort(key=lambda r: (r['month'], r['flow'], r['country_code']))
    return rows


# ---- USDA AMS MyMarketNews -----------------------------------------------------------------------

def ams_mars(get, key, today):
    """All rows of each issue of the "National Honey Report" since 1 January of last year."""
    rows = []
    for start, end in ams_api.month_ranges(datetime.date(today.year - 1, 1, 1), today):
        rows += ams_api.rows_of(ams_api.sections(ams_api.request_json(ams_api.report_url(start, end), key)))
    return rows


# ---- USDA AMS National Honey Report, PDF files ----------------------------------------------------

def last_workday(year, month):
    """The last day of the month that is not a Saturday or a Sunday."""
    day = calendar.monthrange(year, month)[1]
    while datetime.date(year, month, day).weekday() > 4:
        day -= 1
    return datetime.date(year, month, day)


def month_dates(start, end):
    """[(year, month), ...] from `start` to `end`, both years and months."""
    while start <= end:
        yield start
        start = (start[0] + 1, 1) if start[1] == 12 else (start[0], start[1] + 1)


def mirror_issues(newest, today):
    """[(issue date, URL), ...] of the mirror that hold each issue after `newest`, oldest first.

    ESMIS stops in September 2025. A copy of each issue since then is on the Barchart news store,
    named for the day that AMS published it: the last workday of the month. The store sends HTTP 403
    for a day when there is no issue."""
    newest = (newest.year, newest.month + 1) if newest.month < 12 else (newest.year + 1, 1)
    found = []
    for year, month in month_dates(newest, (today.year, today.month)):
        date = last_workday(year, month)
        if date <= today:
            found.append((date, MIRROR_URL.format(date.strftime('%Y%m%d'))))
    return found


MIRROR_URL = 'https://s3.amazonaws.com/barchart-news-store-prod/external_links/USDA/{}-fvmhoney.pdf'


def ams_report(get, key, today, previous=None, esmis_issues=None, parse=None):
    """The price tables of each issue of the "National Honey Report", from the PDF files. No key.

    The archive of ESMIS has the issues from December 2018 to September 2025. The mirror on the
    Barchart news store has the issues since then. The AMS address of the latest issue has the issue
    of this month. The rows of the previous file stay. The script downloads only the issues that the
    previous file does not have. A file of ESMIS that is not a honey report is skipped. An archived
    issue that the parser cannot read is skipped and named in the note. When the latest issue cannot
    be read, the source fails: the layout changed.
    """
    esmis_issues = esmis_issues or ams_pdf.esmis_issues
    parse = parse or ams_pdf.parse_pdf
    rows = [dict(r) for r in previous or []]
    have = {r['issue_date'] for r in rows}
    releases = {}
    for release, url in esmis_issues():
        releases[release] = url  # the release date; an issue can have 2 releases (a corrected copy)
    skipped, other, added, mirrored = [], 0, 0, 0

    def read(url, label, required):
        nonlocal other
        with tempfile.NamedTemporaryFile(suffix='.pdf') as tmp:
            tmp.write(get(url))
            tmp.flush()
            try:
                return parse(tmp.name)
            except ams_pdf.NotHoneyReport:
                other += 1
            except ams_pdf.ReportError as error:
                if required:
                    raise SourceError(f'the latest issue: {error}') from None
                skipped.append(f'{label}: {error}')
        return None

    def download(url, label, required):
        try:
            return read(url, label, required)
        except SourceError as error:
            if required or 'HTTP 403' not in str(error):
                raise
            return None  # the mirror has no issue for this day

    found = {}
    from_mirror = set()
    for release in sorted(releases):
        if release in have:
            continue
        result = download(releases[release], release, False)
        if result:
            meta, issue_rows = result
            found[meta['issue_date']] = issue_rows  # a later release of an issue replaces the earlier
    dates = {datetime.date.fromisoformat(r) for r in set(releases) | have}
    if dates:
        for date, url in mirror_issues(max(datetime.date.fromisoformat(r) for r in releases) if releases
                                       else max(dates), today):
            if date.isoformat() in have | set(found):
                continue
            result = download(url, date.isoformat(), False)
            if result:
                found[result[0]['issue_date']] = result[1]
                from_mirror.add(result[0]['issue_date'])
    latest = read(ams_pdf.LATEST_URL, 'latest', True)
    if latest:
        found[latest[0]['issue_date']] = latest[1]
        from_mirror.discard(latest[0]['issue_date'])
    for issue, issue_rows in found.items():
        if issue in have or not issue_rows:  # an issue without sales adds no row
            continue
        rows += issue_rows
        added += 1
        if issue in from_mirror:
            mirrored += 1
        have.add(issue)
    for row in rows:
        for field in ('usd_per_lb_low', 'usd_per_lb_high'):
            row[field] = whole(float(row[field]))
    rows.sort(key=lambda r: (r['issue_date'], AMS_SECTIONS.index(r['section'])))
    note = f'{added} new issues'
    if mirrored:
        note += f', {mirrored} from the mirror'
    if other:
        note += f', {other} files that are not the honey report'
    if skipped:
        note += f', skipped: {"; ".join(skipped)}'
    return rows, note


AMS_SECTIONS = ['domestic', 'canada', 'importer']


# ---- Runner --------------------------------------------------------------------------------------

# The sources whose license does not let the repository publish their rows, or whose license is not
# confirmed. Only --only runs them, and .gitignore keeps their files out of the repository.
# UN Comtrade: "for internal use only and may not be re-disseminated in any form without UNSD's
# permission" (https://uncomtrade.org/docs/policy-on-use-and-re-dissemination).
# IBGE: no terms for the reuse of SIDRA data were found (ibge.gov.br is behind bot protection).
LOCAL_ONLY = {'comtrade', 'ibge_sidra'}

# The notice that a license asks for, kept in status.json next to the result of the source.
# {date} is the day of the download.
NOTICES = {
    'eurostat_comext': ('Source: Eurostat, dataset DS-045409 (EU trade since 1988 by HS2-4-6 and CN8), '
                        'https://ec.europa.eu/eurostat/databrowser/product/view/ds-045409, accessed {date}. '
                        'Changed: quantity_kg is the quantity in 100 kg times 100, eur_per_kg is value_eur / '
                        'quantity_kg. Eurostat is not responsible for these changes. '
                        'Reuse policy: https://ec.europa.eu/eurostat/help/copyright-notice'),
    'statcan': ('Adapted from Statistics Canada, Table 32-10-0353-01 Production and value of honey, accessed '
                '{date}. This does not constitute an endorsement by Statistics Canada of this product. '
                'Licence: https://www.statcan.gc.ca/en/terms-conditions/open-licence'),
    'federal_register': 'Source: Federal Register API (public domain), accessed {date}.',
    'usitc_hts': 'Source: USITC Harmonized Tariff Schedule REST API (public domain), accessed {date}.',
    'census_trade': 'Source: US Census Bureau, international trade API (public domain), accessed {date}.',
    'ams_mars': 'Source: USDA AMS MyMarketNews, National Honey Report 2901 (public domain), accessed {date}.',
    'ams_report': ('Source: USDA AMS, National Honey Report (FVMHONEY), PDF files of ESMIS and ams.usda.gov '
                   '(public domain), accessed {date}. Prices read from the PDF tables by scripts/ams_pdf.py.'),
    'eurostat_honey_price': ('Source: Eurostat, dataset apri_ap_anouta (Selling prices of animal products, '
                             'absolute prices), product 12920000 Honey, '
                             'https://ec.europa.eu/eurostat/databrowser/product/view/apri_ap_anouta, accessed '
                             '{date}. Changed: eur_per_kg is eur_per_100kg / 100. Eurostat is not responsible '
                             'for these changes. Reuse policy: https://ec.europa.eu/eurostat/help/copyright-notice'),
}

# name: (fetch, environment variable of the key or None, columns or None for the columns of the rows)
SOURCES = {
    'comtrade': (comtrade, None, ['year', 'flow', 'reporter_code', 'reporter_iso3', 'reporter',
                                  'net_weight_kg', 'value_usd', 'usd_per_kg', 'reported']),
    'eurostat_comext': (eurostat_comext, None, ['month', 'flow', 'partner_code', 'partner',
                                                'value_eur', 'quantity_kg', 'eur_per_kg']),
    'eurostat_honey_price': (eurostat_honey_price, None, ['year', 'country_code', 'country',
                                                          'eur_per_100kg', 'eur_per_kg', 'status']),
    'ibge_sidra': (ibge_sidra, None, ['year', 'area_code', 'area', 'production_kg', 'value_brl', 'brl_per_kg']),
    'statcan': (statcan, None, ['year', 'area', 'series', 'unit', 'value', 'status']),
    'federal_register': (federal_register, None, ['publication_date', 'document_number', 'type', 'cases',
                                                  'title', 'html_url', 'pdf_url']),
    'usitc_hts': (usitc_hts, None, ['hts_number', 'suffix', 'indent', 'description', 'general',
                                    'special', 'other', 'units']),
    'census_trade': (census_trade, 'CENSUS_API_KEY', ['month', 'flow', 'country_code', 'country',
                                                      'value_usd', 'quantity', 'unit', 'usd_per_unit']),
    'ams_mars': (ams_mars, ams_api.KEY_VARIABLE, None),
    'ams_report': (ams_report, None, ['issue_date', 'market_month', 'section', 'location', 'floral_source',
                                      'color', 'usd_per_lb_low', 'usd_per_lb_high']),
}


def read_rows(path):
    """The rows of a CSV file of an earlier run, or [] when there is no file."""
    if not os.path.exists(path):
        return []
    with open(path, newline='', encoding='utf-8') as source:
        return list(csv.DictReader(source))


def write_rows(rows, columns, path):
    tmp = path + '.part'
    with open(tmp, 'w', newline='', encoding='utf-8') as out:
        writer = csv.DictWriter(out, fieldnames=columns or ams_api.columns_of(rows), extrasaction='raise',
                                lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)


def redact(text, key):
    return text.replace(key, '***') if key else text


def run(names, folder, environ, today, get=http_get, sources=SOURCES):
    """Run each source. Return the status of each source: {'result', 'rows', 'message'}."""
    os.makedirs(folder, exist_ok=True)
    found = {}
    for name in names:
        fetch, variable, columns = sources[name]
        key = None
        if variable:
            key = environ.get(variable, '').strip() or None
            if variable == ams_api.KEY_VARIABLE and not key:
                key = ams_api.read_key(environ)
            if not key:
                found[name] = {'result': 'no key', 'rows': None, 'message': f'set {variable}'}
                print(f'{name}: skipped, no {variable}')
                continue
        try:
            path = os.path.join(folder, f'{name}.csv')
            extra = {}
            if 'previous' in inspect.signature(fetch).parameters:  # a source that adds to its file
                extra['previous'] = read_rows(path)
            result = fetch(get, key, today, **extra)
            rows, note = result if isinstance(result, tuple) else (result, '')
            if not rows:
                raise SourceError('the source sent no rows')
            write_rows(rows, columns, path)
            found[name] = {'result': 'ok', 'rows': len(rows), 'message': note}
            print(f'{name}: {len(rows)} rows' + (f' ({note})' if note else ''))
        except Exception as error:  # one source must not stop the others
            message = redact(f'{type(error).__name__}: {error}', key)[:500]
            found[name] = {'result': 'error', 'rows': None, 'message': message}
            print(f'{name}: ERROR {message}', file=sys.stderr)
    return found


def write_status(folder, found, today):
    """Merge `found` into status.json. The sources that did not run keep their previous status."""
    path = os.path.join(folder, STATUS_NAME)
    status = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as source:
            status = json.load(source)
    for name, entry in found.items():
        previous = status.get(name, {})
        entry = dict(entry, checked=today.isoformat())
        entry['updated'] = today.isoformat() if entry['result'] == 'ok' else previous.get('updated')
        if name in NOTICES and entry['updated']:
            entry['notice'] = NOTICES[name].format(date=entry['updated'])
        status[name] = entry
    with open(path, 'w', encoding='utf-8') as out:
        json.dump(status, out, indent=1, sort_keys=True)
        out.write('\n')


def main(argv=None):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--only', help='comma-separated source names: ' + ', '.join(SOURCES))
    parser.add_argument('--out', default=os.path.join(root, 'data', 'sources'))
    args = parser.parse_args(argv)
    names = args.only.split(',') if args.only else [n for n in SOURCES if n not in LOCAL_ONLY]
    unknown = [n for n in names if n not in SOURCES]
    if unknown:
        parser.error(f'unknown source: {", ".join(unknown)}')
    today = datetime.date.today()
    found = run(names, args.out, os.environ, today)
    write_status(args.out, found, today)
    failed = [n for n, s in found.items() if s['result'] == 'error']
    if failed:
        sys.exit(f'failed: {", ".join(failed)}')


if __name__ == '__main__':
    main()
