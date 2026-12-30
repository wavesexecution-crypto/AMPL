# MIS accounts, classifications and reviews

Local synthetic implementation. All paths below are relative to `/api/mis`. Supply an authenticated Accounts session, `?e=Atlas+Demo` (replace with a granted entity), and on every write the `X-CSRF-Token` header from `GET /api/session`. Actions without parameters use JSON `{}`. ID values in examples stand for IDs actually returned by this API. Collection reads return `{"items":[...]}` and take `limit` (1–200, default 50) and `offset` (default 0).

## Account mapping

`POST /accounts` creates an inactive account and returns HTTP 201 with `{"id":1}`. Sample body

```json
{"provider":"Demo provider","suffix":"0012","name":"Test current","legacy":"Test former","ledger":"Demo settlement ledger","currency":"INR"}
```

Only INR is enabled. Use the exact four-character suffix as text. Within each entity, a provider and suffix can identify only one account. Account names and optional legacy names cannot overlap. A different approver uses `POST /accounts/1/approve` to activate. Subsequent actions are `deactivate` and `activate`. List via `GET /accounts`. Use the returned internal ID in imports. Source names remain in raw evidence. There are no guessed company mappings. Aisha must supply the authoritative account list and approved legacy aliases.

## Narration rules

No Narration Custom Names application or sample export was found in this workspace. This adapter defines a provisional exchange layout. Check it against an anonymized export before onboarding. No imported rule goes live without approval.

`POST /rules/import` accepts a multipart file named `file` with UTF-8 CSV headers or a JSON file containing an array or rules object. Alternatively send an application/json object directly

```json
{"rules":[{"original_narration":"TEST OFFICE RENT","custom_name":"Rent","category":"expense","subcategory":"Office","purpose":"Workspace","direction":"debit","priority":10,"match":"exact","account_id":1}]}
```

CSV uses the same keys. Aliases `original_narration` or `narration` and `custom_name` map to `pattern` and `cleaned`. Response HTTP 201 with `{"ids":[1]}`. Up to 1,000 drafts per import, atomic rejection for invalid rows. For individual `POST /rules` and `POST /rules/1/revise`, use the canonical fields without a rules wrapper. A revision is a full new draft. `GET /rules` includes old versions. Approval through `POST /rules/1/approve` activates and supersedes any previous version. Use `deactivate` or `activate` for a temporary change. Only independent checkers can change approval state.

Required fields are pattern, cleaned, category, subcategory, purpose and direction. Category must be income, expense, loan, void, transfer or other. Direction must be debit or credit. Optional account_id limits the rule to one account. Optional match is exact (default), prefix or contains, with literal text after NFKC, case folding and whitespace normalization. Priority ranges from 0 to 10000, highest first. Top ties and conflicting results require review. Optional employee is a stable employee key scoped to the legal entity. Never use a name as proof of salary.

## Payroll and corrections

`POST /payroll` takes `{"month":"2026-04","employee":"DEMO-1","expected":"125.50","evidence":"Approved test register line 3"}`. Amounts are decimal strings in INR. `GET /payroll` returns minor units. `POST /payroll/1/approve` selects that version for the month, retires the prior version and rechecks previously automated payroll decisions for that employee and month. Payroll evidence should identify approved adjustments. Salary rules require an employee, debit, expense and a salary, salaries, payroll or wage label in a classification field. Exact expected net payment and approved monthly payroll are required for automatic salary treatment. Any later identified debit for that employee in the same month requires review, in import order. This depends on consistent approved employee identifiers. Reimbursements and bonuses require human evidence.

`GET /reviews` returns pending and submitted transactions. Filter with `state=pending|submitted|resolved|automatic|open`. `GET /reviews/1/history` reads the immutable decision trail for transaction 1. Reconcile first. To rerun current approved rules on a pending row, use `POST /reviews/1/retry` with `{"version":2}` using the current returned version.

`POST /reviews/1/submit` also opens a correction for a previously classified item. Example

```json
{"version":2,"cleaned":"Travel claim","category":"expense","subcategory":"Reimbursement","purpose":"Local travel","employee":"DEMO-1","evidence":"Synthetic claim 41","propose_rule":false}
```

A true propose_rule creates a separately approved account-specific draft. Returns transaction ID, new version, state and reason. A checker distinct from both source maker and decision maker must use `POST /reviews/1/approve` or `/return` with `{"version":3,"evidence":"Checked against test claim"}`. Unreconciled, rejected and locked transactions cannot be resolved manually. Open decisions remain visible until independently checked. No historical accuracy claim has been validated.
