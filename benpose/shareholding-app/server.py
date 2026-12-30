"""AMPL Shareholding app server: static dashboard + Benpos upload pipeline.

POST /api/upload validates a raw BO and appends a SEAI snapshot in Neon.
GET  /api/status -> current/previous snapshot state.
"""
import base64
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
UPLOADS = os.path.join(BASE, "uploads")
STATE_PATH = os.path.join(BASE, "state.json")
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ""))

# Backend-only DB credentials from .env (never frontend). Existing process
# environment wins so ops can override per-deployment.
_env_path = os.path.join(BASE, ".env")
if os.path.exists(_env_path):
    with open(_env_path, encoding="utf-8") as _f:
        for _line in _f:
            _s = _line.strip()
            if not _s or _s.startswith("#") or "=" not in _s:
                continue
            _k, _v = _s.split("=", 1)
            _k, _v = _k.strip(), _v.strip()
            if len(_v) >= 2 and _v[0] == _v[-1] and _v[0] in "\"'":
                _v = _v[1:-1].strip()
            # Existing non-empty process env wins; an empty placeholder must
            # not shadow the .env value (setdefault would keep the empty one).
            if _k and not os.environ.get(_k):
                os.environ[_k] = _v


_pool = None
_pool_lock = threading.Lock()


# Transient PostgreSQL/Neon error keywords that indicate a connection-level
# failure (not an application error). These are safe to retry with a fresh
# connection.
_TRANSIENT_DB_ERRORS = (
    "ssl connection has been closed",
    "connection unexpectedly closed",
    "connection refused",
    "connection timed out",
    "server closed the connection",
    "terminating connection",
    "could not connect to server",
    "ssl error",
    "connection is closed",
    "connection reset",
    "broken pipe",
    "write failed",
    "reading initial communication packet",
    "couldn't get a connection",
    "could not get a connection",
    "connection failed",
    "server connection",
    "terminating connection due to administrator command",
    "the connection is closed",
    "connection already closed",
)

# psycopg / pool exception types that indicate a transient connection problem
# regardless of message wording.
_TRANSIENT_DB_EXC_NAMES = {
    "OperationalError", "InterfaceError", "PoolTimeout", "TooManyRequests",
    "ConnectionTimeout",
}


def _is_transient_error(exc):
    """Return True if the exception is a transient connection-level failure."""
    if type(exc).__name__ in _TRANSIENT_DB_EXC_NAMES:
        return True
    # Walk the cause chain (pool errors often wrap the underlying psycopg error).
    seen = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if type(cur).__name__ in _TRANSIENT_DB_EXC_NAMES:
            return True
        msg = str(cur).lower()
        if any(k in msg for k in _TRANSIENT_DB_ERRORS):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _is_conn_broken(conn):
    """Return True if a psycopg connection is closed or otherwise unusable."""
    try:
        if conn is None:
            return True
        if conn.closed:
            return True
        return False
    except Exception:
        return True


def _discard_conn(conn):
    """Discard a connection from the pool so it is never reused."""
    pool = _pool
    if conn is None or pool is None:
        return
    try:
        conn.close()
        pool.putconn(conn)
    except Exception:
        pass


def _validate_conn(conn):
    """Probe idle connections, but reuse recently successful connections immediately."""
    if not conn.closed and time.monotonic()-getattr(conn,"_last_dashboard_use",0)<15:
        return
    with conn.cursor() as cur:
        cur.execute("SELECT 1")
        cur.fetchone()
    conn.rollback()


def _get_pool():
    global _pool
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured on the backend")
    if _pool is not None:
        return _pool
    # ThreadingHTTPServer handles requests on many threads; creation must be
    # single-flight or racing threads build competing pools (leaking the
    # loser's connections against Neon's limits).
    with _pool_lock:
        if _pool is None:
            from psycopg_pool import ConnectionPool
            # min_size=2 keeps two Neon connections warm. max_lifetime recycles
            # connections before Neon serverless can close them idle. max_idle
            # prevents connections sitting idle indefinitely. ``check`` makes
            # the pool validate (and internally discard dead connections) on
            # acquisition. SSL is required by sslmode=require in DATABASE_URL.
            # The constructor opens the pool; if it raises, _pool stays None
            # so a later call retries instead of reusing a broken pool.
            # autocommit=True: every dashboard query here is a single read-only
            # statement (the one write, /api/resolve, is a single UPDATE), so
            # per-borrow transaction begin/commit round trips (~220ms each to
            # Neon) are pure overhead. Measured: autocommit saves ~450ms per
            # pooled borrow vs explicit rollback+commit on a warm connection.
            _pool = ConnectionPool(url, min_size=2, max_size=8, timeout=30,
                                   kwargs={"connect_timeout": 20, "autocommit": True},
                                   check=_validate_conn,
                                   max_idle=60, max_lifetime=300)
    return _pool


# Connection retry configuration
_MAX_DB_RETRIES = 3
_DB_BACKOFF_BASE = 0.5  # seconds, doubled each retry


def _db_retry(fn, operation_name="db operation"):
    """Execute fn(conn) with a pooled connection, retrying on transient
    connection failures with exponential backoff.

    Failed connections are discarded from the pool so they are never
    handed out again. Application errors (non-transient) are re-raised
    immediately without retry.
    """
    last_error = None
    for attempt in range(_MAX_DB_RETRIES):
        try:
            with db_connect() as conn:
                return fn(conn)
        except Exception as e:
            last_error = e
            if _is_transient_error(e):
                print(f"[DB RETRY] {operation_name}: attempt "
                      f"{attempt + 1}/{_MAX_DB_RETRIES} failed: {type(e).__name__}: {e}")
                # _PooledConn discards the failed connection (never returns a
                # broken one to the pool). Do NOT reset the whole pool here:
                # that would close connections other in-flight requests are
                # actively using.
                if attempt < _MAX_DB_RETRIES - 1:
                    time.sleep(_DB_BACKOFF_BASE * (2 ** attempt))
                    continue
            # Non-transient error, or all retries exhausted: re-raise.
            raise
    raise last_error


class _PooledConn:
    """Context manager yielding a pooled Neon connection (returned, not closed).

    Acquisition is leak-proof by construction:
    - The pool validates every connection with ``check=_validate_conn`` inside
      ``getconn()`` and discards dead ones itself, so no connection is ever
      held by this code without either being handed to the caller or returned.
    - If ``getconn()`` itself fails transiently (e.g. Neon compute waking),
      no connection has been taken yet, so retrying here leaks nothing.
    - Broken connections are discarded (not returned to the pool) so they
      are never reused.
    """

    def __init__(self):
        self._conn = None
        self._returned = True

    def __enter__(self):
        last_error = None
        for attempt in range(_MAX_DB_RETRIES):
            try:
                conn = _get_pool().getconn()
            except Exception as e:
                last_error = e
                if _is_transient_error(e) and attempt < _MAX_DB_RETRIES - 1:
                    time.sleep(_DB_BACKOFF_BASE * (2 ** attempt))
                    continue
                raise
            if _is_conn_broken(conn):
                _discard_conn(conn)
                continue
            self._conn = conn
            self._returned = False
            return self._conn
        raise last_error or RuntimeError("could not acquire a Neon connection")

    def __exit__(self, exc_type, exc, tb):
        if self._conn is None or self._returned:
            return False
        self._returned = True
        discard = False
        try:
            if exc_type is not None:
                # On error, roll back any partial changes
                self._conn.rollback()
            else:
                # On success, commit writes and clean up read transactions
                # so the connection returns to the pool in a clean state
                self._conn.commit()
        except Exception:
            # Commit/rollback failed: connection state is unknown, never
            # return it to the pool for the next request to inherit.
            discard = True
        finally:
            if discard or _is_conn_broken(self._conn):
                _discard_conn(self._conn)
            else:
                try:
                    if exc_type is None:
                        self._conn._last_dashboard_use = time.monotonic()
                    _get_pool().putconn(self._conn)
                except Exception:
                    _discard_conn(self._conn)
            self._conn = None
        return False


def db_connect():
    """Pooled Neon connection. Raises when DATABASE_URL is unset/unreachable."""
    return _PooledConn()


def db_operation(fn, operation_name="db operation"):
    """Execute fn(conn) with a pooled connection and retry on transient
    connection failures. Use this instead of `with db_connect():` when the
    operation should survive brief Neon connection blips."""
    return _db_retry(fn, operation_name)


_cache = {}
_cache_dependents = {}  # key -> set of dependent keys to invalidate together


_cache_lock = threading.RLock()
_cache_epoch = 0


def _clear_dashboard_cache():
    global _cache_epoch
    with _cache_lock:
        _cache_epoch += 1
        _cache.clear()
        _cache_dependents.clear()


def _cached(key, ttl, fn, tags=None):
    with _cache_lock:
        epoch = _cache_epoch
        hit = _cache.get(key)
        if hit and time.monotonic()-hit[0] < ttl:
            return hit[1]
    value = fn()
    with _cache_lock:
        # A read started before a group edit must not repopulate invalidated data.
        if epoch == _cache_epoch:
            _cache[key] = (time.monotonic(), value)
            for tag in tags or ():
                _cache_dependents.setdefault(tag, set()).add(key)
    return value


def _invalidate_tag(tag):
    global _cache_epoch
    with _cache_lock:
        _cache_epoch += 1
        for key in _cache_dependents.pop(tag, ()):
            _cache.pop(key, None)


def _fmt_date(d):
    if d is None:
        return None
    return d.strftime("%d-%b-%Y") if hasattr(d, "strftime") else str(d)


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"current": None, "previous": None}


def save_state(st):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)


# ---------------------------------------------------------------------------
# Needs Attention store (exceptions from the stored reconciliation outputs)
# ---------------------------------------------------------------------------

ATTENTION_PATH = os.path.join(BASE, "data", "attention.json")
ATTENTION_TYPES = {"fuzzy_candidate", "multi_category_identity", "private_member_missing",
                   "prospect_possible_match", "prospect_unconfirmed", "upload_validation_failed"}


def _item_id(typ, name, detail):
    return hashlib.sha1(f"{typ}|{name}|{detail}".encode()).hexdigest()[:12]


def load_attention():
    os.makedirs(os.path.dirname(ATTENTION_PATH), exist_ok=True)
    if os.path.exists(ATTENTION_PATH):
        with open(ATTENTION_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"resolved": [], "extra_items": []}


def save_attention(store):
    with open(ATTENTION_PATH, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=2)


