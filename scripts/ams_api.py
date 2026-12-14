#!/usr/bin/env python3
"""Read the USDA AMS "National Honey Report" (report 2901, FVMHONEY) from the MyMarketNews API.

Source:  USDA Agricultural Marketing Service, MyMarketNews API (MARS), marsapi.ams.usda.gov.
         Public domain. The data rows need a free personal API key: log in at
         mymarketnews.ams.usda.gov with USDA eAuthentication, open your profile, "Show API key".

Run from the project directory:
    python3 scripts/ams_api.py latest                      # no key: the newest issue of the report
    python3 scripts/ams_api.py sections                    # the sections and fields of the newest issue
    python3 scripts/ams_api.py fetch --from 2026-01-01     # all rows of each issue into a CSV file
    python3 scripts/ams_api.py prices                      # the price rows in US dollars for each lb and kg

The key comes from the environment variable MARS_API_KEY, else from the first line of
~/.config/honey-price/mars_api_key. The script never prints or writes the key.
It uses only the Python standard library.
"""
import argparse
import base64
import calendar
import csv
import datetime
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SLUG_ID = 2901
API_URL = 'https://marsapi.ams.usda.gov/services'
REPORT_PATH = f'/v1.2/reports/{SLUG_ID}'
LATEST_PATH = f'/v3.1/public/listPublishedReport/{SLUG_ID}?format=json'  # public: no key
KEY_VARIABLE = 'MARS_API_KEY'
KEY_FILE = os.path.join('~', '.config', 'honey-price', 'mars_api_key')
USER_AGENT = 'honey-price/1.0 (+https://github.com/adoptthebees/honey-price)'
ATTEMPTS = 4
PAUSE = 5  # seconds between two attempts
RETRY_STATUS = {429, 500, 502, 503, 504}
KG_PER_LB = 0.45359237
FIRST_DATE = datetime.date(2026, 1, 1)  # the default start of `fetch`


class ApiError(Exception):
    """A response that the script cannot use. The message never contains the key."""


def read_key(environ=os.environ, key_file=KEY_FILE):
    """The API key from the environment, else from the key file. None when there is no key."""
    key = environ.get(KEY_VARIABLE, '').strip()
    if key:
        return key
    path = os.path.expanduser(key_file)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as source:
            key = source.readline().strip()
    return key or None


def request_json(url, key=None, sleep=time.sleep):
    """The decoded JSON body at `url`. The key is the user name of basic authentication.

    A network error, 429 or 5xx is tried again, ATTEMPTS times in all. 401 and 403 stop at once.
    """
    headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    if key:
        headers['Authorization'] = 'Basic ' + base64.b64encode(f'{key}:'.encode()).decode('ascii')
    request = urllib.request.Request(url, headers=headers)
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise ApiError(f'HTTP {error.code} from {url}: the API did not accept the key. '
                               f'Set {KEY_VARIABLE} to the key of your MyMarketNews profile.') from None
            if error.code not in RETRY_STATUS or attempt == ATTEMPTS - 1:
                raise ApiError(f'HTTP {error.code} from {url}') from None
        except urllib.error.URLError:
            if attempt == ATTEMPTS - 1:
                raise
        sleep(PAUSE)


def latest(base=API_URL):
    """The newest issue from the public list: {'date', 'published', 'final', 'correction'}."""
    body = request_json(base + LATEST_PATH)
    reports = body.get('reports') or []
    if not reports:
        raise ApiError(f'the public list has no issue of report {SLUG_ID}')
    report = reports[0]
    return {'date': report['reportBeginDate'], 'published': report['publishedDate'],
            'final': report.get('final'), 'correction': report.get('correction')}


def month_ranges(first, last):
    """(first day, last day) of each calendar month from `first` to `last`, cut to these dates."""
    ranges = []
    start = first
    while start <= last:
        end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
        ranges.append((start, min(end, last)))
        start = end + datetime.timedelta(days=1)
    return ranges


