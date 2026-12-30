# Accounts registers API

All workflows are provisional. Use synthetic data only. These endpoints record actions taken elsewhere. They never initiate a payment, send mail or file taxes. Every deadline comes from the caller.

The existing Accounts tables store all seven registers and their history. Use an authenticated Accounts session, one explicit entity query parameter such as `?e=Atlas+Demo`, and the `X-CSRF-Token` header from `GET /api/session` on writes. The module grant and entity must match. Attachments inherit the same access. There are no public document links or individual record ACLs. The service rejects unsupported body fields and denies writes into locked record months. Dates are ISO dates, amounts in requests are INR decimal strings, returned amounts are integer paise. The seven register workflows use the existing application state names.

## Routes

Replace `{m}` with a register below. Append the entity query to **every** route.

| Method | Path under /api/modules | Purpose |
| --- | --- | --- |
| GET | /{m} | List by due date. Optional state, owner, q, from, to, limit (1–100), offset. Archived rows require state=Archived. |
| POST | /{m} | Create one record or recurring task series. |
| GET | /{m}/{id} | Read one record and attachment metadata, settlements and credits. |
| PATCH | /{m}/{id} | Update owner, title, due, or details. Include current integer version. Approved invoices allow owner, Follow-up, Dispute, Notes or Email only. |
| DELETE | /{m}/{id} | Approver archives initial-state record with version and reason. Linked dependents prevent archive. History remains available. |
| POST | /{m}/{id}/actions | Change status or record actions below. |
| GET | /{m}/{id}/history | List event time, actor, sequence and action, paginated by limit and offset. |
| POST | /{m}/{id}/attachments | Multipart file and current version. PDF, CSV, TXT, PNG, JPG accepted, under the app's 5 MB request cap. |
| GET | /{m}/{id}/attachments/{v} | Private download. Use attachment v from the record, which is the record version when added. |
| POST | /audit/snapshots | Supply end as a completed quarter-end date. An approver captures the current register for records dated through that day. |
| GET | /audit/snapshots | List snapshots by descending period with author and capture stamp. Payload maps permanent IDs to reference, subject, owner, status and due. A late capture reflects then-current edits. |

Example request for `POST /api/modules/payables?e=Atlas+Demo`

```json
{"ref":"BILL-A","title":"Test supply","owner":"Mira","day":"2026-04-01","due":"2026-04-17","details":{"Vendor":"Sample","Base":"120.00","CGST":"5","SGST":"5","TDS":"1.01"}}
```

An abbreviated 201 response

```json
{"ids":[53],"data":{"id":53,"version":1,"state":"Pending","amount":12899,"paid":0,"outstanding":12899},"provisional":true}
```

Use the returned version on each subsequent write. Conflicts, duplicate references and stale versions produce HTTP 409. Validation failures produce 400, missing access 403 and an unmatched scoped ID 404. List responses include data and more.

## Fields and status paths

Every creation needs ref, title, owner, day, due and details. Optional parent is an authorized linked record ID. Every details object accepts Notes. Capitalization matters.

| Register | Required details | Optional details | Status progression |
| --- | --- | --- | --- |
| tasks | Priority | Repeat (Once, Weekly, Monthly, Quarterly), Reminder days. Include occurrences (integer 1–52) outside details. | Open → In progress → Submitted → Completed. Blocked may return to In progress. |
| payables | Vendor, Base | CGST, SGST, IGST, TDS, Adjustment, Email, Follow-up, Dispute, Invoice lines | Pending → Verified → Submitted → Approved |
| receivables | Customer, Base | Same as payables | Same as payables |
| files | Folder (relative path) | Retain until, Tags, Document type | Active → Archived |
| regulator | Regulator | Sender, Priority, Reply date, Reply reference, Acknowledgement, Closure evidence | Received → Preparing → Submitted → Approved → Acknowledged → Closed. Closure needs evidence, acknowledgement or attachment. |
| filings | Return type, Registration, Period | Filed date, Filing reference, Acknowledgement, Amendment reference | Preparing → Reconciled → Submitted → Approved → Filed. Requires filing date and reference or acknowledgement. |
| audit | Risk, Finding | Resolution, Response, Evidence | Open → In review → Submitted → Closed. Resolution required for closure. |

Details are strings. Use an action like `{"version":1,"action":"Verified"}` to advance one step. The reviewer approving or closing a submission must be different from the creator and submitter. Reviewers can Return submissions or Reopen closed correspondence and audit records. Every action increments the version.

- `{"version":2,"action":"comment","text":"Awaiting evidence"}` records an event.
- `{"version":4,"action":"settle","reference":"R1","value":"80.25","date":"2026-04-04"}` records an external payment or collection on an approved invoice. Use credit instead of settle for an approver's credit note. Paid includes both settlements and credits. Outstanding is the invoice amount less both. age_days measures days overdue for unpaid invoices today.
- `{"version":1,"action":"carry","quarter":"2026 Q2"}` advances a live audit query to a later April-based financial quarter and preserves its original date and ID.

