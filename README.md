# Lume Analyst

Lume is a local web app for asking questions about e-commerce orders. It turns a question into a read-only SQL query, checks the result against individual records, and shows the numbers alongside the SQL that produced them.

![Lume dashboard showing 144 sample orders, 103 customers and monthly product revenue](docs/images/dashboard.png)

[Run locally](#run-locally) · [Explore the screenshots](#screenshots) · [See the workflow](#how-an-answer-is-checked) · [Review the tests](#evaluation)

A query can run successfully and still answer the wrong question. For example, joining an order's payments to its three items can count the same payment three times. Lume keeps order and item metrics separate and checks the totals before reporting them.

The React interface calls a FastAPI backend. LangGraph coordinates the analysis, SQLGlot checks SQL structure, and SQLite stores the local sample. PostgreSQL and OpenRouter are optional.

**Try it with two questions.** The included 144-order sample gives the following results, with no API key required.

| Ask in the same conversation | Expected result on the synthetic data |
|---|---|
| Revenue in 2017 | BRL 14,923.15 |
| Compare with 2018 | Revenue increased by BRL 1,452.96, or 9.74% |

Open **Chart** to compare the years, **Evidence** to see the contributing observations, and **SQL & checks** to inspect both queries. Verified reports can be downloaded as PDF, CSV or Markdown.

## Run locally

Use Python 3.12. The React build is included. The first installation needs internet access for Python packages.

**Windows** — Open the project folder and double-click [Start.bat](Start.bat). For manual setup, run these commands in PowerShell from the project root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

**Linux** — Run these commands from the project root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501), choose **First visit? Create account**, and enter a local username and a password of at least 10 characters. Keep the terminal open while using the app. Press Ctrl+C to stop it.

