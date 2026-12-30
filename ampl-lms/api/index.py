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
app = App(d, os.environ.get("LMS_SECRET", "vercel-demo-key-not-for-real-data0"), demo=True, https=True)
if d.setup():
    demo.fill(app.core)
