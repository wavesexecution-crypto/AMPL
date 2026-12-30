# AMPL Accounts
Run Start.cmd on Windows with Python 3.12 after installing python -m pip install -r requirements.txt. Open http://127.0.0.1:5189 and use the local private/demo-login.txt profiles. Sign in as Mira for entry and Dev for review. Aisha owns Accounts. Sam sees summaries. Alex has no financial access.
Select an entity and April-based financial year. Expand a subject to act. For Financial reports preview demo.csv and confirm, then advance each entry through manual review. Use exact categories Income, Expense, Cash in or Cash out. Use synthetic data only.
For tests install playwright and Chrome, then run python -m unittest -v. Tests use a separate temporary database and write two dashboard previews. Stop the local server with Ctrl+C in its console.
## Bank MIS and register APIs

See [API.md](API.md) for startup, the disposable 4-entity seed, grants, report versions, synthetic verification and limitations. [BANK.md](BANK.md), [RULES.md](RULES.md) and [MODULES.md](MODULES.md) contain the detailed endpoint contracts. [openapi.json](openapi.json) lists paths and verbs.

Bank statements use Bank MIS. The older Import Centre remains available for provisional ledger and register inputs. Neither route is connected to a live mailbox or accounting system.

## Hosted demo on Vercel

`api/index.py` and `vercel.json` serve a synthetic demo. Its database lives in `/tmp`, so entries disappear when the function restarts, and OCR of scanned files is unavailable. Never enter real records. Set `ACCOUNTS_SESSION_KEY`, `ACCOUNTS_DEMO_HASHES` (JSON of profile name to Werkzeug password hash) and `ACCOUNTS_HOSTS` (comma-separated domains) in the Vercel project. Deploy from this folder with `vercel deploy --prod`.
