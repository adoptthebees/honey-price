# Honey sources

## Purpose

This document is the specification of the script `scripts/sources.py` and the workflow `.github/workflows/update-sources.yml`. The script downloads honey data from the API of each source. It writes one CSV file for each source in the directory `data/sources`. The page does not use these files.

## Sources

The HS code of natural honey is 0409. The HS code with 6 digits is 040900.

| Name | Source | Data | Key |
| --- | --- | --- | --- |
| `comtrade` | UN Comtrade, public API | Import and export of each country, each year from 2010, with the World as partner | No |
| `eurostat_comext` | Eurostat Comext, dataset `DS-045409` | Import and export of the EU for each partner country, each month from 3 years before this year | No |
| `eurostat_honey_price` | Eurostat, dataset `apri_ap_anouta`, product `12920000` | The producer price of honey for each EU country, each year from 2000 | No |
| `ibge_sidra` | IBGE SIDRA, table 74 | Production and value of honey in Brazil and in each state, each year from 1974 | No |
| `statcan` | Statistics Canada, table 32-10-0353-01 | Beekeepers, colonies, yield, production and value in Canada and in each province, each year from 1924 | No |
| `federal_register` | Federal Register API | The notices of the trade remedy cases on honey | No |
| `usitc_hts` | USITC HTS API | The US tariff lines of the heading 0409 | No |
| `census_trade` | US Census API, trade with other countries | US import and export for each country, each month from 3 years before this year | `CENSUS_API_KEY` |
| `ams_mars` | USDA AMS MyMarketNews API, report 2901 | All the rows of the "National Honey Report" from 1 January of last year | `MARS_API_KEY` |
| `ams_report` | USDA AMS "National Honey Report", PDF files | The prices of honey in large quantities for each issue from December 2018: by US state, from Canada, and for each origin of the importers | No |

The file `AMS_API.md` gives the source `ams_mars` and its key. The section "PDF files of AMS" gives the source `ams_report`.

## License

Some sources are local only. The script starts a local source only when the option `--only` has its name. The file `.gitignore` keeps the file of a local source out of the repository. Do not put this file in the repository.

| Name | License | Result |
| --- | --- | --- |
| `comtrade` | The policy at `https://uncomtrade.org/docs/policy-on-use-and-re-dissemination` does not let the repository publish the data. | Local only |
| `ibge_sidra` | The script cannot read the terms of IBGE for the use of the data again. The site of IBGE stops the script. | Local only until a person reads the terms |
| `eurostat_comext`, `eurostat_honey_price` | The notice at `https://ec.europa.eu/eurostat/help/copyright-notice` lets each person use the data again. Give Eurostat as the source. Tell the reader about each change of the data. | Published |
| `statcan` | The "Statistics Canada Open Licence" at `https://www.statcan.gc.ca/en/terms-conditions/open-licence` lets each person publish the data. Add the notice "Adapted from Statistics Canada". | Published |
| `federal_register`, `usitc_hts`, `census_trade`, `ams_mars`, `ams_report` | The data of these US sources are in the public domain. | Published |

The script writes the notice of each published source in `status.json`. The notice gives the source, the date, the changes and the address of the license.

## Files

The script writes these files:

- `data/sources/<name>.csv` for each source that gives rows.
- `data/sources/status.json` with an entry for each source.

The entry of a source has these keys:

| Key | Value |
| --- | --- |
| `checked` | The date of the last start of the source |
| `updated` | The date of the last good file of the source |
| `result` | `ok`, `no key` or `error` |
| `rows` | The number of rows of the file, or null |
| `message` | The error, or the name of the variable of the key |
| `notice` | The notice that the license of the source tells you to add |

A source that does not start keeps its entry.

## Units

| Name | Values |
| --- | --- |
| `comtrade` | `net_weight_kg` in kg, `value_usd` in US dollars, `usd_per_kg` |
| `eurostat_comext` | `value_eur` in euros, `quantity_kg` in kg, `eur_per_kg` |
| `eurostat_honey_price` | `eur_per_100kg` and `eur_per_kg` in euros. The column `status` has the flag of Eurostat. |
| `ibge_sidra` | `production_kg` in kg, `value_brl` in reais, `brl_per_kg` |
| `statcan` | `value` in the unit of the column `unit`. The script multiplies the value by the scale of the table, for example 1,000. |
| `census_trade` | `value_usd` in US dollars, `quantity` in the unit of the column `unit`, `usd_per_unit` |
| `ams_report` | `usd_per_lb_low` and `usd_per_lb_high` in US dollars for each lb |