def report_url(first, last, base=API_URL):
    """The URL of all sections of the issues with a begin date from `first` to `last`."""
    when = f'{first:%m/%d/%Y}:{last:%m/%d/%Y}'
    return base + REPORT_PATH + '?' + urllib.parse.urlencode(
        {'q': f'report_begin_date={when}', 'allSections': 'true'}, safe='=/:')


def sections(body):
    """The list of sections of a response: [{'reportSection', 'stats', 'results'}, ...].

    The API sends a list when a request asks for all sections and one object for one section.
    A section that has fewer rows than its total is cut off, and the script stops.
    """
    found = body if isinstance(body, list) else [body]
    for section in found:
        if not isinstance(section, dict) or not isinstance(section.get('results'), list):
            raise ApiError(f'a section has no list "results": {str(section)[:200]}')
        stats = section.get('stats') or {}
        total, returned = stats.get('totalRows'), stats.get('returnedRows')
        if isinstance(total, int) and isinstance(returned, int) and returned < total:
            raise ApiError(f'section {section.get("reportSection")!r}: the API sent {returned} of '
                           f'{total} rows. Ask for a shorter range of dates.')
    return found


def rows_of(found):
    """One dict for each result row, with the key 'section' first. Lists and objects become JSON."""
    rows = []
    for section in found:
        name = section.get('reportSection', '')
        for result in section['results']:
            row = {'section': name}
            for field, value in result.items():
                row[field] = json.dumps(value, sort_keys=True) if isinstance(value, (dict, list)) else value
            rows.append(row)
    return rows


def columns_of(rows):
    """All fields of `rows`, in the order of their first use."""
    seen = {}
    for row in rows:
        for field in row:
            seen.setdefault(field, None)
    return list(seen)


def write_csv(rows, path, columns=None):
    columns = columns or columns_of(rows)
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as out:
        writer = csv.DictWriter(out, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def number(value):
    """The float of a cell such as '2.23', '$2.23' or '1,250'. None for an empty or text cell."""
    if value is None:
        return None
    text = str(value).strip().replace('$', '').replace(',', '')
    try:
        return float(text)
    except ValueError:
        return None


def price_rows(rows, low_field, high_field):
    """The rows with a price, with the low, high and middle price in US dollars for each lb and kg.

    A row with only one of the two prices uses it for both. The prices are read as US dollars for
    each lb, the unit that the PDF of the report prints ("$2.23").
    The script stops when the rows do not have the two fields, and names the fields with "price".
    """
    columns = columns_of(rows)
    missing = [f for f in (low_field, high_field) if f not in columns]
    if missing:
        priced = [c for c in columns if 'price' in c.lower()] or ['(none)']
        raise ApiError(f'the rows have no field {", ".join(missing)}. Fields with "price": '
                       f'{", ".join(priced)}. Use --low and --high.')
    found = []
    for row in rows:
        low, high = number(row.get(low_field)), number(row.get(high_field))
        if low is None and high is None:
            continue
        low = high if low is None else low
        high = low if high is None else high
        middle = (low + high) / 2
        found.append(dict(row, usd_per_lb_low=round(low, 4), usd_per_lb_high=round(high, 4),
                          usd_per_lb_mid=round(middle, 4), usd_per_kg_mid=round(middle / KG_PER_LB, 4)))
    return found


def read_csv(path):
    with open(path, newline='', encoding='utf-8') as source:
        return list(csv.DictReader(source))


def parse_date(text):
    return datetime.date.fromisoformat(text)


def need_key():
    key = read_key()
    if not key:
        sys.exit(f'No API key. Set {KEY_VARIABLE}, or put the key on the first line of {KEY_FILE}.\n'
                 'Get a free key: log in at https://mymarketnews.ams.usda.gov, open your profile, "Show API key".')
    return key


def command_latest(args):
    issue = latest()
    print(f"report {SLUG_ID}: newest issue {issue['date']}, published {issue['published']}, "
          f"final {issue['final']}, correction {issue['correction']}")


def command_sections(args):
    key = need_key()
    date = parse_date(args.date) if args.date else parse_date(latest()['date'])
    found = sections(request_json(report_url(date, date), key))
    if args.raw:
        save_raw(args.raw, date, date, found)
    print(f'report {SLUG_ID}, issue {date}: {len(found)} sections')
    for section in found:
        fields = columns_of(section['results'])
        print(f"- {section.get('reportSection')!r}: {len(section['results'])} rows")
        print('  fields: ' + (', '.join(fields) or '(no rows)'))


def save_raw(folder, first, last, body):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f'{SLUG_ID}_{first:%Y%m%d}_{last:%Y%m%d}.json')
    with open(path, 'w', encoding='utf-8') as out:
        json.dump(body, out, indent=1, sort_keys=True)


