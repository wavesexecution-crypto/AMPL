# AMPL Capital shareholding dashboard

This folder contains the Python dashboard, SEAI Filter and SEAI Compare. The separate static site in the repository root remains unchanged.

## Local setup

1. From this folder, run `python -m pip install -r requirements.txt` using Python 3.12.
2. Set DATABASE_URL privately to the approved Neon PostgreSQL connection with TLS. Alternatively copy shareholding-app/.env.example to shareholding-app/.env and fill it locally.
3. Run `cd shareholding-app` then `python server.py`. Open http://127.0.0.1:8501/ in your browser.

Use an existing provisioned AMPL database. The SQL files under shareholding-app/supabase and private_register.sql are migration references, not a complete backup. Review against a separate test database before applying changes.

## Private inputs

Restore the verified 2026 account history to output/2026-bo-staging.sqlite3 for historical search and comparison. The output scripts rebuild it from private archives listed at the top of each script. Keep the original verified BO workbook in this folder for initial account binding. Keep BO files, logs, secrets and data backups outside version control.

The name prompt only personalises the interface. Keep the server on loopback. Require authenticated access and server-side permissions before hosting, and serve only approved static assets.

## Checks

Run python -m compileall -q . and node --check js/app.js from shareholding-app. The greeting test requires Playwright and Chromium. The rollover integration test requires a disposable test database and private fixture.
