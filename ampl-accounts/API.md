# AMPL Accounts local backend

This is a synthetic pilot. All classifications, workflow steps, filing fields and deadlines require business approval. No cloud resources were provisioned. The Accounts Flask application owns a dedicated private SQLite file. It uses no BENPOS or Compliance database, identity cookie or document store. All grants are specific to this Accounts application. SQLite relies on application checks and local filesystem access. Anyone with access to the database files can bypass application checks. This is unsuitable for live departmental data.

## Start from PowerShell

```powershell
Set-Location "D:\AMPL ACCOUNT"
python -m pip install -r requirements.txt
python -u launch.py
```

Open http://127.0.0.1:5189/ and use a generated local profile from the ignored private directory. Choose Bank MIS. The original Import Centre and published ledger are separate provisional workflows. Use Bank MIS for statement evidence, review, reconciliation and verified reports. Its summary replaces the cash portion of the Revenue and Expenses cards when bank records exist. The invoice estimate and legacy ledger are labelled separately. They do not establish a validated accounting profit.

Startup installs the legacy base migrations and then applies each named extension once in a transaction via accounts_migrations. Version numbers 003, 004, 006, 007, 008 and 009 are used. The seven register APIs reuse existing tables. No 005 file is needed. Existing accounts and their records are retained. Do not use the local launcher against production.

```powershell
python seed_demo.py
python seed_demo.py --serve
```

The first command creates and destroys a test database with four synthetic entities and twelve wallets. The second keeps a disposable copy open at port 5190 until exit. No real account aliases or statements are seeded. Local secrets are generated on startup unless ACCOUNTS_SESSION_KEY is set in the process environment. Do not commit the private folder or an environment file. Reserved cloud settings are inactive.

For the regression suite, install Playwright and use a machine with Chrome. Tests create temporary databases. They include in-browser statement verification, permission revocation, monthly payroll exceptions and export checks.

```powershell
python -m pip install playwright
python -m unittest discover -v
python openapi_spec.py
```

## Access

Use the normal POST /login form and a session cookie. GET /api/session returns user, grants and csrf. Send X-CSRF-Token on every write, including multipart uploads. All business endpoints require a single e query parameter for a granted entity. Monetary inputs use decimal strings in INR. All MIS JSON monetary outputs and MIS export money columns use integer paise. Prevent spreadsheet conversions of account suffixes by storing those fields as text.

- Mira can enter records for the first demo entity. Dev can review. Aisha can also export, lock periods and publish. The creator cannot approve their own account, rule or statement.
- Sam has explicit consolidated summary access for granted entities. Sam cannot read transaction detail or download evidence. Alex has technical administration identity only. Grant both module 0 read and the specific module action before giving any additional access. Summary and consolidation are separate permissions.
- An invalid request returns HTTP 400 or 422. A missing login returns 401, denied access returns 403, missing or foreign records return 404 or 403, and stale versions, duplicates and locked periods return 409. Error responses include a message or a list of row validation errors. Writes roll back together on errors.

[OpenAPI inventory](openapi.json) covers the registered paths and verbs. It documents transport and authentication at route level. Consult the field contracts for validation details.

1. [Account, rule, payroll and review fields](RULES.md)
2. [Statement import, validation, corrections and mocked Zoho reader](BANK.md)
3. [Seven register APIs and evidence](MODULES.md)

## Reporting

All remaining routes use /api/mis. Example requests

```http
GET /api/mis/summary?e=Atlas+Demo&fy=2025&quarter=1
GET /api/mis/summary?e=All&month=2025-04
GET /api/mis/transactions?e=Atlas+Demo&month=2025-04&category=expense&state=ready&page=1&limit=50
GET /api/mis/export/xlsx?e=Atlas+Demo&fy=2025&quarter=1
```

The year is the April start year. Q1 is April through June. Month is YYYY-MM. Use either month or quarter. Additional filters include account_id, entity, category, subcategory and purpose. Apply matching dimensions to transactions to drill into a summary. The transaction response includes rows, total, page and limit. Allowed states are pending, ready and all. Limit is 1–200. The dashboard shows the first 100 entries and first 50 open reviews. The API supports further pages. Group requests require consolidation in every included entity, and detail also requires read access in each. No group exports or group publication are enabled.

Selected fields from a synthetic summary

```json
{"unit":"INR paise","totals":{"rows":3,"pending":0,"cash_in":1010,"cash_out":209,"transfer_out":100,"net_cash":801},"accounting_profit":null,"accuracy":null,"automation_coverage":{"numerator":3,"denominator":3}}
```

Previous is the preceding equal-length period. Breakdown groups cash movements by fiscal year, quarter, month, entity, account, category, subcategory and purpose. Only verified and classified rows contribute. Void rows are counted separately. Approved transfer legs are reported separately and excluded from operating totals even when only one side is visible. There is no automatic inference of a counterparty or transfer pairing. Account balances show the last verified balance before the end of the period including transfers. Known balance omits accounts without evidence. Check missing_balances and individual as_of dates before interpreting it. A zero cash movement does not establish a zero bank balance.

POST /periods with the owner lock grant accepts the following body. Use reopen with a reason for a controlled correction.

```json
{"action":"lock","month":"2025-04","reason":"Completed independent month review"}
```

POST /snapshots takes {"fy":2025,"quarter":1} and returns {"id":1,"version":1}. All three months must have ended and be locked. A checker other than the statement makers publishes. Empty periods, unresolved rows and known reference differences block publication. GET /snapshots lists the latest 100 revisions. GET /snapshots/1 retrieves the immutable payload. GET /snapshots/1/export/csv or /xlsx downloads that revision. Live exports use revision live and require a clear unfiltered period. Published records retain the original timestamp and data after subsequent corrections.

## Reference check

POST /references accepts a checker-supplied approved quarterly reference with amounts in paise. Map the approved file to batch and source row first. The original spreadsheet format has not been supplied. Example for a one-row period

```json
{"fy":2025,"quarter":1,"evidence":"Synthetic check 1","rows":[{"batch_id":1,"source_row":2,"debit":0,"credit":1010,"category":"income","subcategory":"sample","purpose":"testing","cleaned":"sample sale"}]}
```

The response includes matched, population, actual and expected debit and credit totals, and issues listing missing, unresolved or differing rows. Use matched divided by population only for an approved reference. Automated coverage is a different measure. Every comparison is retained. The newest reference per quarter is rechecked on export and publication. No real reference has been loaded. The application cannot establish completeness of statements that were never supplied.

## Before private Azure use

Confirm organizational boundaries, authorized identities, workflows, historical aliases, payroll evidence, account mappings, actual narration export, Zoho access, trusted opening balances and approved reference totals. Plan private identity, secret storage, tenant isolation, database-level permissions, document scanning, backup recovery, logging and independent security review. Each Accounts workspace ID maps to one company, department and vertical in accounts_wall. Use distinct IDs for separate walls in the same company. The request-scoped grants view intersects accounts_access with module grants on every request. New workspaces and users have no implicit rights. Only built-in local profiles and demo entities are bootstrapped. No per-document ACL within a workspace is provided. The demo never sends email, executes payments or files returns.