def command_fetch(args):
    key = need_key()
    first, last = parse_date(args.first), parse_date(args.last)
    if first > last:
        sys.exit(f'--from {first} is after --to {last}')
    rows = []
    for start, end in month_ranges(first, last):
        found = sections(request_json(report_url(start, end), key))
        if args.raw:
            save_raw(args.raw, start, end, found)
        count = sum(len(s['results']) for s in found)
        print(f'{start:%Y-%m}: {len(found)} sections, {count} rows')
        rows += rows_of(found)
    if not rows:
        sys.exit(f'The API has no rows of report {SLUG_ID} from {first} to {last}.')
    write_csv(rows, args.out)
    print(f'wrote {args.out}: {len(rows)} rows, {len(columns_of(rows))} columns')


def command_prices(args):
    rows = read_csv(args.rows)
    found = price_rows(rows, args.low, args.high)
    if not found:
        sys.exit(f'{args.rows} has no row with a price in {args.low} or {args.high}.')
    write_csv(found, args.out)
    by_date = {}
    for row in found:
        by_date.setdefault(row.get(args.date_field, ''), []).append(row['usd_per_lb_mid'])
    print(f'wrote {args.out}: {len(found)} price rows')
    for date in sorted(by_date):
        values = by_date[date]
        print(f'{date or "(no date)"}: {len(values)} prices, median {statistics.median(values):.2f} '
              f'USD per lb, range {min(values):.2f} to {max(values):.2f}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)

    commands.add_parser('latest', help='the newest issue, from the public list (no key)')

    p = commands.add_parser('sections', help='the sections and fields of one issue (key)')
    p.add_argument('--date', help='the report date YYYY-MM-DD (default: the newest issue)')
    p.add_argument('--raw', help='directory for the JSON of the response')

    p = commands.add_parser('fetch', help='all rows of the issues in a range of dates into a CSV file (key)')
    p.add_argument('--from', dest='first', default=FIRST_DATE.isoformat(), help='first date YYYY-MM-DD')
    p.add_argument('--to', dest='last', default=datetime.date.today().isoformat(), help='last date YYYY-MM-DD')
    p.add_argument('--out', default='ams_honey_rows.csv')
    p.add_argument('--raw', help='directory for the JSON of each response')

    p = commands.add_parser('prices', help='the price rows of a CSV file of `fetch`, in US dollars (no key)')
    p.add_argument('--rows', default='ams_honey_rows.csv')
    p.add_argument('--out', default='ams_honey_prices.csv')
    unverified = ' (default not yet seen in a real response of report 2901; run `sections` first)'
    p.add_argument('--low', default='low_price', help='field of the low price' + unverified)
    p.add_argument('--high', default='high_price', help='field of the high price' + unverified)
    p.add_argument('--date-field', default='report_date', help='field of the date for the summary' + unverified)

    args = parser.parse_args(argv)
    handler = {'latest': command_latest, 'sections': command_sections,
               'fetch': command_fetch, 'prices': command_prices}[args.command]
    try:
        handler(args)
    except ApiError as error:
        sys.exit(f'error: {error}')


if __name__ == '__main__':
    main()
