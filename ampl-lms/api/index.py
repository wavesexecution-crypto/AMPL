"""Vercel entry point: hosted DEMO of AMPL LMS with synthetic data only.

The database lives in /tmp, so a fresh instance seeds a fresh demo —
nothing entered here persists. Seeding happens on the first request
(not at import, which Vercel kills after a few seconds), under a file
lock, and is marked ready only after it verifies; a half-seeded
database is thrown away and rebuilt. For a real deployment use
app:build() with LMS_SECRET and LMS_DATABASE_URL; see DEPLOY.md.
"""
import os
import sys
import threading

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import db as store  # noqa: E402
import demo  # noqa: E402
from app import App  # noqa: E402

PATH = "/tmp/lms-demo.sqlite3"
KEY = os.environ.get("LMS_SECRET", "vercel-demo-key-not-for-real-data0")
_lms = None
_lock = threading.Lock()


def get_app():
    global _lms
    if _lms:
        return _lms
    with _lock:
        if _lms:
            return _lms
        import fcntl
        with open(PATH + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                if not os.path.exists(PATH + ".ready"):
                    for s in ("", "-wal", "-shm"):
                        try:
                            os.remove(PATH + s)
                        except FileNotFoundError:
                            pass
                    d = store.DB(PATH)
                    a = App(d, KEY, demo=True, https=True)
                    if d.setup():
                        demo.fill(a.core)
                    assert d.one("SELECT COUNT(*) AS c FROM users")["c"] >= 5, "seed incomplete"
                    with open(PATH + ".ready", "w") as f:
                        f.write("1")
                    _lms = a
                    return _lms
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
        _lms = App(store.DB(PATH), KEY, demo=True, https=True)
        return _lms


import hashlib
import hmac as _hmac
from datetime import datetime, timedelta, timezone


def _sign(s):
    return _hmac.new(KEY.encode(), s.encode(), "sha256").hexdigest()[:40]


def _parse_lmsx(v):
    """uid.epoch.sig -> (uid, iso-expiry) if valid and unexpired."""
    try:
        uid, exp, sig = v.split(".")
        if not _hmac.compare_digest(sig, _sign(uid + "." + exp)):
            return None
        if int(exp) < int(datetime.now(timezone.utc).timestamp()):
            return None
        iso = datetime.fromtimestamp(int(exp), timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
        return int(uid), iso
    except (ValueError, AttributeError):
        return None


def app(env, start):
    """Vercel's rewrite folds every path onto /api/index; the real path
    travels in the __path query parameter (see vercel.json).

    Sessions: every instance has its own /tmp database, so the DB session
    row written at login does not exist on sibling instances. A signed
    companion cookie (lmsx) carries user id + expiry; on each request the
    wrapper recreates the session row locally, so any instance accepts it.
    """
    from http.cookies import SimpleCookie
    from urllib.parse import parse_qsl, urlencode
    q = parse_qsl(env.get("QUERY_STRING", ""), keep_blank_values=True)
    path = next((v for k, v in q if k == "__path"), None)
    if path is not None:
        env["PATH_INFO"] = path if path.startswith("/") else "/" + path
        env["QUERY_STRING"] = urlencode([(k, v) for k, v in q if k != "__path"])
    if env.get("REQUEST_METHOD") not in (None, "GET", "HEAD") and not env.get("CONTENT_LENGTH"):
        import io
        body = env["wsgi.input"].read()
        env["wsgi.input"] = io.BytesIO(body)
        env["CONTENT_LENGTH"] = str(len(body))

    a = get_app()
    ck = SimpleCookie(env.get("HTTP_COOKIE", ""))
    got = _parse_lmsx(ck["lmsx"].value) if "lmsx" in ck else None
    if got:
        uid, iso = got
        tok = ck["lmsx"].value
        with a.db.tx():
            if not a.db.one("SELECT 1 AS x FROM sessions WHERE token_hash=?", a.core.th(tok)):
                a.db.q("INSERT INTO sessions(token_hash,user_id,expires) VALUES (?,?,?)", a.core.th(tok), uid, iso)
        parts = [f"{k}={m.value}" for k, m in ck.items() if k != "lms"] + [f"lms={tok}"]
        env["HTTP_COOKIE"] = "; ".join(parts)

    captured = {}

    def my_start(status, headers, exc_info=None):
        extra = []
        if env.get("PATH_INFO") == "/api/login" and status.startswith("200"):
            tok = next((v.split("lms=", 1)[1].split(";")[0] for k, v in headers if k == "Set-Cookie" and v.startswith("lms=")), None)
            row = tok and a.db.one("SELECT user_id, expires FROM sessions WHERE token_hash=?", a.core.th(tok))
            if row:
                exp = int(datetime.fromisoformat(row["expires"]).replace(tzinfo=timezone.utc).timestamp())
                x = f"{row['user_id']}.{exp}.{_sign(str(row['user_id']) + '.' + str(exp))}"
                extra.append(("Set-Cookie", f"lmsx={x}; HttpOnly; SameSite=Strict; Path=/; Max-Age=32400; Secure"))
        if env.get("PATH_INFO") == "/api/logout" and status.startswith("200"):
            extra.append(("Set-Cookie", "lmsx=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0; Secure"))
        return start(status, list(headers) + extra, exc_info)

    return a(env, my_start)
