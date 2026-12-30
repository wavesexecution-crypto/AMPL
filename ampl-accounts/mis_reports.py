"""Verified statement cash flow. All amounts are signed integer paise."""

import csv, io, json, re
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from flask import Blueprint, g, request, abort, send_file, render_template
from workspace import shift

bp = Blueprint("mis_reports", __name__, url_prefix="/api/mis")
DIMS = ("category", "subcategory", "purpose", "account_id", "entity")
CATEGORIES = {"expense", "income", "loan", "other", "transfer", "void"}
VERSION = "cash-v1"


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def access(detail=False):
    from app import require, can

    if detail or not can(1, "summary"):
        require(1)
    if g.e == "All":
        require(0, "consolidate")


def interval(params):
    today = date.today()
    fy = int(params.get("fy", today.year - int(today.month < 4)))
    if not 1899 <= fy <= 9998:
        abort(400)
    q = int(params.get("quarter", 0))
    if not 0 <= q <= 4:
        abort(400)
    start = date(fy, 4, 1)
    months = 12
    if q:
        start = shift(start, 3 * (q - 1))
        months = 3
    if params.get("month"):
        m = date.fromisoformat(params["month"] + "-01")
        if (
            not 1900 <= m.year <= 9998
            or q
            or ("fy" in params and not start <= m < shift(start, 12))
        ):
            abort(400)
        start = m
        months = 1
    return start, months


def filters():
    allowed = {
        "e",
        "fy",
        "month",
        "quarter",
        "account_id",
        "category",
        "subcategory",
        "purpose",
        "page",
        "limit",
        "state",
        "entity",
    }
    if set(request.args) - allowed:
        abort(400, "Unsupported filter")
    f = {k: request.args[k] for k in DIMS if request.args.get(k)}
    if "entity" in f and f["entity"] not in g.scope:
        abort(403)
    if "category" in f and f["category"] not in CATEGORIES:
        abort(400)
    if "account_id" in f:
        f["account_id"] = int(f["account_id"])
        if not any(
            g.q(
                "select 1 from mis_account where id=? and entity=?",
                (f["account_id"], e),
            ).fetchone()
            for e in g.scope
        ):
            abort(404)
    if any(not str(v).strip() or len(str(v)) > 500 for v in f.values()):
        abort(400)
    return f


def fetch(start, months, f, through=None):
    result = []
    end = (
        date.fromisoformat(through) + timedelta(days=1)
        if through
        else shift(start, months)
    )
    for e in g.scope:
        sql = """select t.id,t.entity,t.account_id,a.name account,t.batch_id,t.source_row,t.day,t.month,t.quarter,t.fy,t.ref,t.source,
  t.debit,t.credit,t.balance,t.currency,t.status,t.reconciled,t.reason,t.category,t.subcategory,t.purpose,t.cleaned,t.rule_id,
  t.narration,t.ledger,t.maker,r.state decision,b.status batch_status
  from mis_tx t join mis_account a on a.entity=t.entity and a.id=t.account_id
  join mis_batch b on b.entity=t.entity and b.id=t.batch_id
  left join mis_review r on r.entity=t.entity and r.tx_id=t.id
  where t.entity=? and t.rejected=0 and t.day>=? and t.day<?"""
        args = [e, str(start), str(end)]
        for key, v in f.items():
            sql += " and t." + key + "=?"
            args.append(v)
        for row in g.q(
            sql + " order by t.account_id,t.day,t.batch_id,t.source_row", args
        ):
            r = dict(row)
            r["ready"] = bool(
                r["status"] == "classified"
                and r["category"] in CATEGORIES
                and r["reconciled"]
                and r["batch_status"] == "verified"
                and r["decision"] not in ("pending", "submitted")
            )
            if not r["ready"]:
                r["pending_reason"] = (
                    " · ".join(
                        x
                        for x in [
                            r["reason"] if r["status"] != "classified" else "",
                            (
                                "Balance verification required"
                                if not r["reconciled"]
                                or r["batch_status"] != "verified"
                                else ""
                            ),
                        ]
                        if x
                    )
                    or "Classification review required"
                )
            result.append(r)
    return result


