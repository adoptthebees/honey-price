# AMS API

## Purpose

This document is the specification of the script `scripts/ams_api.py`. The script reads the "National Honey Report" of AMS from the MyMarketNews API. AMS is a part of the USDA. The report gives the prices of honey in large quantities in the United States each month.

## Source

| Item | Value |
| --- | --- |
| Report | "National Honey Report", number 2901, name `FVMHONEY` |
| API | `https://marsapi.ams.usda.gov/services` |
| Rows of the report | `/v1.2/reports/2901` with the query `report_begin_date` and `allSections=true` |
| Last issue | `/v3.1/public/listPublishedReport/2901?format=json` |
| PDF files | `https://mymarketnews.ams.usda.gov/filerepo/reports?field_slug_id_value=2901` |

An issue is the report of one date. The data of USDA are in the public domain.

## Key

A key is not necessary for the endpoint of the last issue. A key is necessary for all other endpoints. Without a key, the API gives the status 403. With an incorrect key, it gives the status 401.

To get a key, do these steps:

1. Open `https://mymarketnews.ams.usda.gov`.
2. Select "Login".
3. Use your USDA eAuthentication account. If you do not have an account, make one.
4. Select your name.
5. Select "Show API key".

Put the key in the variable `MARS_API_KEY`. You can also put it on the first line of the file `~/.config/honey-price/mars_api_key`. The script reads the variable first. The script sends the key only to the API. It does not write the key in a file or in a message. Do not put the key in the repository.

## Commands

| Command | Key | Result |
| --- | --- | --- |
| `latest` | No | The date of the last issue |
| `sections` | Yes | The sections and the fields of one issue. The option `--date` sets the date. |
| `fetch` | Yes | A CSV file with all the rows of each issue. The options `--from` and `--to` set the dates. |
| `prices` | No | A CSV file with the rows that have a price, and a summary for each date |

The command `fetch` sends one request for each month. It writes the file `ams_honey_rows.csv`. The first column has the name of the section. The other columns have the fields of the API. The option `--raw` keeps the JSON of each response in a directory.

The command `prices` reads the file of `fetch` and writes the file `ams_honey_prices.csv`. It adds the low, the high and the middle price in US dollars for each lb. It also adds the middle price in US dollars for each kg. It uses 1 lb = 0.45359237 kg. A row with one price uses that price for the low price and the high price. A row with no price is not in the file.

## Fields of the price

The script cannot know the fields of the report before the first request with a key. The command `prices` uses the fields `low_price` and `high_price` when you do not give other fields. Start the command `sections` first to see the names of the fields of this report. Use the options `--low` and `--high` when the names are different.

## Errors

The script stops with the exit code 1 in these conditions:

- There is no key, and the command must have a key.
- The API gives the status 401 or 403. The script does not try the request again.
- A section has less rows than its total. Then use a shorter range of dates.
- A section has no list of rows.
- The rows do not have the fields of the price. The message gives the fields that have the word "price".

The script tries a request again after the status 429 or 5xx, or after a network error. It tries each request 4 times, with 5 seconds between 2 tries.

## Limits

- The API can have no rows for some previous issues. Use the PDF files for these issues.
- The report frequently has no price for a state or a month. The text of the report then has the words "no sales reported" or "too few prices".
- The page does not use these data. The file `2026_10_12_US_PANELS_DESIGN.md` gives the plan for the panel of AMS on the page.

## Tests

The tests are in `scripts/test_ams_api.py`. They use a local server and do not send a request to the API. To do the tests, use `python3 -m unittest discover -s scripts -p test_ams_api.py`.
