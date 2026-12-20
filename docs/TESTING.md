# Test record | 20 December 2026 | v0.4

The original 18 December prototype was tested on a fictional 144-order fixture. The 19 December milestone uses the supplied full Olist CSV archive. This repository excludes the database, raw data, logs, accounts and credentials.

## Comparison and provider checks

On 20 December, the two-year revenue changes for all 27 Brazilian state codes matched separate pandas aggregations from the supplied CSV files. Run python -m evaluation.compare_check followed by the path to the extracted Olist CSV folder. The Chromium check also opened a two-year comparison and checked that the arithmetic verification appeared in the interface.

The public OpenRouter catalog was reachable. An unauthenticated completion request returned HTTP 401. Mock tests exercised successful matching, HTTP 401, 429 and 503, malformed SQL, bounded corrections, fallback, missing credentials and the local cap. No authenticated live model result was obtained. Test_OpenRouter.bat is intended to run locally with a private key. Windows execution is unverified.

## Real data quality

| Field | Count |
|---|---:|
| Orders | 99,441 |
| Order items | 112,650 |
| Distinct people | 96,096 |
| Delivered orders | 96,478 |
| Payment rows | 103,886 |
| Review rows | 99,224 |
| Orders missing payment records | 1 |
| Orders missing review scores | 768 |
| Delivered orders missing delivery timestamp | 8 |
| Item rows without a category | 1,603 |

Purchase dates span September 4, 2016 to October 17, 2018. September and October 2018 are unusually sparse (16 and 4 orders respectively). The application warns of sparse months with fewer than 100 orders in the underlying source. That threshold is a heuristic, and no claim of full calendar coverage is made. The original CSVs were preserved. The raw review comments were never imported.

Revenue is BRL 13,221,498.11 from product prices on delivered orders. Payments total BRL 16,008,872.12 across all statuses. These are different definitions.

The full input ZIP was also imported into a fresh SQLite database, and PRAGMA quick_check returned ok.

## Validation

- Full Olist imported into SQLite and PostgreSQL 16.2; both report the same snapshot fingerprint.
- 50 real-data development regression questions compare every returned group's metric value against independent pandas aggregation from the source CSVs. The set consists of 46 supported analysis questions and 4 expected abstentions. See evaluation/real_results.json for exact values, source hashes, pass flags and timings. This is not a held-out model benchmark.
- 52 automated tests pass, including 9 SQL policy reject cases, 9 injected result corruptions, account report isolation, rate limits, privacy-filter mocks, state and relative-date resolution, ZIP handling and atomic import rollback. All 9 injected corruptions returned UNVERIFIED with no facts.
- 8 representative queries passed on the real PostgreSQL snapshot. An incorrect reader password, raw order table read, UPDATE and CREATE TABLE were rejected. A disposable test cluster was used with SCRAM authentication for the reader.
- Nine additional comparisons in evaluation/derived_results.json check delivery rate, cancellation rate and average delivered item price across all dates, 2017 and 2018. The reference calculations use the raw CSVs through pandas.
- The Chromium smoke test covers registration, the overview, delivery rate by state, SQL inspection, PDF, CSV and Markdown downloads, dark mode, a 390 px viewport and the evaluation page.
- The real-data regression and PostgreSQL results are from 19 December. The Python test suite and derived measures were checked again on 20 December. Windows launch and live OpenRouter calls remain untested.

## Reproduce the checks

From the project directory in an activated environment with requirements.txt installed, run the following. The last two commands require the original extracted Olist CSV directory. They regenerate the recorded results. Import the matching database first using python -m database.dataset as described in [README.md](../README.md).

```powershell
python -m pytest -q
python -m evaluation.real_evaluation "C:\Data\olist"
python -m evaluation.derived_check "C:\Data\olist"
```

For the browser check, start python run.py in a disposable copy. In another terminal change into frontend, run npm ci and then npm test on Linux. The check creates a temporary test login in that copy and writes screenshots in private/browser.

## Scope

The 50 development cases and nine derived comparisons cover supported questions and expected refusals. They cannot estimate accuracy on unseen questions. The local planner uses rules. Optional model proposals are limited to approved forms. Independent held-out questions and repeated comparisons across V3 configurations are still needed. The local demo uses a shared dataset and does not provide organization-level access policies or an unrestricted SQL assistant.
