"""Vercel entry point: hosted DEMO of AMPL LMS with synthetic data only.

The database lives in /tmp, so every cold start reseeds a fresh demo —
nothing entered here persists. For a real deployment use app:build()
with LMS_SECRET and LMS_DATABASE_URL (PostgreSQL); see DEPLOY.md.
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import db as store  # noqa: E402
import demo  # noqa: E402
from app import App  # noqa: E402

d = store.DB(os.path.join("/tmp", "lms-demo.sqlite3"))
lms = App(d, os.environ.get("LMS_SECRET", "vercel-demo-key-not-for-real-data0"), demo=True, https=True)
if d.setup():
    demo.fill(lms.core)


def app(env, start):
    """Vercel's rewrite folds every path onto /api/index; the real path
    travels in the __path query parameter (see vercel.json)."""
    from urllib.parse import parse_qsl, urlencode
    q = parse_qsl(env.get("QUERY_STRING", ""), keep_blank_values=True)
    path = next((v for k, v in q if k == "__path"), None)
    if path is not None:
        env["PATH_INFO"] = path if path.startswith("/") else "/" + path
        env["QUERY_STRING"] = urlencode([(k, v) for k, v in q if k != "__path"])
    if env.get("REQUEST_METHOD") not in (None, "GET", "HEAD") and not env.get("CONTENT_LENGTH"):
        # The runtime streams bodies without CONTENT_LENGTH; the app reads
        # exactly that many bytes, so buffer the body and set the length.
        import io
        body = env["wsgi.input"].read()
        env["wsgi.input"] = io.BytesIO(body)
        env["CONTENT_LENGTH"] = str(len(body))
    return lms(env, start)
