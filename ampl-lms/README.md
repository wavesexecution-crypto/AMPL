# AMPL LMS

Our own code, built from public descriptions and RBI rules. The demo uses synthetic data only.

- **Local demo:** double-click `start.bat`, or run `python app.py --demo`. Opens http://127.0.0.1:8770. Needs Python 3.10 or later and nothing else.
- **Logins:** ops, manager, collector, auditor, admin. Password: demo-only-1234
- **Start again with fresh data:** `python app.py --demo --reset`
- **AMPL's own server:** see `DEPLOY.md`
- **Tests:** `pip install pytest hypothesis`, then `python -m pytest -q`

`engine.py` holds the loan maths, `core.py` the business rules, `db.py` the storage, `app.py` the web server and `web/` the screens.