def totals(rows):
    out = {
        "rows": 0,
        "pending": 0,
        "automatic": 0,
        "cash_in": 0,
        "cash_out": 0,
        "transfer_in": 0,
        "transfer_out": 0,
        "void_count": 0,
    }
    for r in rows:
        out["rows"] += 1
        if r["decision"] == "automatic":
            out["automatic"] += 1
        if not r["ready"]:
            out["pending"] += 1
            continue
        if r["category"] == "void":
            out["void_count"] += 1
            continue
        key = "transfer" if r["category"] == "transfer" else "cash"
        out[key + "_in"] += r["credit"]
        out[key + "_out"] += r["debit"]
    out["net_cash"] = out["cash_in"] - out["cash_out"]
    return out


def build(start, months, f):
    rows = fetch(start, months, f)
    prev = fetch(shift(start, -months), months, f)
    current = totals(rows)
    previous = totals(prev)
    balances = []
    end = str(shift(start, months))
    for entity in g.scope:
        if f.get("entity", entity) != entity:
            continue
        for a in g.q(
            "select id,name from mis_account where entity=? and approved_by is not null",
            (entity,),
        ):
            if f.get("account_id", a["id"]) != a["id"]:
                continue
            row = g.q(
                """select day,balance from mis_tx where entity=? and account_id=? and day<? and reconciled=1 and rejected=0 order by day desc,batch_id desc,source_row desc limit 1""",
                (entity, a["id"], end),
            ).fetchone()
            balances.append(
                dict(
                    entity=entity,
                    account_id=a["id"],
                    name=a["name"],
                    as_of=row["day"] if row else None,
                    balance=row["balance"] if row else None,
                )
            )
    groups = {}
    for field in (*DIMS, "month", "quarter", "fy"):
        sets = defaultdict(list)
        for r in rows:
            sets[r[field]].append(r)
        groups[field] = []
        for name, items in sets.items():
            part = {field: name, **totals(items)}
            if field == "account_id":
                part.update(name=items[0]["account"], entity=items[0]["entity"])
                if not set(f).intersection({"category", "subcategory", "purpose"}):
                    part["last_verified_balance"] = (
                        items[-1]["balance"]
                        if all(i["reconciled"] for i in items)
                        else None
                    )
                    part["as_of"] = items[-1]["day"]
            groups[field].append(part)
    return (
        dict(
            schema=VERSION,
            generated=stamp(),
            entities=g.scope,
            unit="INR paise",
            start=str(start),
            end=str(shift(start, months) - timedelta(days=1)),
            filters=f,
            totals=current,
            previous=previous,
            previous_start=str(shift(start, -months)),
            change=current["net_cash"] - previous["net_cash"],
            breakdown=groups,
            account_balances=balances,
            known_balance=sum(
                x["balance"] for x in balances if x["balance"] is not None
            ),
            missing_balances=sum(x["balance"] is None for x in balances),
            accounting_profit=None,
            profit_status="No validated accounting P&L supplied",
            accuracy=None,
            automation_coverage={
                "numerator": current["automatic"],
                "denominator": len(rows),
            },
        ),
        rows,
    )


@bp.get("/summary")
def summary():
    access()
    start, months = interval(request.args)
    return build(start, months, filters())[0]


@bp.get("/transactions")
def transactions():
    access(True)
    start, months = interval(request.args)
    rows = fetch(start, months, filters())
    state = request.args.get("state", "all")
    if state not in ("ready", "pending", "all"):
        abort(400)
    if state != "all":
        rows = [r for r in rows if r["ready"] == (state == "ready")]
    page = int(request.args.get("page", 1))
    n = int(request.args.get("limit", 50))
    if page < 1 or not 1 <= n <= 200:
        abort(400)
    return dict(
        rows=rows[(page - 1) * n : page * n], total=len(rows), page=page, limit=n
    )


def publishable(report, rows):
    if g.e != "All":
        lo, hi = report["start"], report["end"]
        for ref in g.q(
            """select * from mis_reference where entity=? and id in (select max(id) from mis_reference where entity=? group by fy,quarter)""",
            (g.e, g.e),
        ):
            start, n = interval(dict(ref))
            if str(start) > hi or str(shift(start, n)) <= lo:
                continue
            result = compare(json.loads(ref["payload"]), fetch(start, n, {}))
            if result["issues"]:
                abort(409, "Resolve the reference differences before publication")
            report.setdefault("reference_ids", []).append(ref["id"])
    if not rows or report["totals"]["pending"]:
        abort(409, "Empty period or unresolved transactions")
    if (
        report["totals"]["transfer_in"] != report["totals"]["transfer_out"]
        and g.e == "All"
    ):
        abort(409, "Unbalanced transfers")


