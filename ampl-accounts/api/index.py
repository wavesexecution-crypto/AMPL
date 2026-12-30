"""Vercel entry point: hosted DEMO of AMPL Accounts with synthetic data only.

The database lives in /tmp. Every cold start reseeds it, so nothing entered
here is kept. Do not load real records. Sign-in hashes and the session key come
from environment variables and the app refuses to start without them.
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if not os.environ.get("ACCOUNTS_SESSION_KEY"):
    raise RuntimeError("ACCOUNTS_SESSION_KEY is required")
HASHES = json.loads(os.environ["ACCOUNTS_DEMO_HASHES"])
DATA = Path(tempfile.mkdtemp(prefix="accounts-"))
os.environ["ACCOUNTS_DATA_DIR"] = str(DATA)

import app as accounts  # noqa: E402

if set(HASHES) != set(accounts.roles):
    raise RuntimeError("ACCOUNTS_DEMO_HASHES must cover every demo profile")
accounts.app.config.update(
    SESSION_COOKIE_SECURE=True,
    TRUSTED_HOSTS=[
        h.strip()
        for h in (
            os.environ.get("ACCOUNTS_HOSTS", "").split(",")
            + [
                os.environ.get("VERCEL_URL", ""),
                os.environ.get("VERCEL_PROJECT_PRODUCTION_URL", ""),
            ]
        )
        if h.strip()
    ],
)
accounts.init()
_db = accounts.connect()
for _user, _hash in HASHES.items():
    _db.execute("update staff set password=? where name=?", (_hash, _user))
_db.close()
(DATA / "demo-login.txt").unlink()


def app(env, start):
    """vercel.json folds every path onto this function and passes the original in __path."""
    query = parse_qsl(env.get("QUERY_STRING", ""), keep_blank_values=True)
    path = next((v for k, v in query if k == "__path"), None)
    if path is not None:
        env["PATH_INFO"] = "/" + path.lstrip("/")
        env["QUERY_STRING"] = urlencode([(k, v) for k, v in query if k != "__path"])
    return accounts.app(env, start)