def attention_items():
    """Pending + resolved items. Neon-first when DATABASE_URL is configured
    (no file fallback - errors propagate so the UI shows a connection error)."""
    if os.environ.get("DATABASE_URL"):
        items, audit = [], []
        with db_connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id::text, exception_type, name, detail, action_required, status, "
                    "resolved_at, resolved_by, created_at from identity_exceptions order by created_at")
                for iid, typ, name, detail, action, status, rat, rby, cat in cur.fetchall():
                    if typ == "duplicate_name_rows":
                        continue
                    items.append({"id": iid, "type": typ, "name": name or "",
                                  "detail": detail or "", "action": action or "",
                                  "status": "resolved" if status == "resolved" else "pending",
                                  "created_at": cat.isoformat() if cat else None})
                    if status == "resolved":
                        audit.append({"id": iid, "type": typ, "name": name, "detail": detail,
                                      "resolved_at": str(rat), "resolved_by": rby or ""})
        store = load_attention()
        resolved_ids = {r["id"] for r in store.get("resolved", [])}
        resolved_keys = {(r.get("type"), r.get("name")) for r in store.get("resolved", [])}
        for it in store.get("extra_items", []):
            it = dict(it)
            it["status"] = ("resolved" if it["id"] in resolved_ids
                            or (it["type"], it["name"]) in resolved_keys else "pending")
            items.append(it)
            if it["status"] == "resolved":
                audit.append({"id": it["id"], "type": it["type"], "name": it["name"],
                              "detail": it["detail"], "resolved_at": "", "resolved_by": ""})
        return items, {"resolved": audit, "extra_items": store.get("extra_items", [])}
    items = []
    exc_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output/exceptions.csv")
    if os.path.exists(exc_path):
        with open(exc_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["type"] in ATTENTION_TYPES:
                    items.append({"id": _item_id(row["type"], row["name"], row["detail"]),
                                  "type": row["type"], "name": row["name"],
                                  "detail": row["detail"], "action": row["action"]})
    pros_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output/prospects_reconciled.csv")
    if os.path.exists(pros_path):
        with open(pros_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("status") == "prospect_unconfirmed":
                    detail = f"Tracked prospect via {row.get('source','')} with no verified Benpos holding"
                    items.append({"id": _item_id("prospect_unconfirmed", row["name"], detail),
                                  "type": "prospect_unconfirmed", "name": row["name"],
                                  "detail": detail,
                                  "action": "Confirm whether prospect remains valid; never count as shareholder without Benpos evidence"})
    store = load_attention()
    for it in store.get("extra_items", []):
        items.append(it)
    resolved_ids = {r["id"] for r in store.get("resolved", [])}
    resolved_keys = {(r.get("type"), r.get("name")) for r in store.get("resolved", [])}
    for it in items:
        it["status"] = ("resolved" if it["id"] in resolved_ids
                        or (it["type"], it["name"]) in resolved_keys else "pending")
    return items, store


_LATEST_SQL = """select id, reporting_date, total_records, total_shares, validation_status
    from benpos_snapshots where snapshot_kind='register' order by reporting_date desc limit 2"""


def _latest_two(cur):
    cur.execute(_LATEST_SQL)
    return cur.fetchall()


def _dashboard_meta(conn):
    with conn.cursor() as dates, conn.cursor() as groups:
        with conn.pipeline():
            dates.execute(_LATEST_SQL)
            groups.execute("select name from private_groups order by name")
        return dates.fetchall(), [g for g, in groups.fetchall()]


_WEEKS_SQL = """with totals as (
          select reporting_date, case when lower(trim(category))='wallnut' then 'Walnut' else category end,
                 records, shares from seai_reported_totals t
          where not exists(select 1 from benpos_snapshots b where b.reporting_date=t.reporting_date and b.snapshot_kind='register')
          union all
          select b.reporting_date,coalesce(h.private_group,h.category),count(*),sum(h.shares)
          from benpos_snapshots b join shareholder_holdings h on h.snapshot_id=b.id
          where b.snapshot_kind='register' group by 1,2)
          select * from totals where reporting_date in
          (select distinct reporting_date from totals order by 1 desc limit 2) order by 1"""


def reported_weeks(rows=None):
    if rows is None:
        with db_connect() as db, db.cursor() as cur:
            cur.execute(_WEEKS_SQL)
            rows=cur.fetchall()
    weeks={}
    for date,label,n,v in rows:
        week=weeks.setdefault(str(date),dict(date=_fmt_date(date),records=0,shares=0,groups={}))
        week["records"]+=int(n)
        week["shares"]+=int(v)
        group=week["groups"].setdefault(label.lower(),dict(label=label,records=0,shares=0))
        group["records"]+=int(n)
        group["shares"]+=int(v)
    return list(weeks.values())


def db_overview():
    def _fetch():
        with db_connect() as conn:
            with conn.cursor() as cur:
                _snaps, _valid_groups = _dashboard_meta(conn)
                if not _snaps:
                    raise RuntimeError("No register snapshots found")
                (lid, ldate, lrec, ltot, lval) = _snaps[0]
                if len(_snaps) > 1:
                    (pid_, pdate, prec, ptot, pval) = _snaps[1]
                else:
                    pid_, pdate, ptot = lid, ldate, ltot
                    pval = lval
                # The five queries below are independent once lid/pid_ are known.
                # Neon round trips cost ~220ms each from this machine regardless
                # of the (1-10ms) server execution time, so they are sent in ONE
                # pipeline batch on a single connection instead of sequentially.
                # Aggregation semantics are unchanged: KPI matched uses EXISTS
                # (semi-join, never raw rows on shareholder_id alone — that
                # fan-out double-counts multi-category holders), and ownership
                # aggregates each snapshot at group level FIRST, then joins the
                # aggregates on group name (full outer includes exited groups).
                # Load the 23 authorized group names from private_groups as the
                # single source of truth for what counts as a private holding.

                _kpi_sql = (
                    "select count(distinct h.shareholder_id), "
                    "coalesce(sum(h.shares) filter (where h.private_group = ANY(%s)),0), "
                    "(select count(distinct c.shareholder_id) from shareholder_holdings c "
                    " where c.snapshot_id=%s and exists (select 1 from shareholder_holdings p "
                    " where p.snapshot_id=%s and p.shareholder_id=c.shareholder_id)), "
                    "coalesce(sum(h.shares) filter (where h.holding_mode = 'Physical'),0), "
                    "coalesce(sum(h.shares) filter (where h.holding_mode = 'Demat'),0) "
                    "from shareholder_holdings h "
                    "where h.snapshot_id=%s")
                # Ownership table: only show groups in private_groups, so unapproved
                # holder classifications (Resident Individual, Body Corporate, H U F, etc.)
                # never appear as rows in the Overview ownership comparison.
                _own_sql = (
                    "with curr_agg as ("
                    "  select coalesce(private_group, category) as grp, sum(shares) as cur_s"
                    "  from shareholder_holdings where snapshot_id=%s "
                    "  and coalesce(private_group, category) = ANY(%s) group by 1"
                    "), prev_agg as ("
                    "  select coalesce(private_group, category) as grp, sum(shares) as prev_s"
                    "  from shareholder_holdings where snapshot_id=%s "
                    "  and coalesce(private_group, category) = ANY(%s) group by 1"
                    ") "
                    "select coalesce(c.grp, p.grp) as grp, coalesce(p.prev_s,0) as prev_s, "
                    "coalesce(c.cur_s,0) as cur_s "
                    "from curr_agg c full outer join prev_agg p on p.grp = c.grp "
                    "order by cur_s desc")
                _curs = [conn.cursor() for _ in range(6)]
                try:
                    with conn.pipeline():
                        _curs[5].execute(_WEEKS_SQL)
                        _curs[0].execute(_kpi_sql, (_valid_groups, lid, pid_, lid))
                        _curs[1].execute("""
                            with curr as (select distinct shareholder_id from shareholder_holdings where snapshot_id=%s),
                            prev as (select distinct shareholder_id from shareholder_holdings where snapshot_id=%s)
                            select case when p.shareholder_id is null then 'new' else 'exited' end, count(*)
                            from curr c full join prev p using(shareholder_id)
                            where p.shareholder_id is null or c.shareholder_id is null group by 1""",(lid,pid_))
                        _curs[2].execute(_own_sql, (lid, _valid_groups, pid_, _valid_groups))
                        _curs[3].execute("""
                            select s.display_name,sum(h.shares),max(h.private_group),max(h.category)
                            from shareholder_holdings h join shareholders s on s.id=h.shareholder_id
                            where h.snapshot_id=%s and not exists (
                                select 1 from shareholder_holdings p where p.snapshot_id=%s and p.shareholder_id=s.id)
                            group by s.id,s.display_name order by 2 desc""",(lid,pid_))
                        _curs[4].execute(
                            "select name from identity_exceptions where status='open' "
                            "and exception_type='fuzzy_candidate'")
                    holders, private_holdings, matched, physical_shares, demat_shares = _curs[0].fetchone()
                    weeks = reported_weeks(_curs[5].fetchall())
                    mv = dict(_curs[1].fetchall())
                    own_rows = _curs[2].fetchall()
                    new_rows = _curs[3].fetchall()
                    fuzzy_names = {r[0] for r in _curs[4].fetchall()}
                finally:
                    for _c in _curs:
                        try:
                            _c.close()
                        except Exception:
                            pass
                holders = int(holders)
                private_holdings = float(private_holdings)
                matched = int(matched)
                physical_shares = float(physical_shares)
                demat_shares = float(demat_shares)
        ownership, seen_grp = [], set()
        for grp, prev_s, cur_s in own_rows:
            seen_grp.add(grp)
            ownership.append({"group": grp, "previous": float(prev_s or 0), "current": float(cur_s or 0),
                              "change": float((cur_s or 0) - (prev_s or 0)),
                              "prevPct": round(float(prev_s or 0) / float(ptot) * 100, 4) if ptot else None,
                              "currPct": round(float(cur_s or 0) / float(ltot) * 100, 4) if ltot else None})
        # Previous-only groups are already included by the FULL OUTER JOIN of
        # the per-snapshot aggregates above (no separate query needed).
        ownership.sort(key=lambda r: -r["current"])
        ownership.append({"group": "Grand Total", "previous": float(ptot), "current": float(ltot),
                          "change": float(ltot - ptot), "prevPct": 100.0, "currPct": 100.0})
        inc = sorted([r for r in ownership if r["change"] > 0], key=lambda r: -r["change"])[:5]
        dec = sorted([r for r in ownership if r["change"] < 0], key=lambda r: r["change"])[:5]
        new_investors = []
        for nm, sh, priv, cat in new_rows:
            if priv:
                c = priv
            elif nm in fuzzy_names:
                c = "NEEDS REVIEW"
            else:
                c = "PUBLIC"
            new_investors.append({"name": nm, "shares": float(sh), "category": c})
        return {
            "weeks": weeks,
            "meta": {"reportingDate": _fmt_date(ldate), "previousDate": _fmt_date(pdate),
                     "totalShares": float(ltot)},
            "overview": {"holders": holders, "shares": float(ltot), "prevShares": float(ptot),
                         "netChange": float(ltot - ptot), "newCount": mv.get("new", 0),
                         "exitedCount": mv.get("exited", 0), "privateHoldings": private_holdings,
                         "physicalShares": physical_shares, "dematShares": demat_shares,
                         "validation": "PASS" if lval == "success" else "REVIEW",
                         "matched": matched, "newInvestors": new_investors},
            "increases": inc, "decreases": dec, "ownership": ownership, "capRefErrors": 0,
        }
    return _cached("overview", 300, _fetch, tags={"overview", "dashboard"})


def _historical_account_balances(current_date, members):
    """Return previous BO balances only for unique and consistent accounts."""
    import sqlite3
    from pathlib import Path
    archive = Path(__file__).resolve().parent.parent / "output" / "2026-bo-staging.sqlite3"
    if not archive.is_file():
        return None, None, {}
    results = {}
    with sqlite3.connect(str(archive)) as db:
        report = db.execute("select date,total from reports where date < ? and strftime('%w', date)='5' order by date desc limit 1", (str(current_date),)).fetchone()
        if not report:
            return None, None, {}
        for key, name, current, pan in members:
            row_id = re.search(r"\|BO_ROW:(\d+)$", key)
            if not row_id:
                continue
            row = db.execute("select source,dp,folio,pan,name,shares from holdings where date=? and row_num=?", (str(current_date),int(row_id.group(1)))).fetchone()
            if not row:
                continue
            source,dp,folio,source_pan,source_name,shares = row
            if source not in ("CDSL","NSDL") or not folio or int(shares)!=int(current):
                continue
            if source_name.strip().upper() != name.strip().upper():
                continue
            if source_pan and pan and source_pan not in [x.strip().upper() for x in pan.split(",")]:
                continue
            matches = db.execute("select date,shares,pan from holdings where date in (?,?) and source=? and dp=? and folio=?", (str(current_date),report[0],source,dp,folio)).fetchall()
            current_matches = [r for r in matches if r[0]==str(current_date)]
            previous_matches = [r for r in matches if r[0]==report[0]]
            if len(current_matches)!=1 or len(previous_matches)!=1:
                continue
            if source_pan and previous_matches[0][2] and source_pan!=previous_matches[0][2]:
                continue
            results[key] = int(previous_matches[0][1])
    return report[0], report[1], results


def db_groups():
    def _fetch():
        with db_connect() as conn:
            with conn.cursor() as cur:
                _snaps, _valid_groups = _dashboard_meta(conn)
                if not _snaps:
                    raise RuntimeError("No register snapshots found")
                (lid, ldate, lrec, ltot, lval) = _snaps[0]
                if len(_snaps) > 1:
                    (pid_, pdate, prec, ptot, pval) = _snaps[1]
                else:
                    pid_, pdate, ptot, pval = lid, ldate, ltot, lval
                # Single source of truth: group names come from the private_groups
                # table. We aggregate using coalesce(private_group, category) so
                # that the 5 regulatory classifications (NRI, Physical Shareholder,
                # Promoter, Public, QIB) — which are stored as category only with
                # private_group NULL — are also captured. Results are then filtered
                # to only the 23 authorized groups in private_groups, so no other
                # category values (Body Corporate, H U F, etc.) ever appear.
                valid_groups = _valid_groups
                if not valid_groups:
                    return {"groups": []}
                # Aggregate each snapshot independently at group level FIRST, then
                # join aggregates on group name (never raw rows on shareholder_id
                # alone — multi-category holders would fan out and double-count).
                # Use FULL OUTER JOIN so groups that exist in the previous snapshot
                # but have zero rows in the current snapshot (e.g. Physical Shareholder
                # with 0 shares) still appear in the listing.
                cur.execute(
                    "with curr_agg as ("
                    "  select coalesce(private_group, category) as grp, sum(shares) as cur_s,"
                    "         count(distinct shareholder_id) as n"
                    "  from shareholder_holdings where snapshot_id=%s "
                    "  and coalesce(private_group, category) = ANY(%s) group by 1"
                    "), prev_agg as ("
                    "  select coalesce(private_group, category) as grp, sum(shares) as prev_s"
                    "  from shareholder_holdings where snapshot_id=%s "
                    "  and coalesce(private_group, category) = ANY(%s) group by 1"
                    ") "
                    "select pg.name, coalesce(p.prev_s,0), coalesce(c.cur_s,0), coalesce(c.n,0) "
                    "from private_groups pg "
                    "left join curr_agg c on c.grp=pg.name "
                    "left join prev_agg p on p.grp=pg.name "
                    "order by coalesce(c.cur_s,0) desc, pg.name", (lid, valid_groups, pid_, valid_groups))
                rows = cur.fetchall()
                cur.execute("""select coalesce(h.private_group,h.category), s.canonical_norm,
                    s.display_name, sum(h.shares),
                    coalesce((select string_agg(distinct i.id_value, ',') from shareholder_identifiers i
                       where i.shareholder_id=s.id and i.id_type='pan'),'')
                    from shareholder_holdings h join shareholders s on s.id=h.shareholder_id
                    where h.snapshot_id=%s and coalesce(h.private_group,h.category)=any(%s)
                    group by 1,s.id""", (lid,valid_groups))
                group_members = cur.fetchall()
                prior_date, prior_total, matched = _historical_account_balances(
                    ldate, [(k,n,shares,pan) for _,k,n,shares,pan in group_members])
                member_changes = {}
                matched_previous_totals = {}
                if prior_date:
                    grouped = {}
                    for group,key,n,shares,pan in group_members:
                        grouped.setdefault(group,[]).append((key,shares))
                    for group, group_rows in grouped.items():
                        if all(key in matched for key,_ in group_rows):
                            differences = [float(shares)-matched[key] for key,shares in group_rows]
                            member_changes[group] = (sum(differences),sum(max(d,0) for d in differences),sum(max(-d,0) for d in differences))
                            matched_previous_totals[group] = sum(matched[key] for key,_ in group_rows)
                if len(_snaps) > 1:
                    # Compare the current members against their full previous holdings.
                    # A group with unmatched members has no reliable complete movement.
                    cur.execute("""
                        with current_members as (
                          select coalesce(private_group, category) grp, shareholder_id, sum(shares) shares
                          from shareholder_holdings where snapshot_id=%s
                            and coalesce(private_group, category) = any(%s)
                          group by 1,2
                        ), previous_members as (
                          select shareholder_id, sum(shares) shares
                          from shareholder_holdings where snapshot_id=%s group by 1
                        )
                        select c.grp,
                          case when count(*) filter (where p.shareholder_id is null) = 0
                            then sum(c.shares-p.shares) else null end,
                          case when count(*) filter (where p.shareholder_id is null) = 0
                            then sum(greatest(c.shares-p.shares, 0)) else null end,
                          case when count(*) filter (where p.shareholder_id is null) = 0
                            then sum(greatest(p.shares-c.shares, 0)) else null end
                        from current_members c left join previous_members p using (shareholder_id)
                        group by c.grp
                    """, (lid, valid_groups, pid_))
                    member_changes = {grp: (net, inc, dec) for grp, net, inc, dec in cur.fetchall()}
        # Only return groups that exist in the private_groups table.
        valid_set = set(valid_groups)
        return {"groups": [{"name": g, "previous": float(pv or 0), "current": float(cv or 0),
                             "prevPct": round(float(pv or 0) / float(ptot) * 100, 4) if ptot else None,
                             "currPct": round(float(cv or 0) / float(ltot) * 100, 4) if ltot else None,
                             "membersCount": int(mc or 0),
                             "matchedPrevious": matched_previous_totals.get(g),
                             "memberComparisonDate": prior_date,
                             "memberHoldingChange": float(member_changes[g][0]) if member_changes.get(g) and member_changes[g][0] is not None else None,
                             "memberIncreases": float(member_changes[g][1]) if member_changes.get(g) and member_changes[g][1] is not None else None,
                             "memberDecreases": float(member_changes[g][2]) if member_changes.get(g) and member_changes[g][2] is not None else None}
                            for g, pv, cv, mc in rows if g in valid_set]}
    return _cached("groups", 300, _fetch, tags={"groups", "dashboard"})


def db_group_detail(name):
    # Guard: only approved groups in private_groups may be detailled.
    # Unapproved names (e.g. HUF, Body Corporate, Resident Individuals-Huf)
    # must not leak as groups.
    with db_connect() as conn:
        with conn.cursor() as cur, conn.cursor() as pins, conn.cursor() as dates, conn.cursor() as approved:
            with conn.pipeline():
                dates.execute(_LATEST_SQL)
                approved.execute("select 1 from private_groups where name=%s", (name,))
                cur.execute(
                    f"with dates as ({_LATEST_SQL}), curr_h as ("
                    "  select shareholder_id, sum(shares) as cur_s from shareholder_holdings "
                    "  where snapshot_id=(select id from dates order by reporting_date desc limit 1) and coalesce(private_group, category)=%s group by 1"
                    "), prev_h as ("
                    "  select shareholder_id, sum(shares) as prev_s from shareholder_holdings "
                    "  where snapshot_id=(select id from dates order by reporting_date desc limit 1 offset 1) and coalesce(private_group, category)=%s group by 1"
                    ") "
                    "select s.display_name, s.canonical_norm, p.prev_s, c.cur_s, "
                    "coalesce((select string_agg(distinct i.id_value, ', ') from shareholder_identifiers i "
                    "where i.shareholder_id=s.id and i.id_type='pan'),'') "
                    "from curr_h c "
                    "join shareholders s on s.id=c.shareholder_id "
                    "left join prev_h p on p.shareholder_id=c.shareholder_id "
                    "order by c.cur_s desc", (name, name))
                pins.execute("""select s.canonical_norm from private_members m join shareholders s on s.id=m.shareholder_id
                    where m.pinned and m.private_group_id=(select id from private_groups where name=%s)""",(name,))
            snaps = dates.fetchall()
            if not snaps or not approved.fetchone():
                return {"name": name, "previousDate": None, "reportingDate": None, "members": []}
            _, ldate, _, ltot, _ = snaps[0]
            has_previous = len(snaps) > 1
            pdate, ptot = (snaps[1][1],snaps[1][3]) if has_previous else (None,None)
            member_rows = cur.fetchall()
            archive_date, archive_total, archive_matches = _historical_account_balances(
                ldate, [(key,nm,cv,pan) for nm,key,pv,cv,pan in member_rows]) if not has_previous else (None,None,{})
            if archive_date:
                pdate = __import__("datetime").date.fromisoformat(archive_date)
                ptot = archive_total
            pinned_keys = {r[0] for r in pins.fetchall()}
            members = []
            for nm, key, pv, cv, pan in member_rows:
                # pv from LEFT JOIN: NULL means absent from previous snapshot
                archive_match = not has_previous and key in archive_matches
                in_prev = (has_previous and pv is not None) or archive_match
                prev_v = float(archive_matches[key]) if archive_match else (float(pv) if in_prev else None)
                if not in_prev and not has_previous:
                    membership = "Current"
                elif not in_prev:
                    membership = "New member"
                elif float(cv) > prev_v:
                    membership = "Increased"
                elif float(cv) < prev_v:
                    membership = "Decreased"
                else:
                    membership = "Unchanged"
                members.append({
                    "key": key, "name": nm, "pan": pan or "", "pinned": key in pinned_keys,
                    "previous": prev_v, "current": float(cv),
                    "change": (float(cv) - prev_v) if prev_v is not None else None,
                    "prevPct": round(prev_v / float(ptot) * 100, 4) if (prev_v is not None and ptot) else None,
                    "currPct": round(float(cv) / float(ltot) * 100, 4) if ltot else None,
                    "membership": membership,
                    "identity": ("Account matched" if archive_match else "Snapshot matched") if in_prev else ("New - verify" if has_previous else "No unique match"),
                })
    return {"name": name, "previousDate": _fmt_date(pdate) if pdate else None, "reportingDate": _fmt_date(ldate),
            "members": members, "comparisonSource": "account" if archive_date else "register"}


def _remove_member_from_group(key, group, administrator="Aditya Kanoria"):
    """Move a group's latest-snapshot holding back to Public and audit it."""
    import psycopg as _pg
    url = os.environ.get("DATABASE_URL")
    if not url:
        return 503, {"ok": False, "error": "DATABASE_URL not configured"}
    key, group = str(key or "").strip(), str(group or "").strip()
    if not key or not group:
        return 400, {"ok": False, "error": "Member and group are required"}
    try:
        with _pg.connect(url, connect_timeout=20) as conn:
            with conn.cursor() as cur:
                cur.execute("select pg_advisory_xact_lock(72701024)")
                cur.execute(
                    "create table if not exists classification_changes ("
                    "id uuid primary key default gen_random_uuid(), shareholder_id uuid not null, "
                    "snapshot_id uuid not null, previous_category text, previous_private_group text, "
                    "new_group text not null, shares numeric not null, administrator text not null, "
                    "source text not null default 'member_ui', created_at timestamptz not null default now())")
                cur.execute("select id, total_shares from benpos_snapshots where snapshot_kind='register' order by reporting_date desc limit 1")
                snap = cur.fetchone()
                if not snap:
                    return 404, {"ok": False, "error": "No register snapshot found"}
                snapshot_id, total_shares = snap
                cur.execute("select name from private_groups where name=%s", (group,))
                if not cur.fetchone():
                    return 404, {"ok": False, "error": "Private group not found"}
                cur.execute("select id, display_name from shareholders where canonical_norm=%s", (key,))
                holder = cur.fetchone()
                if not holder:
                    return 404, {"ok": False, "error": "Shareholder not found"}
                shareholder_id, display_name = holder
                cur.execute(
                    "select category, holding_mode, shares from shareholder_holdings "
                    "where snapshot_id=%s and shareholder_id=%s and private_group=%s for update",
                    (snapshot_id, shareholder_id, group))
                holdings = cur.fetchall()
                if not holdings:
                    return 404, {"ok": False, "error": "Member is not assigned to this group in the latest report"}
                cur.execute("""insert into private_members(shareholder_id,private_group_id) values (%s,null)
                    on conflict(shareholder_id) do update set private_group_id=null,updated_at=now()""",(shareholder_id,))
                moved = sum(float(r[2]) for r in holdings)
                for category, mode, shares in holdings:
                    cur.execute(
                        "select shares from shareholder_holdings where snapshot_id=%s and shareholder_id=%s "
                        "and category='Public' and holding_mode=%s for update",
                        (snapshot_id, shareholder_id, mode))
                    public_row = cur.fetchone()
                    new_shares = float(shares) + (float(public_row[0]) if public_row else 0)
                    pct = round(new_shares / float(total_shares) * 100, 6) if total_shares else None
                    if public_row:
                        cur.execute(
                            "update shareholder_holdings set shares=%s, ownership_pct=%s where snapshot_id=%s "
                            "and shareholder_id=%s and category='Public' and holding_mode=%s",
                            (new_shares, pct, snapshot_id, shareholder_id, mode))
                        cur.execute(
                            "delete from shareholder_holdings where snapshot_id=%s and shareholder_id=%s and category=%s and holding_mode=%s",
                            (snapshot_id, shareholder_id, category, mode))
                    else:
                        cur.execute(
                            "update shareholder_holdings set category='Public', private_group=NULL, ownership_pct=%s "
                            "where snapshot_id=%s and shareholder_id=%s and category=%s and holding_mode=%s",
                            (pct, snapshot_id, shareholder_id, category, mode))
                    cur.execute(
                        "insert into classification_changes(shareholder_id,snapshot_id,previous_category,previous_private_group,new_group,shares,administrator,source) "
                        "values (%s,%s,%s,%s,'Public',%s,%s,'remove_member_ui')",
                        (shareholder_id, snapshot_id, category, group, shares, administrator))
            conn.commit()
        return 200, {"ok": True, "group": group, "name": display_name, "sharesMoved": moved}
    except _pg.errors.UniqueViolation:
        return 409, {"ok": False, "error": "Could not return this holding to Public because a matching holding already exists"}
    except Exception as e:  # noqa: BLE001
        return 503, {"ok": False, "error": f"Could not remove member: {str(e)[:180]}"}


_historical_index_lock = __import__("threading").Lock()


def _ensure_historical_index(db):
    """Refresh the account and name index when staged reports change."""
    import hashlib
    with _historical_index_lock:
        db.execute("create table if not exists historical_index_meta (report_count integer not null)")
        db.execute("create table if not exists historical_accounts (id text primary key,source text,dp text,folio text,name text,pan text,last_date text,last_shares integer,ambiguous integer)")
        db.execute("create table if not exists historical_account_names (account_id text not null,name text not null,primary key(account_id,name))")
        count = db.execute("select count(*) from reports").fetchone()[0]
        old = db.execute("select report_count from historical_index_meta").fetchone()
        if old and old[0]==count:
            return
        rows=db.execute("""with last as (
          select source,dp,folio,max(date) last_date from holdings where folio<>'' group by source,dp,folio)
          select l.source,l.dp,l.folio,h.name,h.pan,l.last_date,h.shares,
          (select count(*) from holdings d where d.date=l.last_date and d.source=l.source and d.dp=l.dp and d.folio=l.folio)
          from last l join holdings h on h.source=l.source and h.dp=l.dp and h.folio=l.folio and h.date=l.last_date
          group by l.source,l.dp,l.folio""").fetchall()
        identities={(src,dp,folio):hashlib.sha256(('|'.join((src,dp,folio))).encode()).hexdigest()
                    for src,dp,folio,*_ in rows}
        names=db.execute("select distinct source,dp,folio,name from holdings where folio<>'' and name<>''").fetchall()
        db.execute("delete from historical_account_names")
        db.execute("delete from historical_accounts")
        db.executemany("insert into historical_accounts values (?,?,?,?,?,?,?,?,?)",
          [(identities[(src,dp,folio)],src,dp,folio,name,pan,day,shares,1 if n>1 else 0)
           for src,dp,folio,name,pan,day,shares,n in rows])
        db.executemany("insert or ignore into historical_account_names values (?,?)",
          [(identities[(src,dp,folio)],name) for src,dp,folio,name in names])
        db.execute("create index if not exists historical_names_name on historical_account_names(name)")
        db.execute("delete from historical_index_meta")
        db.execute("insert into historical_index_meta values (?)",(count,))
        db.commit()


def _historical_search(q, current_date):
    import sqlite3
    from pathlib import Path
    archive = Path(__file__).resolve().parent.parent / "output" / "2026-bo-staging.sqlite3"
    if not archive.is_file():
        return []
    with sqlite3.connect(str(archive)) as db:
        _ensure_historical_index(db)
        if not db.execute("select 1 from reports where date=?", (str(current_date),)).fetchone():
            return []
        # Only accounts with a reliable last row and no row in the latest report.
        safe = q.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        rows = db.execute("""
          select a.id,a.name,a.last_date from historical_accounts a
          where a.ambiguous=0 and exists
              (select 1 from historical_account_names an where an.account_id=a.id and an.name like ? escape '!')
            and a.last_date < ?
            and not exists(select 1 from holdings h where h.date=? and h.source=a.source
                           and h.dp=a.dp and h.folio=a.folio)
          order by case when upper(a.name)=upper(?) then 0 when upper(a.name) like upper(?) escape '!' then 1 else 2 end,
                   a.name,a.last_date desc limit 50
        """, ('%' + safe + '%',str(current_date),str(current_date),q,safe+'%')).fetchall()
    return [dict(key="HIST2026:"+aid,name=name,classification="Historical record",privateGroup=None,
                 physicalShares=None,dematShares=None,shares=None,date=_holder_label(last),
                 present=False,lastSeen=_holder_label(last)) for aid,name,last in rows]


def _historical_profile(key, part):
    import sqlite3
    from pathlib import Path
    from datetime import date
    if not re.fullmatch(r"HIST2026:[0-9a-f]{64}",key):
        return None
    archive=Path(__file__).resolve().parent.parent / "output" / "2026-bo-staging.sqlite3"
    if not archive.is_file():
        return None
    with sqlite3.connect(str(archive)) as db:
        _ensure_historical_index(db)
        row=db.execute("select source,dp,folio,name,pan,last_date,last_shares,ambiguous from historical_accounts where id=?", (key[9:],)).fetchone()
        if not row: return None
        source,dp,folio,name,pan,last,lastshares,ambiguous=row
        matches=db.execute("""select r.date,r.total,count(h.row_num),min(h.shares),min(h.pan)
            from reports r left join holdings h on h.date=r.date and h.source=? and h.dp=? and h.folio=?
            where strftime('%w',r.date)='5' group by r.date,r.total order by r.date""",
            (source,dp,folio)).fetchall()
    if part=="trajectory":
        snapshots=[]
        for day,total,n,shares,record_pan in matches:
            good=n==1 and not (pan and record_pan and pan!=record_pan)
            snapshots.append(dict(snapshot=day,label=_holder_label(day),present=good,
                shares=int(shares) if good else None,pct=round(shares*100/total,4) if good and total else None,
                physical_shares=int(shares) if good and source=="PHYSICAL" else 0 if good else None,
                demat_shares=int(shares) if good and source!="PHYSICAL" else 0 if good else None,
                category="Historical account" if good else "Not matched",nameOnly=False))
        return dict(key=key,name=name,snapshots=snapshots,weeklySeries=None,exceptions=[])
    if part in ("movements","grouphistory"):
        return dict(key=key,movements=[],groupHistory=[])
    matched_days=[r[0] for r in matches if r[2]==1 and not (pan and r[4] and pan!=r[4])]
    return dict(key=key,name=name,namesSeen=[name],idents={"pan":[pan] if pan else [],"dpId":[],"folio":[]},
        identifiers={"pan":[pan] if pan else [],"dpId":[],"folio":[]},classification="Historical record",
        privateGroup=None,status="Not in latest report",firstAppearance=_holder_label(matched_days[0]) if matched_days else "-",
        physicalShares=None,dematShares=None,totalShares=None,categoryHoldings={},currentLabel=None,
        previousShares=None,previousLabel=None,netChange=None,pct=None,exceptions=[],
        historicalOnly=True,lastSeen=_holder_label(last),lastRecordedShares=int(lastshares))


def db_search(q):
    q = (q or "").strip()
    if not q:
        return {"results": []}
    like = f"%{q}%"

    def _fetch():
        with db_connect() as conn:
            with conn.cursor() as cur:
                with conn.cursor() as groups:
                    with conn.pipeline():
                        groups.execute("select name from private_groups")
                        # Return Physical/Demat bifurcation per shareholder.
                        # Physical Shareholder category is tracked separately from Demat (all other categories).
                        cur.execute(
                            "select s.canonical_norm, s.display_name, latest.reporting_date, "
                            "coalesce(sum(h.shares) filter (where h.category = 'Physical Shareholder'),0) as phys_shares, "
                            "coalesce(sum(h.shares) filter (where h.category <> 'Physical Shareholder'),0) as demat_shares, "
                            "coalesce(sum(h.shares),0) as tot_shares, "
                            "bool_or(h.shareholder_id is not null) as present, "
                            "max(coalesce(h.private_group, h.category)) filter (where h.category = 'Physical Shareholder') as phys_cat, "
                            "max(coalesce(h.private_group, h.category)) filter (where h.category <> 'Physical Shareholder') as demat_cat "
                            "from shareholders s cross join (select id,reporting_date from benpos_snapshots where snapshot_kind='register' order by reporting_date desc limit 1) latest "
                            "left join shareholder_holdings h "
                            "on h.snapshot_id=latest.id and h.shareholder_id=s.id "
                            "where s.display_name ilike %s or s.canonical_name ilike %s "
                            "or exists (select 1 from shareholder_aliases a where a.shareholder_id=s.id and a.alias_name ilike %s) "
                            "group by s.canonical_norm, s.display_name, latest.reporting_date "
                            "order by case when lower(s.display_name)=lower(%s) then 0 "
                            "when lower(s.display_name) like lower(%s) then 1 else 2 end, s.display_name limit 12",
                            (like, like, like, q, q + "%"))
                    valid_groups = {g for g, in groups.fetchall()}
                rows = cur.fetchall()
        out = []
        for k, nm, ldate, phys, demat, tot, present, phys_cat, demat_cat in rows:
            classification = "Public"
            private_group = None
            # Use category as classification (private group) only if it is one
            # of the 23 authorized groups in private_groups.
            cat = phys_cat if phys_cat else demat_cat
            if cat and cat in valid_groups:
                classification = cat
                private_group = cat
            elif cat:
                classification = cat
            out.append({"key": k, "name": nm, "classification": classification, "privateGroup": private_group,
                        "physicalShares": float(phys) if phys else 0,
                        "dematShares": float(demat) if demat else 0,
                        "shares": float(tot) if tot else 0,
                        "date": _fmt_date(ldate), "present": bool(present)})
        current_date = ldate if rows else None
        if current_date is None:
            with db_connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(_LATEST_SQL)
                    current_date = cur.fetchone()[1]
        historical = _historical_search(q, current_date)
        out.extend(historical)
        out.sort(key=lambda x: (0 if x["name"].casefold()==q.casefold() else 1 if x["name"].casefold().startswith(q.casefold()) else 2, x["present"] is False, x["name"].casefold()))
        return {"results": out[:50]}
    return _cached("search:" + q, 120, _fetch, tags={"search", "dashboard"})


_MOVE_TYPES = {"first_appearance": "First appearance", "increased": "Increased", "decreased": "Decreased",
               "unchanged": "No change", "new": "Newly appeared", "exited": "No longer appearing",
               "returned_after_absence": "Returned after absence"}

_SID_SUB = "(select id from shareholders where canonical_norm=%s)"


def _holder_label(datestr):
    return _fmt_date(__import__("datetime").date.fromisoformat(datestr))


def _shareholder_trajectory(key):
    """Snapshots series + weekly series + exceptions for one holder.

    One pipeline batch: shareholder lookup, per-snapshot presence/shares
    (restricted to this holder's holding rows via the (shareholder, snapshot)
    index), exceptions. ~3 statements, 1 round-trip batch.
    """
    with db_connect() as conn:
        curs = [conn.cursor() for _ in range(4)]
        try:
            with conn.pipeline():
                curs[0].execute(
                    "select id, display_name, canonical_name from shareholders where canonical_norm=%s", (key,))
                curs[1].execute(
                    "select s.id, s.reporting_date, s.total_shares, s.snapshot_kind, "
                    "coalesce(h.tot,0), coalesce(h_phys.tot,0), coalesce(h_demat.tot,0), "
                    "case when h.snapshot_id is not null then 1 else 0 end "
                    "from benpos_snapshots s left join "
                    f"(select snapshot_id, sum(shares) as tot from shareholder_holdings "
                    f"where shareholder_id={_SID_SUB} group by 1) h on h.snapshot_id=s.id "
                    "left join (select snapshot_id, sum(shares) as tot from shareholder_holdings "
                    f"where shareholder_id={_SID_SUB} and holding_mode='Physical' group by 1) h_phys on h_phys.snapshot_id=s.id "
                    "left join (select snapshot_id, sum(shares) as tot from shareholder_holdings "
                    f"where shareholder_id={_SID_SUB} and holding_mode='Demat' group by 1) h_demat on h_demat.snapshot_id=s.id "
                    "order by s.reporting_date", (key, key, key))
                curs[2].execute(
                    "select exception_type, detail from identity_exceptions where shareholder_id=" + _SID_SUB +
                    " union all select exception_type, detail from identity_exceptions "
                    "where lower(name)=(select display_name from shareholders where canonical_norm=%s)",
                    (key, key))
                curs[3].execute("""select t.reporting_date,sum(t.shares),
                    (select case when count(*)=1 then max(h.shares) end
                     from seai_trajectory_history h where h.reporting_date=t.reporting_date
                     and h.holder_name=(select upper(trim(display_name)) from shareholders where canonical_norm=%s)
                     and (select count(*) from shareholders where upper(trim(display_name))=(select upper(trim(display_name)) from shareholders where canonical_norm=%s))=1)
                    from seai_reported_totals t where not exists
                    (select 1 from benpos_snapshots b where b.reporting_date=t.reporting_date and b.snapshot_kind='register')
                    group by t.reporting_date order by 1""",(key,key))
            row = curs[0].fetchone()
            snap_rows = curs[1].fetchall()
            exc_rows = curs[2].fetchall()
            history=curs[3].fetchall()
        finally:
            for _c in curs:
                try:
                    _c.close()
                except Exception:
                    pass
    if not row:
        return None
    snaps, weekly = [], []
    for day,total,balance in history:
        snaps.append(dict(snapshot=str(day),label=_fmt_date(day),present=balance is not None,
                          shares=int(balance) if balance is not None else None,
                          pct=float(balance*100/total) if balance is not None else None,
                          physical_shares=None,demat_shares=None,category="Unverified name match",nameOnly=True))
    # Historical BO archive is separate from the current register. Match only
    # unique depository accounts, and leave absent or ambiguous accounts blank.
    import sqlite3
    from pathlib import Path
    from datetime import datetime
    archive = Path(__file__).resolve().parent.parent / "output" / "2026-bo-staging.sqlite3"
    account_row = re.search(r"\|BO_ROW:(\d+)$", key)
    if archive.is_file() and account_row:
        with sqlite3.connect(str(archive)) as history_db:
            current_date = str(max(r[1] for r in snap_rows))
            match = history_db.execute(
                "select source,dp,folio from holdings where date=? and row_num=?",
                (current_date, int(account_row.group(1)))).fetchone()
            if match and match[0] in ("CDSL", "NSDL") and match[2]:
                hits = history_db.execute("""
                    select h.date, count(*), min(h.shares), max(r.total)
                    from holdings h join reports r on r.date=h.date
                    where h.source=? and h.dp=? and h.folio=?
                    and strftime('%w',h.date)='5'
                    group by h.date order by h.date
                """, match).fetchall()
                unique_current = any(d == current_date and count == 1 for d,count,_,_ in hits)
                if unique_current:
                    # Converted Saturday workbooks duplicate Friday reports and rely on names.
                    snaps = [entry for entry in snaps if entry.get("label") not in ("05-Dec-2026","12-Dec-2026")]
                    existing_dates = {str(r[1]) for r in snap_rows}
                    for date, count, balance, total in hits:
                        if count != 1 or date in existing_dates:
                            continue
                        report_date = datetime.strptime(date, "%Y-%m-%d").date()
                        snaps.append(dict(snapshot=date,label=_fmt_date(report_date),present=True,
                            shares=int(balance), pct=round(balance*100/total,4) if total else None,
                            physical_shares=0,demat_shares=int(balance),category="BO account match",
                            nameOnly=False))
    snaps.sort(key=lambda entry: datetime.strptime(entry["label"], "%d-%b-%Y"))
    for snap_id, rdate, tot, kind, tot_sh, phys_sh, demat_sh, present in snap_rows:
        present = bool(present)
        tot_v = float(tot_sh) if present else None
        entry = {"snapshot": str(snap_id), "label": _fmt_date(rdate), "present": present,
                 "shares": tot_v,
                 "physical_shares": float(phys_sh) if present else None,
                 "demat_shares": float(demat_sh) if present else None,
                 "pct": round(float(tot_sh) / float(tot) * 100, 4) if (present and tot) else None,
                 "category": kind}
        snaps.append(entry)
        if kind == "holder_series" and present:
            weekly.append({"date": entry["label"], "shares": entry["shares"]})
    return {"key": key, "name": row[1], "snapshots": snaps,
            "weeklySeries": weekly if weekly else None,
            "exceptions": [{"type": t, "detail": d} for t, d in exc_rows]}


def _shareholder_movements(key):
    """All movements for one holder (indexed by shareholder, snapshot)."""
    with db_connect() as conn:
        curs = [conn.cursor() for _ in range(2)]
        try:
            with conn.pipeline():
                curs[0].execute("select id from shareholders where canonical_norm=%s", (key,))
                curs[1].execute(
                    "select s.reporting_date::text, m.movement_type, m.current_shares, m.difference "
                    "from shareholder_movements m join benpos_snapshots s on s.id=m.snapshot_id "
                    f"where m.shareholder_id={_SID_SUB} order by s.reporting_date", (key,))
            row = curs[0].fetchone()
            move_rows = curs[1].fetchall()
        finally:
            for _c in curs:
                try:
                    _c.close()
                except Exception:
                    pass
    if not row:
        return None
    movements = [{"date": str(rd)[:11] if rd else rd,
                  "type": _MOVE_TYPES.get(mt, mt), "shares": float(cs) if cs is not None else None,
                  "change": float(df) if df is not None else None}
                 for rd, mt, cs, df in move_rows]
    return {"key": key, "movements": movements}


def _shareholder_grouphistory(key):
    """Per-snapshot individual vs group totals for this holder's groups.

    Group totals are restricted to snapshots where the holder is present and
    to the holder's own group(s) — no scan over all snapshots/groups.
    """
    holder_sql = (
        "select s.id::text, s.reporting_date::text, coalesce(h.private_group, h.category) as cat, "
        "sum(h.shares) as individual "
        "from shareholder_holdings h join benpos_snapshots s on s.id=h.snapshot_id "
        f"where h.shareholder_id={_SID_SUB} and s.snapshot_kind='register' "
        "group by 1,2,3 order by 2")
    totals_sql = (
        "with hc as ("
        "  select distinct coalesce(h.private_group, h.category) as cat "
        "  from shareholder_holdings h join benpos_snapshots s on s.id=h.snapshot_id "
        f"  where h.shareholder_id={_SID_SUB} and s.snapshot_kind='register'"
        "), ps as ("
        "  select distinct h.snapshot_id "
        "  from shareholder_holdings h join benpos_snapshots s on s.id=h.snapshot_id "
        f"  where h.shareholder_id={_SID_SUB} and s.snapshot_kind='register'"
        ") "
        "select s.id::text, coalesce(h.private_group, h.category) as cat, sum(h.shares) "
        "from shareholder_holdings h join benpos_snapshots s on s.id=h.snapshot_id "
        "where s.snapshot_kind='register' and h.snapshot_id in (select snapshot_id from ps) "
        "and coalesce(h.private_group, h.category) in (select cat from hc) "
        "group by 1,2")
    with db_connect() as conn:
        curs = [conn.cursor() for _ in range(3)]
        try:
            with conn.pipeline():
                curs[0].execute("select id from shareholders where canonical_norm=%s", (key,))
                curs[1].execute(holder_sql, (key,))
                curs[2].execute(totals_sql, (key, key))
            row = curs[0].fetchone()
            holder_rows = curs[1].fetchall()
            gt = {(str(sid_), cat): float(v) for sid_, cat, v in curs[2].fetchall()}
        finally:
            for _c in curs:
                try:
                    _c.close()
                except Exception:
                    pass
    if not row:
        return None
    gh = [{"snapshot": sid_, "label": _holder_label(datestr), "category": cat,
           "groupShares": gt.get((sid_, cat), 0.0), "individual": float(ind)}
          for sid_, datestr, cat, ind in holder_rows]
    return {"key": key, "groupHistory": gh}


def db_shareholder(key, part="all"):
    if str(key).startswith("HIST2026:"):
        return _historical_profile(key, part)
    """
    part="summary"/"all": latest weekly snapshot only with Physical/Demat
    bifurcation. Does NOT load historical archive data.
    part="trajectory"/"movements"/"grouphistory": one profile section each,
    fetched independently by the frontend concurrently.
    part="history": legacy combined payload (merge of the three sections).
    """
    if part == "trajectory":
        return _cached(f"shareholder:trajectory:{key}", 300,
                       lambda: _shareholder_trajectory(key), tags={"shareholder", "dashboard"})
    if part == "movements":
        return _cached(f"shareholder:movements:{key}", 300,
                       lambda: _shareholder_movements(key), tags={"shareholder", "dashboard"})
    if part == "grouphistory":
        return _cached(f"shareholder:grouphistory:{key}", 300,
                       lambda: _shareholder_grouphistory(key), tags={"shareholder", "dashboard"})
    if part == "history":
        return _cached(f"shareholder:history:{key}", 300,
                       lambda: db_shareholder_history(key), tags={"shareholder", "history"})

    def _fetch():
        # ONE mega-statement for the profile core (shareholder + latest +
        # previous snapshots, identifiers, aliases, category bifurcation,
        # previous-week total, exceptions) instead of 7 sequential round
        # trips. part="all" adds latest-week movements as a second statement
        # in the same pipeline batch. Output shape is unchanged.
        mega_sql = (
            "with sh as (select * from shareholders where canonical_norm=%s), "
            "ls as (select * from benpos_snapshots where snapshot_kind='register' "
            "       order by reporting_date desc limit 1), "
            "ps as (select * from benpos_snapshots where snapshot_kind='register' "
            "       and reporting_date < (select reporting_date from ls) "
            "       order by reporting_date desc limit 1) "
            "select sh.id, sh.display_name, sh.canonical_name, sh.pan, sh.status, "
            "sh.first_seen_date, sh.last_seen_date, "
            "ls.id, ls.reporting_date, ls.total_shares, ls.validation_status, "
            "coalesce((select json_agg(json_build_object('t', i.id_type, 'v', i.id_value) "
            "                    order by i.id_type, i.id_value) "
            "           from shareholder_identifiers i where i.shareholder_id=sh.id), '[]'::json), "
            "coalesce((select array_agg(a.alias_name order by a.alias_name) "
            "           from shareholder_aliases a where a.shareholder_id=sh.id), ARRAY[]::text[]), "
            "coalesce((select json_object_agg(c.category, c.shares) from "
            "           (select h.category, sum(h.shares) as shares from shareholder_holdings h "
            "            where h.snapshot_id=ls.id and h.shareholder_id=sh.id group by h.category) c), "
            "          '{}'::json), "
            "(select sum(h.shares) from shareholder_holdings h, ps "
            "           where h.snapshot_id=ps.id and h.shareholder_id=sh.id), "
            "(select reporting_date from ps), "
            "coalesce((select json_agg(json_build_object('t', e.exception_type, 'd', e.detail) "
            "                    order by e.exception_type, e.detail) "
            "           from (select exception_type, detail from identity_exceptions "
            "                 where shareholder_id=sh.id "
            "                 union all "
            "                 select exception_type, detail from identity_exceptions "
            "                 where lower(name)=lower(sh.display_name)) e), '[]'::json) "
            "from sh, ls")
        move_sql = (
            "select s.reporting_date::text, m.movement_type, m.current_shares, m.difference "
            "from shareholder_movements m join benpos_snapshots s on s.id=m.snapshot_id "
            f"where m.shareholder_id={_SID_SUB} and s.snapshot_kind='register' "
            "and s.reporting_date=(select max(reporting_date) from benpos_snapshots "
            "where snapshot_kind='register') order by s.reporting_date")
        with db_connect() as conn:
            if part == "summary":
                curs = [conn.cursor(),conn.cursor()]
                try:
                    with conn.pipeline():
                        curs[0].execute(mega_sql, (key,))
                        curs[1].execute("SELECT name FROM private_groups")
                    valid_groups = {g for g, in curs[1].fetchall()}
                    row = curs[0].fetchone()
                    _move_rows = []
                finally:
                    for cursor in curs: cursor.close()
            else:
                curs = [conn.cursor() for _ in range(2)]
                try:
                    with conn.pipeline():
                        curs[0].execute(mega_sql, (key,))
                        curs[1].execute(move_sql, (key,))
                    row = curs[0].fetchone()
                    _move_rows = curs[1].fetchall()
                finally:
                    for _c in curs:
                        try:
                            _c.close()
                        except Exception:
                            pass
            if not row:
                return None
            (sid, disp, canon, pan0, status0, first_seen, last_seen,
             lid, ldate, ltot, lval, idents_json, aliases, cat_json,
             prev_shares_raw, prev_date_raw, exceptions_json) = row
            idents = {"pan": [], "dpId": [], "folio": []}
            for rec in (idents_json or []):
                t, v = rec.get("t"), rec.get("v")
                if t == "pan": idents["pan"].append(v)
                elif t == "dp_id": idents["dpId"].append(v)
                elif t == "folio": idents["folio"].append(v)
                elif t == "client_id": idents["dpId"].append(v)
            if pan0 and pan0 not in idents["pan"]:
                idents["pan"].append(pan0)
            aliases = list(aliases or [])
            category_holdings = {}
            physical_shares = 0
            demat_shares = 0
            for cat_name, cat_shares_val in (cat_json or {}).items():
                cat_shares_val = float(cat_shares_val)
                category_holdings[cat_name] = cat_shares_val
                if cat_name == "Physical Shareholder":
                    physical_shares += cat_shares_val
                else:
                    demat_shares += cat_shares_val
            total_shares = physical_shares + demat_shares
            pct = round(total_shares / float(ltot) * 100, 4) if ltot else 0
            prev_shares = float(prev_shares_raw) if prev_shares_raw is not None else None
            prev_date = _fmt_date(prev_date_raw) if prev_date_raw else None
            if prev_shares is None and ldate:
                archive_date, _, balances = _historical_account_balances(
                    ldate, [(key, disp, total_shares, ",".join(idents["pan"]))])
                if key in balances:
                    prev_shares = float(balances[key])
                    prev_date = _fmt_date(__import__("datetime").date.fromisoformat(archive_date))

            # Load the 23 authorized group names from private_groups as the
            # single source of truth for classification.
            if part != "summary":
                with conn.cursor() as _vg_cur:
                    _vg_cur.execute("SELECT name FROM private_groups")
                    valid_groups = {r[0] for r in _vg_cur.fetchall()}

            movements = [{"date": str(rd)[:11] if rd else rd,
                          "type": _MOVE_TYPES.get(mt, mt),
                          "shares": float(cs) if cs is not None else None,
                          "change": float(df) if df is not None else None}
                         for rd, mt, cs, df in _move_rows]
            exceptions = [{"type": rec.get("t"), "detail": rec.get("d")}
                          for rec in (exceptions_json or [])]

            # Classification: Public/Private independent of Physical/Demat.
            # Use the 23 authorized groups from private_groups as source of truth.
            classification = "Physical Shareholder" if physical_shares and not demat_shares else "Public"
            private_group = None
            # First, check for authorized groups (private groups)
            for cat_name in category_holdings:
                if cat_name in valid_groups:
                    classification = cat_name
                    private_group = cat_name
                    break
            # If no authorized category, check regulatory ones
            if classification == "Public" and private_group is None:
                for cat_name in category_holdings:
                    if cat_name in ("Promoter", "Public", "QIB", "NRI"):
                        classification = cat_name
                        break

            result = {
                "key": key, "name": disp, "namesSeen": sorted(set([disp, canon] + aliases)),
                "idents": idents, "identifiers": idents,
                "classification": classification,
                "privateGroup": private_group,
                "status": "Current shareholder" if category_holdings else "Exited",
                "firstAppearance": _fmt_date(first_seen),
                # Physical/Demat bifurcation
                "physicalShares": physical_shares,
                "dematShares": demat_shares,
                "totalShares": total_shares,
                "categoryHoldings": category_holdings,
                "currentLabel": _fmt_date(ldate),
                "previousShares": prev_shares,
                "previousLabel": prev_date,
                "netChange": (total_shares - prev_shares) if (category_holdings and prev_shares is not None) else None,
                "pct": pct,
                "exceptions": exceptions,
            }
            if part == "summary":
                return result
            # For part="all", also include current week's snapshot data as a single entry
            result["snapshots"] = [{
                "snapshot": str(lid),
                "label": _fmt_date(ldate),
                "present": True,
                "shares": total_shares,
                "pct": pct,
                "category": "Multiple" if len(category_holdings) > 1 else (list(category_holdings.keys())[0] if category_holdings else "-"),
            }]
            result["movements"] = movements
            result["groupHistory"] = []
            result["weeklySeries"] = None
            result["exceptions"] = exceptions
            result["snapshotLabels"] = {str(lid): _fmt_date(ldate)}
            return result
    return _cached(f"shareholder:{part}:{key}", 300, _fetch, tags={"shareholder", "dashboard"})

def db_shareholder_history(key):
    """Legacy combined historical payload: merge of the three section
    endpoints (trajectory + movements + group history). The profile UI now
    loads the sections independently; this remains for API compatibility."""
    t = _shareholder_trajectory(key)
    if t is None:
        return None
    m = _shareholder_movements(key)
    g = _shareholder_grouphistory(key)
    return {"key": key, "name": t["name"], "snapshots": t["snapshots"],
            "weeklySeries": t["weeklySeries"], "exceptions": t["exceptions"],
            "movements": (m or {}).get("movements", []),
            "groupHistory": (g or {}).get("groupHistory", []),
            "snapshotLabels": {e["snapshot"]: e["label"] for e in t["snapshots"]}}


_LATEST_REGISTER = ("(select id from benpos_snapshots where snapshot_kind='register' "
                    "order by reporting_date desc limit 1)")


def db_add_member_search(q):
    """Search ONLY shareholders with a Public Demat holding in the latest
    snapshot. Matches name, PAN, DP ID / demat account identifiers. Missing
    source fields are returned as null (UI shows 'Not available')."""
    q = (q or "").strip()
    if len(q) < 2:
        return {"results": []}
    like = f"%{q}%"

    def _fetch():
        with db_connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select s.canonical_norm, s.display_name, "
                    "coalesce(sum(h.shares),0) as public_shares, "
                    "coalesce((select json_agg(distinct coalesce(h2.private_group, h2.category)) "
                    f"           from shareholder_holdings h2 where h2.snapshot_id={_LATEST_REGISTER} "
                    "           and h2.shareholder_id=s.id and h2.private_group is not null), '[]'::json) as existing_groups, "
                    "l.city, l.state, l.country, "
                    "coalesce(s.pan, (select string_agg(distinct i.id_value, ', ') from shareholder_identifiers i "
                    "                 where i.shareholder_id=s.id and i.id_type='pan')) as pan, "
                    "(select string_agg(distinct i.id_value, ', ') from shareholder_identifiers i "
                    " where i.shareholder_id=s.id and i.id_type in ('dp_id','client_id')) as dp_id, "
                    "(select string_agg(distinct i.id_value, ', ') from shareholder_identifiers i "
                    " where i.shareholder_id=s.id and i.id_type='folio') as folio "
                    "from shareholders s "
                    f"join shareholder_holdings h on h.shareholder_id=s.id and h.snapshot_id={_LATEST_REGISTER} "
                    "and h.category='Public' and h.private_group is null and h.holding_mode='Demat' "
                    "left join shareholder_locations l on l.shareholder_id=s.id and l.snapshot_id=h.snapshot_id "
                    "where s.display_name ilike %s or s.canonical_name ilike %s or s.pan ilike %s "
                    "or exists (select 1 from shareholder_aliases a where a.shareholder_id=s.id and a.alias_name ilike %s) "
                    "or exists (select 1 from shareholder_identifiers i where i.shareholder_id=s.id and i.id_value ilike %s) "
                    "group by s.id, s.canonical_norm, s.display_name, s.pan, l.city, l.state, l.country "
                    "order by s.display_name limit 20",
                    (like, like, like, like, like))
                rows = cur.fetchall()
        return {"results": [
            {"key": k, "name": nm, "classification": "Public",
             "city": city, "state": state, "country": country,
             "pan": pan, "dpId": dp_id, "folio": folio,
             "publicShares": float(pub),
             "existingGroups": list(existing or [])}
            for k, nm, pub, existing, city, state, country, pan, dp_id, folio in rows]}
    return _cached("addsearch:" + q, 60, _fetch, tags={"dashboard"})


def change_group(cur, action, name, target):
    """Apply a confirmed group change without deleting any holding rows."""
    cur.execute("select pg_advisory_xact_lock(72701024)")
    cur.execute("select name from private_groups for update")
    names = {row[0] for row in cur.fetchall()}
    if name not in names or action not in ("rename", "merge", "delete"):
        raise ValueError("Invalid action or group. Refresh the list.")
    cur.execute("insert into private_group_audit(action,group_name,target_name,administrator) values (%s,%s,%s,%s)",
                (action,name,target or None,"Aditya Kanoria"))
    if action == "rename":
        target = " ".join(target.split())
        if not target or len(target)>100 or target.casefold() in {"public","physical","physical shareholder"}:
            raise ValueError("Enter a valid group name.")
        if target == name or any(g.casefold()==target.casefold() for g in names-{name}):
            raise ValueError("Choose a different, unused name.")
        cur.execute("update private_groups set name=%s where name=%s", (target,name))
    else:
        if action == "merge" and (target not in names or target == name):
            raise ValueError("Select a different destination group.")
        if action == "delete":
            target = None
        cur.execute("""update private_members set private_group_id=(select id from private_groups where name=%s),
            updated_at=now() where private_group_id=(select id from private_groups where name=%s)""",(target,name))
        cur.execute("delete from private_groups where name=%s", (name,))
    cur.execute("""update shareholder_holdings set private_group=%s,
        category=coalesce(%s,case when holding_mode='Physical' then 'Physical Shareholder' else 'Public' end)
        where private_group=%s""", (target,target,name))
    return target


def _create_private_group(name, description=""):
    """Create an empty private group; members can be assigned from its detail page."""
    import psycopg as _pg
    url = os.environ.get("DATABASE_URL")
    if not url:
        return 503, {"ok": False, "error": "DATABASE_URL not configured"}
    name = " ".join(str(name or "").split())
    description = str(description or "").strip()
    if not name:
        return 400, {"ok": False, "error": "Enter a group name"}
    if len(name) > 100:
        return 400, {"ok": False, "error": "Group name must be 100 characters or fewer"}
    if len(description) > 500:
        return 400, {"ok": False, "error": "Description must be 500 characters or fewer"}
    try:
        with _pg.connect(url, connect_timeout=20) as conn:
            with conn.cursor() as cur:
                cur.execute("select pg_advisory_xact_lock(72701024)")
                cur.execute("select name from private_groups where lower(name)=lower(%s)", (name,))
                existing = cur.fetchone()
                if existing:
                    return 409, {"ok": False, "error": "A group with this name already exists"}
                cur.execute(
                    "insert into private_groups(name, description) values (%s,%s) returning id::text,name",
                    (name, description or None))
                group_id, saved_name = cur.fetchone()
                cur.execute("insert into private_group_audit(action,group_name,administrator) values ('create',%s,%s)",(saved_name,"Aditya Kanoria"))
            conn.commit()
        return 201, {"ok": True, "id": group_id, "name": saved_name}
    except _pg.errors.UniqueViolation:
        return 409, {"ok": False, "error": "A group with this name already exists"}
    except Exception as e:  # noqa: BLE001
        return 503, {"ok": False, "error": f"Could not create group: {str(e)[:180]}"}


def _add_member_to_group(key, group, administrator, confirm_override):
    """Assign a shareholder's latest-snapshot Public Demat holding to a
    Private Group. Quantity, shareholder identity, Physical rows and all
    historical snapshots are untouched; the holding row is reclassified in
    place (merged into an existing target-group row if one exists, so the
    (snapshot, shareholder, category) grain is never violated and no holding
    is duplicated). Returns (http_status, payload)."""
    import psycopg as _pg
    url = os.environ.get("DATABASE_URL")
    if not url:
        return 503, {"ok": False, "error": "DATABASE_URL not configured"}
    administrator = (administrator or "").strip() or "Aditya Kanoria"
    group = (group or "").strip()
    if not key or not group:
        return 400, {"ok": False, "error": "key and group are required"}
    try:
        with _pg.connect(url, connect_timeout=20) as conn:
            with conn.cursor() as cur:
                cur.execute("select pg_advisory_xact_lock(72701024)")
                cur.execute(
                    "create table if not exists classification_changes ("
                    "id uuid primary key default gen_random_uuid(), "
                    "shareholder_id uuid not null, snapshot_id uuid not null, "
                    "previous_category text, previous_private_group text, "
                    "new_group text not null, shares numeric not null, "
                    "administrator text not null, source text not null default 'add_member_ui', "
                    "created_at timestamptz not null default now())")
                cur.execute(
                    "select id, reporting_date, total_shares from benpos_snapshots "
                    "where snapshot_kind='register' order by reporting_date desc limit 1")
                snap = cur.fetchone()
                if not snap:
                    return 404, {"ok": False, "error": "No register snapshot found"}
                lid, ldate, ltot = snap
                cur.execute("select id, display_name from shareholders where canonical_norm=%s", (key,))
                row = cur.fetchone()
                if not row:
                    return 404, {"ok": False, "error": "shareholder not found"}
                sid, disp = row
                cur.execute(
                    "select name from private_groups", ())
                valid_groups = {r[0] for r in cur.fetchall()}
                if group not in valid_groups:
                    return 400, {"ok": False, "error": f"Unknown Private Group: {group}"}
                cur.execute(
                    "select category, private_group, holding_mode, shares from shareholder_holdings "
                    "where snapshot_id=%s and shareholder_id=%s for update", (lid, sid))
                hrows = cur.fetchall()
                public_rows = [r for r in hrows
                               if r[0] == "Public" and r[1] is None and r[2] == "Demat"]
                if not public_rows:
                    return 409, {"ok": False,
                                 "error": "Shareholder has no Public Demat holding in the latest snapshot to assign"}
                existing_groups = sorted({r[1] for r in hrows if r[1] is not None})
                if existing_groups and group not in existing_groups and not confirm_override:
                    return 409, {"ok": False, "requiresConfirmation": True,
                                 "error": "Shareholder already belongs to another Private Group: "
                                          + ", ".join(existing_groups),
                                 "currentGroups": existing_groups}
                def _pct(sh):
                    return round(float(sh) / float(ltot) * 100, 6) if ltot else None
                target_row = next((r for r in hrows
                                   if r[0] == group and r[1] == group and r[2] == "Demat"), None)
                moved = float(sum(r[3] for r in public_rows))
                if target_row is not None:
                    new_shares = float(target_row[3]) + moved
                    cur.execute(
                        "update shareholder_holdings set shares=%s, ownership_pct=%s "
                        "where snapshot_id=%s and shareholder_id=%s and category=%s",
                        (new_shares, _pct(new_shares), lid, sid, group))
                    for _cat, _priv, _mode, _sh in public_rows:
                        cur.execute(
                            "delete from shareholder_holdings where snapshot_id=%s "
                            "and shareholder_id=%s and category=%s", (lid, sid, _cat))
                        cur.execute(
                            "insert into classification_changes(shareholder_id, snapshot_id, "
                            "previous_category, previous_private_group, new_group, shares, administrator) "
                            "values (%s,%s,%s,%s,%s,%s,%s)",
                            (sid, lid, _cat, _priv, group, _sh, administrator))
                else:
                    first = public_rows[0]
                    cur.execute(
                        "update shareholder_holdings set category=%s, private_group=%s "
                        "where snapshot_id=%s and shareholder_id=%s and category=%s",
                        (group, group, lid, sid, first[0]))
                    cur.execute(
                        "insert into classification_changes(shareholder_id, snapshot_id, "
                        "previous_category, previous_private_group, new_group, shares, administrator) "
                        "values (%s,%s,%s,%s,%s,%s,%s)",
                        (sid, lid, first[0], first[1], group, first[3], administrator))
                    absorbed = float(first[3])
                    for _cat, _priv, _mode, _sh in public_rows[1:]:
                        absorbed += float(_sh)
                        cur.execute(
                            "delete from shareholder_holdings where snapshot_id=%s "
                            "and shareholder_id=%s and category=%s", (lid, sid, _cat))
                        cur.execute(
                            "insert into classification_changes(shareholder_id, snapshot_id, "
                            "previous_category, previous_private_group, new_group, shares, administrator) "
                            "values (%s,%s,%s,%s,%s,%s,%s)",
                            (sid, lid, _cat, _priv, group, _sh, administrator))
                    if absorbed != float(first[3]):
                        cur.execute(
                            "update shareholder_holdings set shares=%s, ownership_pct=%s "
                            "where snapshot_id=%s and shareholder_id=%s and category=%s",
                            (absorbed, _pct(absorbed), lid, sid, group))
                cur.execute("""insert into private_members(shareholder_id,private_group_id)
                    values (%s,(select id from private_groups where name=%s))
                    on conflict(shareholder_id) do update set private_group_id=excluded.private_group_id,updated_at=now()""",(sid,group))
                cur.execute(
                    "select coalesce(sum(shares),0) from shareholder_holdings where snapshot_id=%s "
                    "and category='Public' and private_group is null and holding_mode='Demat'", (lid,))
                public_after = float(cur.fetchone()[0])
                cur.execute(
                    "select coalesce(sum(shares),0) from shareholder_holdings where snapshot_id=%s "
                    "and coalesce(private_group, category)=%s", (lid, group))
                group_after = float(cur.fetchone()[0])
                payload = {"ok": True, "key": key, "name": disp, "group": group,
                           "sharesMoved": moved, "previousCategory": "Public",
                           "administrator": administrator,
                           "publicTotalAfter": public_after, "groupTotalAfter": group_after,
                           "reportingDate": _fmt_date(ldate)}
            conn.commit()
        return 200, payload
    except Exception as e:  # noqa: BLE001
        return 503, {"ok": False, "error": f"Database unavailable: {e}"}



def db_region(date, cls, range_key):
    ranges = {"all": (0, float("inf")), "lt1k": (0, 1000), "1k10k": (1000, 10000),
              "10k1l": (10000, 100000), "gt1l": (100000, float("inf"))}
    lo, hi = ranges.get(range_key, (0, float("inf")))
    with db_connect() as conn:
        with conn.cursor() as cur:
            cls_sql = ""
            cls_params = []
            if cls == "public":
                cls_sql = " and h.private_group is null"
            elif cls.startswith("private:"):
                cls_sql = " and h.private_group=%s"
                cls_params = [cls[8:]]
            # Snapshot ids resolved by subquery inside each statement so that
            # ALL statements (snapshot lookup, states, cities, unclassified,
            # previous lookup, historical) go in ONE pipeline batch instead of
            # 3 sequential batches. Missing snapshot still returns None below.
            _sid = "(select id from benpos_snapshots where snapshot_kind='register' and reporting_date=%s)"
            _pid = ("(select id from benpos_snapshots where snapshot_kind='register' "
                    "and reporting_date < %s order by reporting_date desc limit 1)")
            params = [date, lo, hi, *cls_params]
            # States / cities / unclassified / previous-snapshot lookup are
            # independent once snap_id is known: send them in ONE pipeline
            # batch (each sequential round trip to Neon costs ~220ms).
            _states_sql = (
                "select coalesce(l.state,'Unclassified') as st, count(*), coalesce(sum(h.shares),0), "
                "count(*) filter (where h.private_group is not null), count(*) filter (where h.private_group is null), "
                "coalesce(sum(h.shares) filter (where h.private_group is not null),0), "
                "coalesce(sum(h.shares) filter (where h.private_group is null),0) "
                "from shareholder_holdings h join shareholder_locations l "
                "on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id "
                f"where h.snapshot_id={_sid} and h.shares>=%s and h.shares<%s{cls_sql} group by 1 order by 3 desc")
            _cities_sql = (
                "with city_totals as ("
                "  select l.city, count(*) as n, sum(coalesce(h.shares,0)) as s"
                "  from shareholder_holdings h join shareholder_locations l "
                "  on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id "
                f"  where h.snapshot_id={_sid} and h.shares>=%s and h.shares<%s{cls_sql} "
                "  and l.city is not null group by l.city"
                "), city_states as ("
                "  select l.city, l.state, l.country,"
                "         row_number() over (partition by l.city order by count(*) desc) as rn"
                "  from shareholder_locations l"
                "  join shareholder_holdings h on h.snapshot_id=l.snapshot_id and h.shareholder_id=l.shareholder_id"
                f"  where h.snapshot_id={_sid} and h.shares>=%s and h.shares<%s{cls_sql} "
                "  and l.city is not null group by l.city, l.state, l.country"
                ")"
                "select ct.city, cs.state, cs.country, ct.n, ct.s"
                " from city_totals ct join city_states cs on cs.city=ct.city and cs.rn=1"
                " order by ct.s desc")
            _uncl_sql = (
                "select count(*), coalesce(sum(h.shares),0) from shareholder_holdings h "
                "left join shareholder_locations l on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id "
                f"where h.snapshot_id={_sid} and h.shares>=%s and h.shares<%s{cls_sql} "
                "and (l.shareholder_id is null or l.level='unclassified')")
            # Historical by state, aggregates-first per snapshot (equality on
            # snapshot_id uses idx_locations_snapshot; ~14ms vs ~147ms for the
            # old IN-list scan, identical results). Discarded below if there
            # is no previous snapshot, preserving the original semantics.
            _hist_sql = (
                "with pa as ("
                "  select coalesce(l.state,'Unclassified') as st, sum(h.shares) as ps, count(*) as pn"
                "  from shareholder_holdings h join shareholder_locations l "
                "  on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id "
                f"  where h.snapshot_id={_pid} and h.shares>=%s and h.shares<%s{cls_sql} group by 1"
                "), ca as ("
                "  select coalesce(l.state,'Unclassified') as st, sum(h.shares) as cs, count(*) as cn"
                "  from shareholder_holdings h join shareholder_locations l "
                "  on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id "
                f"  where h.snapshot_id={_sid} and h.shares>=%s and h.shares<%s{cls_sql} group by 1"
                ") "
                "select coalesce(pa.st, ca.st), coalesce(pa.ps,0), coalesce(ca.cs,0), "
                "coalesce(pa.pn,0), coalesce(ca.cn,0) "
                "from pa full outer join ca on ca.st = pa.st")
            _rc = [conn.cursor() for _ in range(6)]
            try:
                with conn.pipeline():
                    _rc[0].execute(
                        "select id, reporting_date, total_shares from benpos_snapshots "
                        "where snapshot_kind='register' and reporting_date=%s", (date,))
                    _rc[1].execute(_states_sql, params)
                    _rc[2].execute(_cities_sql, params + params)
                    _rc[3].execute(_uncl_sql, params)
                    _rc[4].execute(
                        "select id, reporting_date from benpos_snapshots where snapshot_kind='register' "
                        "and reporting_date < %s order by reporting_date desc limit 1", (date,))
                    _rc[5].execute(_hist_sql, params + params)
                snap = _rc[0].fetchone()
                _state_rows = _rc[1].fetchall()
                _city_rows = _rc[2].fetchall()
                un_n, un_s = _rc[3].fetchone()
                prev_row = _rc[4].fetchone()
                _hist_rows = _rc[5].fetchall()
            finally:
                for _c in _rc:
                    try:
                        _c.close()
                    except Exception:
                        pass
            if not snap:
                return None
            snap_id, snap_date, snap_total = snap
            states = [{"name": s, "holders": int(n), "shares": float(sh),
                       "pct": round(float(sh) / float(snap_total) * 100, 4) if snap_total else None,
                       "privN": int(pn), "pubN": int(un), "privShares": float(ps), "pubShares": float(us)}
                      for s, n, sh, pn, un, ps, us in _state_rows]
            cities = [{"name": c, "state": st, "country": co, "holders": int(n), "shares": float(sh)}
                      for c, st, co, n, sh in _city_rows]
            # Historical rows came from the same pipeline batch; when there is
            # no previous snapshot they are discarded (original semantics).
            hist = []
            if prev_row:
                for st, ps, cs, pn, cn in _hist_rows:
                    hist.append({"state": st, "prevShares": float(ps or 0), "curShares": float(cs or 0),
                                 "change": float((cs or 0) - (ps or 0)), "prevN": int(pn or 0), "curN": int(cn or 0)})
                hist.sort(key=lambda r: -abs(r["change"]))
    from build_region import CITIES, COUNTRY_COORDS
    return {"meta": {"date": str(snap_date), "totalShares": float(snap_total),
                     "unclassifiedHolders": int(un_n or 0), "unclassifiedShares": float(un_s or 0)},
            "states": states, "cities": cities, "historical": hist[:15],
            "cityCoords": {c: [v[1], v[2]] for c, v in CITIES.items()},
            "countryCoords": COUNTRY_COORDS}


def db_region_detail(date, cls, range_key, kind, name):
    ranges = {"all": (0, float("inf")), "lt1k": (0, 1000), "1k10k": (1000, 10000),
              "10k1l": (10000, 100000), "gt1l": (100000, float("inf"))}
    lo, hi = ranges.get(range_key, (0, float("inf")))
    with db_connect() as conn:
        with conn.cursor() as cur:
            cur.execute("select id, reporting_date, total_shares from benpos_snapshots "
                        "where snapshot_kind='register' and reporting_date=%s", (date,))
            snap = cur.fetchone()
            if not snap:
                return None
            snap_id, snap_date, snap_total = snap
            cls_sql, params = "", [snap_id, lo, hi]
            if cls == "public":
                cls_sql = " and h.private_group is null"
            elif cls.startswith("private:"):
                cls_sql = " and h.private_group=%s"
                params.append(cls[8:])
            region_sql = "l.state=%s"
            if kind == "unclassified":
                region_sql = "(l.shareholder_id is null or l.level='unclassified')"
            elif kind == "city":
                region_sql = "(l.city=%s or (l.city is null and l.country=%s))"
                params += [name, name]
            else:
                params.append(name)
            cur.execute(
                "select s.display_name, h.shares, coalesce(h.private_group, h.category) "
                "from shareholder_holdings h "
                "join shareholders s on s.id=h.shareholder_id "
                "left join shareholder_locations l on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id "
                f"where h.snapshot_id=%s and h.shares>=%s and h.shares<%s{cls_sql} and {region_sql} "
                "order by h.shares desc",
                params)
            rows = cur.fetchall()
            cur.execute("SELECT name FROM private_groups")
            valid_groups = {r[0] for r in cur.fetchall()}
    total = sum(float(sh) for _, sh, _ in rows)
    priv = [r for r in rows if r[2] in valid_groups]
    return {"kind": kind, "name": name, "date": str(snap_date), "totalShares": float(snap_total),
            "holders": len(rows), "shares": total,
            "pct": round(total / float(snap_total) * 100, 4) if snap_total else None,
            "privN": len(priv), "privShares": float(sum(r[1] for r in priv)),
            "pubN": len(rows) - len(priv), "pubShares": float(sum(r[1] for r in rows if r not in priv)),
            "top": [{"name": nm, "shares": float(sh), "classification": cat} for nm, sh, cat in (rows if kind == "unclassified" else rows[:5])]}


def register_checks():
    with db_connect() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("set transaction isolation level repeatable read, read only")
        snaps = _latest_two(cur)
        if not snaps:
            raise ValueError("No current register")
        sid, date, expected, total, status = snaps[0]
        cur.execute("""with ids as (
            select shareholder_id,count(distinct id_value) n from shareholder_identifiers
            where id_type='pan' and upper(id_value) ~ '^[A-Z]{5}[0-9]{4}[A-Z]$' group by 1)
            select count(*),count(distinct h.shareholder_id),sum(h.shares),
            count(*) filter(where ids.n is null),count(*) filter(where ids.n>1),
            count(*) filter(where h.private_group is not null and g.id is null),
            count(*) filter(where l.level is null or l.level='unclassified')
            from shareholder_holdings h left join ids using(shareholder_id)
            left join private_groups g on g.name=h.private_group
            left join shareholder_locations l on l.snapshot_id=h.snapshot_id and l.shareholder_id=h.shareholder_id
            where h.snapshot_id=%s""",(sid,))
        rows,unique,shares,missing,multiple,unknown,locations=cur.fetchone()
        events=[]
        if len(snaps)>1:
            cur.execute("""with balances as (
                select shareholder_id, sum(shares) filter(where snapshot_id=%s) old_qty,
                sum(shares) filter(where snapshot_id=%s) new_qty from shareholder_holdings
                where snapshot_id in (%s,%s) group by 1)
                select s.display_name, old_qty,new_qty from balances b join shareholders s on s.id=b.shareholder_id
                where abs(coalesce(new_qty,0)-coalesce(old_qty,0))>=100000
                order by abs(coalesce(new_qty,0)-coalesce(old_qty,0)) desc""",(snaps[1][0],sid,sid,snaps[1][0]))
            events=[dict(name=name,change=int((new or 0)-(old or 0)),
                        kind="New account" if old is None else "Exited account" if new is None else "Account")
                    for name,old,new in cur.fetchall()]
        return dict(date=_fmt_date(date),expected=int(expected),rows=rows,shares=int(shares or 0),
                    total=int(total),duplicates=rows-unique,missing=missing,multiple=multiple,
                    unknown=unknown,locations=locations,validated=status=="success",
                    accounts=len(snaps)>1,events=events)



def latest_account_changes():
    """Compare unambiguous depository accounts in the latest two Friday BO reports."""
    import sqlite3
    from pathlib import Path
    from datetime import date
    archive = Path(__file__).resolve().parent.parent / "output" / "2026-bo-staging.sqlite3"
    with db_connect() as conn:
        snaps, _ = _dashboard_meta(conn)
    if not snaps or not archive.is_file():
        return {"available": False, "reason": "Raw BO reports are not available."}
    current = str(snaps[0][1])
    with sqlite3.connect(str(archive)) as db:
        report = db.execute("select date from reports where date=? and strftime('%w',date)='5'", (current,)).fetchone()
        previous = db.execute("select date from reports where date<? and strftime('%w',date)='5' order by date desc limit 1", (current,)).fetchone()
        if not report or not previous:
            return {"available": False, "reason": "The latest two raw BO reports are not available."}
        previous = previous[0]
        records = db.execute("""
            with a as (
              select source,dp,folio, count(*) n, min(name) name, min(pan) pan, min(shares) shares
              from holdings where date=? and source in ('CDSL','NSDL') and folio <> ''
              group by source,dp,folio
            ), b as (
              select source,dp,folio, count(*) n, min(name) name, min(pan) pan, min(shares) shares
              from holdings where date=? and source in ('CDSL','NSDL') and folio <> ''
              group by source,dp,folio
            )
            select b.name,a.shares,b.shares,b.pan
            from a join b using(source,dp,folio)
            where a.n=1 and b.n=1 and (a.pan='' or b.pan='' or a.pan=b.pan)
              and a.shares<>b.shares
            order by abs(b.shares-a.shares) desc,b.name
        """, (previous,current)).fetchall()
    return {"available": True, "previousDate": previous, "currentDate": current,
            "changes": [dict(name=n,previous=int(a),current=int(b),change=int(b-a),pan=pan)
                        for n,a,b,pan in records]}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=BASE, **kw)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        # HTML/JS must revalidate so a browser never keeps serving a stale
        # app.js (by heuristic freshness) after a fix is deployed.
        _path = self.path.split("?", 1)[0]
        if _path.endswith((".html", ".js", ".css")) or _path == "/":
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/status":
            return self._json(200, load_state())
        if self.path == "/api/db/status":
            if not os.environ.get("DATABASE_URL"):
                return self._json(200, {"configured": False,
                                        "detail": "DATABASE_URL not set - dashboard reading validated local snapshots"})
            try:
                # One combined count statement (was two sequential round trips),
                # cached 60s on success only — errors are never cached.
                def _status_fetch():
                    with db_connect() as conn:
                        with conn.cursor() as cur:
                            cur.execute("select (select count(*) from shareholders), "
                                        "(select count(*) from benpos_snapshots)")
                            sh, sn = cur.fetchone()
                    return {"configured": True, "connected": True,
                            "shareholders": sh, "snapshots": sn}
                return self._json(200, _cached("dbstatus", 60, _status_fetch))
            except Exception as e:  # noqa: BLE001
                return self._json(200, {"configured": True, "connected": False, "error": str(e)[:200]})
        if self.path == "/api/exceptions":
            try:
                items, store = _cached("exceptions", 120, attention_items, tags={"exceptions"})
            except Exception as e:  # noqa: BLE001 - DB down: explicit error, never stale data
                return self._json(503, {"error": f"Database unavailable: {e}"})
            pending = [i for i in items if i["status"] == "pending"]
            return self._json(200, {"pending_count": len(pending), "items": items,
                                    "resolved_audit": store.get("resolved", [])})
        if self.path.startswith("/api/db/"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            try:
                if self.path.startswith("/api/db/snapshots"):
                    def _snap_fetch():
                        with db_connect() as conn:
                            with conn.cursor() as cur:
                                cur.execute(
                                    "select reporting_date::text, total_shares from benpos_snapshots "
                                    "where snapshot_kind='register' order by reporting_date")
                                snaps = [{"id": d, "label": _fmt_date(
                                    __import__("datetime").date.fromisoformat(d)), "totalShares": float(t)}
                                    for d, t in cur.fetchall()]
                        return {"snapshots": snaps}
                    return self._json(200, _cached("snapshots", 300, _snap_fetch, tags={"dashboard"}))
                if self.path == "/api/db/register-checks":
                    return self._json(200, register_checks())
                if self.path.startswith("/api/db/overview"):
                    return self._json(200, db_overview())
                if self.path.startswith("/api/db/latest-account-changes"):
                    return self._json(200, _cached("latest-account-changes", 300, latest_account_changes, tags={"dashboard"}))
                if self.path.startswith("/api/db/groups"):
                    return self._json(200, db_groups())
                if self.path.startswith("/api/db/group"):
                    _nm = q.get("name", [""])[0]
                    return self._json(200, _cached("group:" + _nm, 300, lambda: db_group_detail(_nm), tags={"dashboard"}))
                if self.path.startswith("/api/db/prospects"):
                    def _prospects_fetch():
                        with db_connect() as conn:
                            with conn.cursor() as cur:
                                cur.execute("select name, source, status from prospects order by name")
                                rows = [{"name": n, "source": s, "status": st} for n, s, st in cur.fetchall()]
                        return {"prospects": rows}
                    return self._json(200, _cached("prospects", 300, _prospects_fetch, tags={"dashboard"}))
                if self.path.startswith("/api/db/add-member-search"):
                    return self._json(200, db_add_member_search(q.get("q", [""])[0]))
                if self.path.startswith("/api/db/search"):
                    return self._json(200, db_search(q.get("q", [""])[0]))
                if self.path.startswith("/api/db/shareholder"):
                    _k = q.get("key", [""])[0]
                    _part = q.get("part", ["all"])[0]
                    prof = db_shareholder(_k, _part)
                    return self._json(200 if prof else 404, prof or {"error": "shareholder not found"})
                if self.path.startswith("/api/db/region-detail"):
                    det = db_region_detail(q.get("date", ["2026-12-12"])[0], q.get("cls", ["all"])[0],
                                           q.get("range", ["all"])[0], q.get("kind", ["state"])[0],
                                           q.get("name", [""])[0])
                    return self._json(200 if det else 404, det or {"error": "region not found"})
                if self.path.startswith("/api/db/region"):
                    _d = q.get("date", ["2026-12-12"])[0]
                    _c = q.get("cls", ["all"])[0]
                    _r = q.get("range", ["all"])[0]
                    reg = _cached(f"region:{_d}:{_c}:{_r}", 300, lambda: db_region(_d, _c, _r), tags={"dashboard"})
                    return self._json(200 if reg else 404, reg or {"error": "snapshot not found"})
            except Exception as e:  # noqa: BLE001
                return self._json(503, {"error": f"Database unavailable: {e}"})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/api/db/pin-member":
            try:
                payload=json.loads(self.rfile.read(int(self.headers.get("Content-Length","0"))))
                with db_connect() as db, db.cursor() as cur:
                    cur.execute("select pg_advisory_xact_lock(72701024)")
                    cur.execute("""update private_members m set pinned=%s,updated_at=now()
                        from shareholders s,private_groups g where m.shareholder_id=s.id
                        and m.private_group_id=g.id and s.canonical_norm=%s and g.name=%s returning m.shareholder_id""",
                        (bool(payload["pinned"]),payload["key"],payload["group"]))
                    if not cur.fetchone(): raise ValueError("Member not found in private group.")
            except (ValueError,KeyError):
                return self._json(400,{"error":"Member not found in private group."})
            except Exception:
                return self._json(503,{"error":"Could not save pin."})
            _clear_dashboard_cache()
            return self._json(200,{"ok":True})
        if self.path == "/api/db/group-action":
            if self.headers.get_content_type() != "application/json":
                return self._json(415, {"error": "Expected JSON"})
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                if not isinstance(payload, dict) or payload.get("confirmed") is not True:
                    raise ValueError("Confirm the group change first.")
                with db_connect() as conn, conn.cursor() as cur:
                    target = change_group(cur, str(payload.get("action")), str(payload.get("name")),
                                          str(payload.get("target", "")))
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            except Exception:
                return self._json(409, {"error": "Could not save the group change. Refresh and retry."})
            _clear_dashboard_cache()
            return self._json(200, {"ok": True, "target": target})
        if self.path == "/api/db/remove-member":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
            except Exception as e:  # noqa: BLE001
                return self._json(400, {"ok": False, "error": f"Bad request: {e}"})
            status, out = _remove_member_from_group(payload.get("key", ""), payload.get("group", ""))
            if status == 200:
                _clear_dashboard_cache()
            return self._json(status, out)
        if self.path == "/api/db/groups":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
            except Exception as e:  # noqa: BLE001
                return self._json(400, {"ok": False, "error": f"Bad request: {e}"})
            status, out = _create_private_group(payload.get("name", ""), payload.get("description", ""))
            if status == 201:
                _clear_dashboard_cache()
            return self._json(status, out)
        if self.path == "/api/db/add-member":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
            except Exception as e:  # noqa: BLE001
                return self._json(400, {"ok": False, "error": f"Bad request: {e}"})
            status, out = _add_member_to_group(
                payload.get("key", ""), payload.get("group", ""),
                payload.get("administrator", ""), bool(payload.get("confirmOverride")))
            if status == 200:
                _clear_dashboard_cache()
            return self._json(status, out)
        if self.path == "/api/resolve":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
                item_id = payload["id"]
            except Exception as e:  # noqa: BLE001
                return self._json(400, {"ok": False, "error": f"Bad request: {e}"})
            if os.environ.get("DATABASE_URL") and re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-", str(item_id)):
                try:
                    with db_connect() as conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                "update identity_exceptions set status='resolved', resolved_at=now(), "
                                "resolved_by=%s, resolution_note=%s where id=%s and status='open' returning id",
                                (payload.get("by", "Aditya Kanoria"), payload.get("note", ""), item_id))
                            got = cur.fetchone()
                        conn.commit()
                    if got:
                        _invalidate_tag("exceptions")
                        items2, _s = attention_items()
                        pending = len([i for i in items2 if i["status"] == "pending"])
                        return self._json(200, {"ok": True, "pending_count": pending})
                except Exception as e:  # noqa: BLE001
                    return self._json(503, {"ok": False, "error": f"Database unavailable: {e}"})
            items, store = attention_items()
            match = next((i for i in items if i["id"] == item_id), None)
            if not match:
                return self._json(404, {"ok": False, "error": "Item not found"})
            if match["status"] == "resolved":
                return self._json(200, {"ok": True, "already_resolved": True})
            store["resolved"].append({
                "id": item_id, "type": match["type"], "name": match["name"],
                "detail": match["detail"],
                "resolved_at": datetime.now(timezone.utc).isoformat(),
                "resolved_by": payload.get("by", "Aditya Kanoria"),
                "note": payload.get("note", ""),
            })
            save_attention(store)
            pending = len([i for i in attention_items()[0] if i["status"] == "pending"])
            return self._json(200, {"ok": True, "pending_count": pending})
        if self.path != "/api/upload":
            return self._json(404, {"ok": False, "error": "Unknown endpoint"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(n).decode("utf-8"))
            filename = os.path.basename(payload.get("filename", "upload.xlsx"))
            raw = base64.b64decode(payload["base64"])
        except Exception as e:  # noqa: BLE001
            return self._json(400, {"ok": False, "error": f"Bad request: {e}"})
        if not filename.lower().endswith(".xlsx") or not raw.startswith(b"PK"):
            return self._json(400, {"ok": False, "error": "Only .xlsx workbooks are accepted"})
        preview = payload.get("action") == "preview"
        if not preview and (payload.get("action") != "publish" or not payload.get("approval")):
            return self._json(400, {"ok": False, "error": "Preview the workbook before publishing."})
        os.makedirs(UPLOADS, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
        stored = os.path.join(UPLOADS, f"{time.time_ns()}_{safe}")
        with open(stored, "wb") as f:
            f.write(raw)

        try:
            from seai_import import append_bo
            with db_connect() as conn, conn.transaction(force_rollback=preview), conn.cursor() as cur:
                report = append_bo(cur, stored)
                fingerprint = hashlib.sha256(raw + json.dumps(report, sort_keys=True).encode()).hexdigest()
                if not preview and payload["approval"] != fingerprint:
                    raise ValueError("Workbook or register changed. Preview again before publishing.")
            if preview:
                return self._json(200, dict(ok=True, report=report, approval=fingerprint))
        except ValueError as exc:
            return self._json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            print("SEAI import failed", type(exc).__name__)
            return self._json(500, {"ok": False, "error": "SEAI import failed. Check the register before retrying."})
        finally:
            if preview:
                os.remove(stored)
        _clear_dashboard_cache()
        state = load_state()
        state.update(previous=state.get("current"), current=stored)
        save_state(state)
        return self._json(200, {"ok": True, "stored": os.path.basename(stored),
                                "total_shares": report["shares"], "db_imported": True, "report": report})


class _Server(ThreadingHTTPServer):
    # Refuse to start if another instance already holds 8501. The default
    # allow_reuse_address=1 lets duplicate processes bind the same Windows
    # port and silently split requests (and Neon pools) between them.
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    os.makedirs(UPLOADS, exist_ok=True)
    if not os.path.exists(STATE_PATH):
        seed = os.path.join(UPLOADS, "2026-12-05_snapshot.xlsx")
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Benpose as on 05.12.2026 along with cap table.xlsx")
        if os.path.exists(src) and not os.path.exists(seed):
            import shutil
            shutil.copy2(src, seed)
        save_state({"current": seed, "previous": seed})
    # Warm the Neon connection pool before accepting requests so the first
    # request does not pay connection-establishment latency. This is a real
    # SELECT 1 through the pool (credentials are never printed); on failure
    # the pool is reset to None so the next request retries creation.
    try:
        with db_connect() as _conn:
            with _conn.cursor() as _cur:
                _cur.execute("SELECT 1")
                _cur.fetchone()
        print("Neon pool warm-up: OK (SELECT 1 succeeded)")
    except Exception as e:
        print(f"Neon pool warm-up FAILED: {type(e).__name__}: {str(e)[:200]}")
        with _pool_lock:
            _pool = None
    try:
        httpd = _Server(("127.0.0.1", 8501), Handler)
    except OSError as e:
        print(f"Cannot start: 127.0.0.1:8501 already in use ({e}). "
              "Another dashboard instance is already running; refusing to share the port.")
        sys.exit(1)
    print("AMPL Shareholding server on http://127.0.0.1:8501")
    httpd.serve_forever()