@bp.post("/snapshots")
def publish():
    from app import require, log

    access(True)
    require(1, "approve")
    data = request.get_json()
    if (
        set(data) != {"fy", "quarter"}
        or any(type(v) != int for v in data.values())
        or not data["quarter"]
    ):
        abort(400)
    start, months = interval(data)
    if shift(start, months) > date.today():
        abort(409, "Quarter has not ended")
    for i in range(3):
        if not g.q(
            "select 1 from locks where entity=? and month=?",
            (g.e, str(shift(start, i))[:7]),
        ).fetchone():
            abort(409, "Lock every month first")
    report, rows = build(start, months, {})
    publishable(report, rows)
    if any(r["maker"] == g.u for r in rows):
        abort(403, "Independent publisher required")
    args = (g.e, data["fy"], data["quarter"])
    revision = g.q(
        "select coalesce(max(version),0)+1 from mis_snapshot where entity=? and fy=? and quarter=?",
        args,
    ).fetchone()[0]
    report.update(version=revision, rows=rows)
    key = g.q(
        "insert into mis_snapshot(entity,fy,quarter,version,payload,maker) values(?,?,?,?,?,?)",
        (*args, revision, json.dumps(report), g.u),
    ).lastrowid
    log(None, f"Published MIS snapshot {key} revision {revision}")
    return {"id": key, "version": revision}, 201


def snapshot(key):
    access(True)
    row = g.q(
        "select payload from mis_snapshot where entity=? and id=?", (g.e, key)
    ).fetchone()
    if not row:
        abort(404)
    return json.loads(row[0])


@bp.get("/snapshots/<int:key>")
def read_snapshot(key):
    return snapshot(key)


@bp.get("/snapshots")
def versions():
    access(True)
    return {
        "items": [
            dict(r)
            for r in g.q(
                "select id,fy,quarter,version,created,maker from mis_snapshot where entity=? order by id desc limit 100",
                (g.e,),
            )
        ]
    }


@bp.get("/export/<fmt>")
@bp.get("/snapshots/<int:key>/export/<fmt>")
def export(fmt, key=None):
    from app import require, log

    access(True)
    require(1, "export")
    if fmt not in ("csv", "xlsx"):
        abort(400)
    if key:
        report = snapshot(key)
        rows = report["rows"]
    else:
        start, months = interval(request.args)
        f = filters()
        full, allrows = build(start, months, {})
        publishable(full, allrows)
        report, rows = build(start, months, f)
        publishable(report, rows)
    columns = [
        "entity",
        "account_id",
        "batch_id",
        "source_row",
        "id",
        "day",
        "ref",
        "cleaned",
        "category",
        "subcategory",
        "purpose",
        "debit",
        "credit",
        "balance",
        "currency",
        "ledger",
        "rule_id",
    ]

    def safe(v):
        if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + v
        return v

    lines = [
        [
            "period_start",
            "period_end",
            "generated_utc",
            "schema",
            "revision",
            "unit",
            *columns,
        ]
    ]
    for row in rows:
        lines.append(
            [
                report["start"],
                report["end"],
                report["generated"],
                VERSION,
                report.get("version", "live"),
                report["unit"],
                *[safe(row[c]) for c in columns],
            ]
        )
    buf = io.BytesIO()
    if fmt == "csv":
        text = io.StringIO()
        csv.writer(text).writerows(lines)
        buf.write(text.getvalue().encode("utf-8-sig"))
    else:
        from openpyxl import Workbook

        book = Workbook()
        for line in lines:
            book.active.append(
                [str(v) if type(v) == int and abs(v) >= 10**15 else v for v in line]
            )
        book.save(buf)
    buf.seek(0)
    log(None, f'Export MIS {fmt} {report["start"]} {report["end"]}')
    return send_file(
        buf, as_attachment=True, download_name="MIS-" + report["start"] + "." + fmt
    )