The value of IBGE before 1994 has a different currency. The script does not keep this value. It keeps the production of all years.

A price for each kg is the value divided by the quantity. When the quantity is zero or not there, the price is empty.

## PDF files of AMS

The source `ams_report` reads the "National Honey Report" without a key. It gets the list of the issues from the archive of ESMIS at `https://esmis.nal.usda.gov/publication/national-honey-report`. The archive has the issues from December 2018. The script also downloads the last issue from `https://www.ams.usda.gov/mnreports/fvmhoney.pdf`. The script `scripts/ams_pdf.py` reads the price tables of each PDF file. It uses the program `pdftotext`.

The file has one row for each price. The column `section` has one of these values:

| Value | Table of the report |
| --- | --- |
| `domestic` | The prices of honey from beekeepers in each US state |
| `canada` | The prices of honey from beekeepers in Canada |
| `importer` | The prices of honey that importers get from each country |

The other columns are `issue_date`, `market_month`, `location`, `floral_source` and `color`. A price range gives a low price and a high price. One price gives the same low price and high price.

The format of the report changed many times. Up to 2024, many issues have 2 columns on page 1. The script finds the columns from the position of each word. It corrects the incorrect names of states and colors that it knows. An issue with no deal has no rows.

Each start keeps the rows of the previous file. It downloads only the issues that the file does not have. The script does not read a file of ESMIS that is not a honey report. The archive has 2 such files. The script also does not keep an issue that it cannot read. The message of the source gives the date of this issue.

When the script cannot read the last issue, the source stops with an error. Then the format is new, and a person must change the script.

The archive of ESMIS does not have the issues after 30 September 2025. A copy of each issue since then is on the news store of Barchart. The name of the file gives the day of publication of the issue. The day is the last day of the month that is not a Saturday or a Sunday. For example, the file `20251031-fvmhoney.pdf` has the issue of October 2025.

The server gives the status 403 for a day without an issue. The script does not read such a day and continues.

## Keys

Put each key in a secret of the repository with the name of its variable. On your computer, put the key in the variable. A source without its key does not start. Its result is `no key`. This is not an error.

The script does not write a key in a file. It replaces the key with `***` in each message.

To get a key of the US Census, use the page `https://api.census.gov/data/key_signup.html`. The US Census sends the key in an email.

## Errors

A source stops with an error in these conditions:

- The API gives an error status after 4 tries. The script tries again only after the status 429 or 5xx, or after a network error.
- The response is not JSON, or does not have the necessary parts.
- The source gives no rows.
- UN Comtrade gives 500 rows for one request. This is the limit of the public API. Thus the API can have more rows than it sends.
- IBGE gives the production in a unit that is not kilograms.

A source with an error keeps its previous file. The other sources continue. At the end, the script gives the exit code 1.

## Workflow

The workflow "Update sources" starts each Monday at 07:17 UTC. A person can also start it. The input `only` gives the names of the sources to start.

The workflow has these steps:

1. Get the repository.
2. Do the tests of `scripts/test_sources.py` and `scripts/test_ams_api.py`.
3. Start the script.
4. Add the directory `data/sources`. When a file is different, save the change in the repository. Then send it to the branch.
5. When a source has an error, write the error and stop with a failure.

The message of the change is "Update the honey source files" when a CSV file is different. It is "Record the source status" when only `status.json` is different.

The workflow has the permission `contents: write`.

## Start the script

To start all sources that are not local only, use `python3 scripts/sources.py`. To start some sources, use the option `--only`, for example `--only comtrade,statcan`.

## Tests

The tests are in `scripts/test_sources.py`. They do not send a request to an API. To do the tests, use `python3 -m unittest discover -s scripts -p test_sources.py`.

## Limits

- The sources `census_trade` and `ams_mars` have no test with the API of the source. A key is necessary for this test.
- The public API of UN Comtrade has a limit of 500 rows for each request.
- The Eurostat file has groups of countries as partners, for example the countries that are not in the EU.
- The source `comtrade` is local only. The section "License" gives the rule.
