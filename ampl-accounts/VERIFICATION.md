# Local verification

The final run of python -m unittest discover -v passed 34 tests in 67.540 seconds. All inputs were synthetic. No live Zoho, external payroll, actual company alias, real bank statement, reference accuracy or private Azure deployment was verified.

- Chrome exercised statement preview, commit by one demo user and independent verification by a second, with unknown narration routed to review.
- A one-paise reference difference blocked export. A corrected reference cleared the gate. Locked quarter snapshots preserved separate versions.
- An earlier test expected a reopening without a reason to succeed. The revised test verifies rejection first and then a successful reasoned reopening.
- A disposable database held four synthetic entities and twelve accounts. The migration replay on a copy of the local demo returned SQLite quick_check ok and zero foreign-key violations.
- Local authenticated requests returned HTTP 200 for the Bank MIS page, summary, accounts and all seven register list endpoints.

## Final test names

- test_browser (test_app.Tests.test_browser)
- test_import (test_app.Tests.test_import)
- test_invoice (test_app.Tests.test_invoice)
- test_isolation (test_app.Tests.test_isolation)
- test_money (test_app.Tests.test_money)
- test_routes (test_app.Tests.test_routes)
- test_books (test_bank.Bank.test_books)
- test_errors (test_bank.Bank.test_errors)
- test_reconcile (test_bank.Bank.test_reconcile)
- test_reject (test_bank.Bank.test_reject)
- test_xlsx (test_bank.Bank.test_xlsx)
- test_statement (test_bank_page.BankPage.test_statement)
- test_bank (test_intake.Imports.test_bank)
- test_mixed (test_intake.Imports.test_mixed)
- test_pdf (test_intake.Imports.test_pdf)
- test_spreadsheet (test_intake.Imports.test_spreadsheet)
- test_attachments (test_modules.Registers.test_attachments)
- test_closure (test_modules.Registers.test_closure)
- test_grant_revocation (test_modules.Registers.test_grant_revocation)
- test_invoices (test_modules.Registers.test_invoices)
- test_tasks (test_modules.Registers.test_tasks)
- test_denials (test_reports.LiveMIS.test_denials)
- test_reference_gate (test_reports.LiveMIS.test_reference_gate)
- test_report (test_reports.LiveMIS.test_report)
- test_wall_revocation (test_reports.LiveMIS.test_wall_revocation)
- test_account (test_rules.Rules.test_account)
- test_adapter_atomic_and_salary_guard (test_rules.Rules.test_adapter_atomic_and_salary_guard)
- test_transactions (test_rules.Rules.test_transactions)
- test_browser_modules (test_workspace.Workspace.test_browser_modules)
- test_credit (test_workspace.Workspace.test_credit)
- test_inbox (test_workspace.Workspace.test_inbox)
- test_registers (test_workspace.Workspace.test_registers)
- test_reports (test_workspace.Workspace.test_reports)
- test_tasks (test_workspace.Workspace.test_tasks)