def page(api):
    access()
    start, months = interval(request.args)
    f = filters()
    report, rows = build(start, months, f)
    detail = api.can(1)
    accounts = batches = reviews = []
    if detail:
        accounts = list(
            g.q(
                "select id,name,suffix,active,maker,approved_by from mis_account where entity=? order by name",
                (g.e,),
            )
        )
        batches = list(
            g.q(
                "select id,status,account_id,maker from mis_batch where entity=? and status in ('draft','committed') order by id desc limit 50",
                (g.e,),
            )
        )
        reviews = list(
            g.q(
                """select r.tx_id,r.reason,r.version,r.state,r.proposed,r.maker,t.day,t.narration,t.debit,t.credit from mis_review r join mis_tx t on t.entity=r.entity and t.id=r.tx_id where t.entity=? and t.rejected=0 and t.reconciled=1 and r.state in ('pending','submitted') order by t.id limit 50""",
                (g.e,),
            )
        )
    return render_template(
        "bank.html",
        report=report,
        rows=rows[:100] if detail else [],
        accounts=accounts,
        batches=batches,
        reviews=reviews,
        can=api.can,
        categories=sorted(CATEGORIES),
        fy=start.year - int(start.month < 4),
        q=int(request.args.get("quarter", 0)),
        args=request.args,
    )


REFERENCE_FIELDS = {
    "batch_id",
    "source_row",
    "debit",
    "credit",
    "category",
    "subcategory",
    "purpose",
    "cleaned",
}


def compare(expected, rows):
    key = lambda r: (r["batch_id"], r["source_row"])
    actual = {key(r): r for r in rows}
    base = {key(r): r for r in expected}
    issues = []
    for k in sorted(actual.keys() | base.keys()):
        a = actual.get(k)
        b = base.get(k)
        if not a:
            reason = ["missing transaction"]
        elif not b:
            reason = ["missing reference"]
        elif not a["ready"]:
            reason = ["unresolved"]
        else:
            reason = sorted(f for f in REFERENCE_FIELDS if a[f] != b[f])
        if reason:
            issues.append({"batch_id": k[0], "source_row": k[1], "differences": reason})
    count = len(actual.keys() | base.keys())
    return dict(
        matched=count - len(issues),
        population=count,
        issues=issues,
        expected={side: sum(r[side] for r in expected) for side in ["debit", "credit"]},
        actual={side: sum(r[side] for r in rows) for side in ["debit", "credit"]},
    )


@bp.post("/references")
def reference():
    from app import require, log

    access(True)
    require(1, "approve")
    body = request.get_json()
    if (
        set(body) != {"fy", "quarter", "rows", "evidence"}
        or not isinstance(body["evidence"], str)
        or not body["evidence"].strip()
    ):
        abort(400)
    if any(type(body[k]) != int for k in ("fy", "quarter")) or not body["quarter"]:
        abort(400)
    start, months = interval(body)
    expected = body["rows"]
    if not isinstance(expected, list) or not 1 <= len(expected) <= 10000:
        abort(400)
    seen = set()
    for r in expected:
        if not isinstance(r, dict) or set(r) != REFERENCE_FIELDS:
            abort(400)
        if any(
            type(r[k]) != int or r[k] < 0
            for k in ("batch_id", "source_row", "debit", "credit")
        ):
            abort(400)
        if (
            any(
                not isinstance(r[k], str) or not r[k].strip()
                for k in ("category", "purpose", "subcategory", "cleaned")
            )
            or r["category"] not in CATEGORIES
        ):
            abort(400)
        key = r["batch_id"], r["source_row"]
        if key in seen or bool(r["debit"]) == bool(r["credit"]):
            abort(400)
        seen.add(key)
    for batch in {k[0] for k in seen}:
        if not g.q(
            "select 1 from mis_batch where entity=? and id=?", (g.e, batch)
        ).fetchone():
            abort(404)
    result = compare(expected, fetch(start, months, {}))
    i = g.q(
        "insert into mis_reference(entity,fy,quarter,evidence,payload,checker) values(?,?,?,?,?,?)",
        (g.e, body["fy"], body["quarter"], body["evidence"], json.dumps(expected), g.u),
    ).lastrowid
    log(None, f"Reference comparison {i}")
    return dict(id=i, **result), 201


@bp.post("/periods")
def period_control():
    from app import require, log

    access(True)
    require(0, "lock")
    data = request.get_json()
    if set(data) != {"action", "month", "reason"} or any(
        not isinstance(v, str) or not v.strip() for v in data.values()
    ):
        abort(400)
    month = data["month"]
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
        abort(400)
    if data["action"] == "lock":
        g.q("insert into locks values(?,?)", (g.e, month))
    elif data["action"] == "reopen":
        if not g.q(
            "delete from locks where entity=? and month=?", (g.e, month)
        ).rowcount:
            abort(409)
    else:
        abort(400)
    log(None, f"{data['action']} {month} · {data['reason']}")
    return data
