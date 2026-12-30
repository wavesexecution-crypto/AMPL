# Accounts bank imports

Local synthetic testing only. The existing Flask application installs migrations 004 and 007 on startup. Run `python -m unittest -v test_bank` from ampl-accounts. Endpoints below use the prefix `/api/mis`, require an authenticated session, an explicit `?e=Atlas+Demo` for the authorized entity, module 1 read access, and the `X-CSRF-Token` from GET /api/session on writes. Amounts in responses are integer paise. Enter monetary amounts as decimal strings in rupees.

## Statement workflow

1. A maker with create and update grants uploads a statement to POST /imports/preview as multipart fields `file`, `account_id` (internal approved ID), `opening`, optional `closing` and optional stable `statement_id`. A draft preserves the original bytes, raw rows and normalized fields. It does not post transactions. All transactions inherit the approved entity, currency and ledger. Supply chronological statements in bank running order. Use non-overlapping statements per account.
2. The same maker POSTs an empty object to /imports/17/commit. The import is atomic. Unverified rows enter review and remain excluded from publication. A creator can cancel an uncommitted draft via POST /imports/17/cancel.
3. A second user with approve and update grants POSTs to /imports/17/verify with independently checked balances, e.g. `{"opening":"100.00","closing":"110.20","evidence":"Synthetic statement A, closing line"}`. This requires an evidence reference. The application does not prove that a person inspected the document. A verified statement must start at the previous verified close. Rules run again on verification. Classification exceptions remain pending.
4. To correct an unverified committed statement, a different approver POSTs `{"evidence":"Wrong opening, see corrected statement"}` to /imports/17/reject, then the maker previews and commits a replacement. Original rows remain rejected in the database. Posted and verified raw rows cannot be overwritten. Correct classifications through the review workflow. Reversing a verified bank movement requires a separate source adjustment.
5. GET /imports?page=1 lists 50 batches. GET /imports/17 returns row evidence, source order, running balances and processing status. A successful draft returns HTTP 201 with fields including `{"id":17,"status":"draft","opening":10000,"computed":11020,"overlap_rows":[],"rows":[...]}`. A normalized replay returns HTTP 200 and replayed=true.

Example UTF-8 CSV with hypothetical verified opening of 100.00 and an approved demo suffix of 0008

```csv
date,narration,debit,credit,reference,account,currency,balance
2026-04-01,Sample receipt,,10.21,X1,0008,INR,110.21
2026-04-02,Sample charge,0.01,,X2,0008,INR,110.20
```

Use CSV or a single XLSX sheet of literal values. Limits are 5 MB per request, 12 MB uncompressed workbook, 5000 records and 60 columns. Headers are case insensitive. Date, narration (particulars or description), debit and credit are required. Optional account accepts an exact approved suffix, current or legacy account name. Select the correct account and provider by internal ID. Store identifiers as text to preserve zeros. Missing currency inherits the account currency, presently INR only. Dates accept ISO or DD/MM/YYYY, DD-MM-YYYY and DD-Mon-YYYY. One side must be positive and the other blank or zero. Where provided, the running balance and closing balance must match. Invalid inputs return 422 and no posted data. Locked periods and conflicting references return 409.

Idempotency is scoped to entity, account and source. Normalized statement identity includes the opening, optional statement identifier and ordered references and fingerprints. Identical no-reference rows within a file remain separate. For distinct fully identical statements supply different stable statement identifiers. Previously posted references in a partially overlapping statement block the entire batch. Cross-source exact reference or same day, amount and direction, and matching no-reference fingerprints, flag possible overlaps. The checker must confirm each flagged source line as genuinely separate via `"distinct_rows":[2,3]` at verification. Otherwise reject and resubmit corrected source evidence. Different dates and changed references can defeat overlap heuristics. Reconcile independently.

## Zoho Books

POST /zoho/preview accepts `{"account_id":1,"opening":"0","closing":"3.98","start":"2026-05-01","end":"2026-05-14"}`. This is disabled by default (503). The test suite injects a synthetic GET-only reader in `app.config['MIS_ZOHO_READERS'][(entity,internal_id)] = (organization_id,external_account_id,ZohoReader(get))`. The transport takes path and query parameters and returns HTTP status and bytes. It cannot be configured by callers. No credentials, organization mappings or live network access are included.

The reader models the [Zoho Books bank transactions list](https://www.zoho.com/books/api/v3/bank-transactions/) with banking.READ scope, date sorting, pagination, timeout and transient retry with exponential backoff. Verification advances the checkpoint. Future requests omit start to reread the final date, or explicitly backfill an earlier start for late changes. Unchanged verified source IDs are skipped. Changed IDs require investigation. Source direction and ordering must be validated against real statements before enabling a provider. Account mappings, an approved secret-backed transport and private deployment are pending. The adapter does not produce accounting P&L.