The default SQLite database lives in `private/demo.db`. On first launch, Lume generates fictional orders unless it finds an Olist archive. The [Olist setup](#use-the-olist-dataset) below explains how to switch datasets.

## Questions to try

| Question | What to look for |
|---|---|
| Top 5 categories by revenue | Ranked product categories based on delivered items |
| What about 2017? | The previous ranking and metric carry over to the new year |
| Delivery rate in SP vs RJ | The difference in percentage points between two Brazilian states |
| Compare revenue by state in 2017 vs 2018 | The largest absolute change and the figures behind it |
| Orders by month from 2017 to 2018 | January paired with January, February with February, and so on |
| Profit in 2018 | A refusal because the dataset lacks costs |

Each question supports one measure and an optional grouping. For comparisons, choose two years or two Brazilian state codes. The first side is the baseline. Follow-ups use the second side. Groups missing a value on either side remain visible in the evidence but receive no calculated change.

### How to read the numbers

- **Revenue** sums delivered product prices and excludes freight. **Payments** include recorded payments across all order statuses. These totals can differ even when both queries are correct.
- **Delivery and cancellation rates** divide the matching order count by all orders in the group. A change from 80% to 85% is five percentage points.
- **Customers** counts distinct people. Evidence counts can be higher because one person can place several orders.
- **Dates** refer to purchases. Relative periods use the latest purchase in the database. In the recorded Olist snapshot, September 2018 has just 16 orders. Lume flags months below 100 orders as potentially incomplete.

The [metric definitions](agents/metrics.json) list the source, aggregation, unit and delivery filter for each measure.

## Screenshots

These views come from a Chromium session using the synthetic sample and a temporary demo account. The numbers will change if you import Olist.

<details>
<summary>Category analysis · Top 5 categories by revenue</summary>

Books lead the sample with BRL 6,552.31 in delivered product revenue. Open the Evidence tab in the app to see how many item records contributed to each bar.

![Ranked product revenue by category in the 144-order sample](docs/images/analysis.png)

</details>

<details>
<summary>Yearly comparison · Revenue by state in 2017 and 2018</summary>

The table shows both years, the absolute change in BRL and the change relative to 2017. The chart below it shows the underlying values.

![State revenue comparison showing the largest absolute change in PR](docs/images/comparison.png)

</details>

<details>
<summary>Dark mode · SQL and verification checks</summary>

The same comparison uses two parameterized queries. Look for the two RECONCILED checks and the final DELTA_CHECKED result.

![Dark mode showing both SQL templates and the recorded comparison checks](docs/images/dark-mode.png)

</details>

<details>
<summary>Mobile dashboard · 390-pixel viewport</summary>

<img src="docs/images/mobile.png" alt="Lume on a narrow screen with four summary cards and the monthly revenue chart" width="340">

</details>

## How an answer is checked

[LangGraph coordinates five stages](agents/engine.py). Each stage has a specific job. The default workflow runs locally using Python rules, SQL templates and arithmetic checks.

![React sends a question to FastAPI. LangGraph coordinates the five stages with optional OpenRouter proposals and read-only database access.](docs/images/architecture.svg)

| Stage | Responsibility |
|---|---|
| Planner | Resolve the metric, filters and grouping, using conversation context for follow-ups. Ask for clarification when the request is ambiguous. |
| SQL agent | Compile a parameterized query, check it against the approved template and execute it on a read-only connection. |
| Analyst | Convert stored amounts into display units, round values and order groups. |
| Critic | Read the underlying rows and independently recompute each group in Python. Check group labels, values and observation counts. |
| Reporter | Return verified facts with their dates, units, source and coverage warnings. Withhold figures if verification failed. |

### SQL verification and retries

![Validation stops an unapproved query. A matching result goes to the reporter. A mismatch triggers one retry and the figures stay withheld.](docs/images/verification.svg)

The critic can catch a missing SQL filter. It can still miss a misunderstood date range because both paths use the same date bounds. If the results disagree, Lume retries once and retains the initial failure. That request returns `UNVERIFIED` even if the retry succeeds.

For a [comparison](agents/comparison.py), both queries run in one read transaction with a shared deadline. Both must pass verification before Lume calculates changes from the displayed values.

## Evaluation

| Check | Recorded result | Evidence |
|---|---:|---|
| Automated Python tests | 52 passed | [Test suite](tests/test_analyst.py) |
| Synthetic development questions | 25/25 | [Sample results](evaluation/dev_results.json) |
| Olist development questions | 50/50 | [Per-question results](evaluation/real_results.json) |
| Derived metric checks | 9/9 | [Reference values](evaluation/derived_results.json) |
| State-level revenue changes | 27/27 | [CSV comparison script](evaluation/compare_check.py) |

The Olist run covered 99,441 orders. It included 46 supported questions checked against pandas calculations and four cases where the expected response was to decline or clarify. These are fixed development cases. **Accuracy on unseen questions remains unmeasured.**

The browser checks covered registration, comparisons, SQL inspection, downloads, dark mode and a 390-pixel viewport in Chromium on Linux. Windows launch and authenticated OpenRouter inference remain unverified. The [test record](docs/TESTING.md) includes data quality findings, PostgreSQL checks and reproduction instructions.

## Use the Olist dataset

Download the [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) under its terms. For a fresh checkout, place the ZIP beside `run.py` as `olist.zip` before first launch.

If a database already exists, stop the server and back up `private/demo.db`. Activate the project environment and run the following command with your archive path. A successful import replaces the SQLite database. Restart Lume to load it.

```powershell
python -m database.dataset "C:\Data\olist.zip"
```

The [importer](database/dataset.py) also reads an extracted Olist folder. It uses seven CSV files, skips sellers and geolocation, and leaves out review comments. Other database schemas require changes to the importer and metric definitions.

### Optional PostgreSQL setup

Use a fresh, dedicated local database in a cluster without an existing `analyst_reader` role. The importer creates that role and revokes public schema creation from `PUBLIC` in the selected database.

```powershell
python -m database.dataset "C:\Data\olist.zip" --postgres
```

Enter the administrator connection string at the hidden prompt. Save the generated reader password privately. Copy [.env.example](.env.example) to `.env` and set `READER_DSN` to the reader connection string. Run `python -m database.pgcheck` before restarting. Leave `READER_DSN` empty to use SQLite.

## Optional OpenRouter integration

After installing dependencies, stop the running server. On Windows, open [Test_OpenRouter.bat](Test_OpenRouter.bat). In an activated environment, you can also run the diagnostic directly.

```bash
python -m services.router_check --start
```

Enter an [OpenRouter key](https://openrouter.ai/keys) at the hidden prompt. The prompt keeps the key in memory for this session. To reuse a key, set `OPENROUTER_API_KEY` in your local `.env` file. Omit `--start` to run only the diagnostic.

The diagnostic checks a plan and a derived SQL expression. It stops if the plan fails. The app requests `openrouter/free` and caps attempts at 20 per local day across sessions, including retries and diagnostics.

Planning prompts use selected vocabulary and approved year or ranking choices. For derived measures, the model receives a SQL template with placeholders. SQL prompts omit bound filter values. Neither prompt includes raw question text or result rows. A proposed expression must match the expected SQL syntax tree. The database executes the local template. If the provider is unavailable, local analysis remains available.

## Development

Run these commands from the project root with the Python environment active.

```bash
python -m pytest -q
python -m evaluation.evaluate
```

The second command regenerates the synthetic development results. To rebuild the interface after editing [React](frontend/main.jsx) or [CSS](frontend/public/style.css), install Node.js and run the following commands.

```bash
cd frontend
npm ci
npm run build
```

Run `npm test` from `frontend` on Linux with the server running in a disposable checkout. The browser test creates a local account and writes screenshots under `private/browser/`. See [third-party notices](docs/THIRD_PARTY.txt) for bundled licenses.

## Limits and next steps

Lume is a single-machine demo. Every local account can see the same commerce data. Reports and cached answers belong to each session. Keep the server on loopback and keep `.env`, `private/` and raw data out of Git.

The next evaluation should use independently written questions, including ambiguous follow-ups and incomplete periods. A separate date-range check would help catch errors shared by the SQL and Python paths. Broader schema support and causal analysis remain outside the current build.
