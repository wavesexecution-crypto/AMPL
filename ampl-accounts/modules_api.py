"""Accounts register API. Reuse the HTML app's scoped records and audit trail."""

from datetime import date, timedelta
import io, json, re
from pathlib import PurePosixPath

from flask import Blueprint, g, request, send_file, abort
from workspace import shift

bp = Blueprint("modules", __name__, url_prefix="/api/modules")
modules = {
    "tasks": 2,
    "payables": 3,
    "receivables": 4,
    "files": 5,
    "regulator": 6,
    "filings": 7,
    "audit": 8,
}
taxes = ("Base", "CGST", "SGST", "IGST", "TDS", "Adjustment")
invoice_fields = {"Email", "Dispute", "Invoice lines", "Follow-up", *taxes}
extra = {
    2: {"Repeat", "Reminder days"},
    3: invoice_fields,
    4: invoice_fields,
    5: {"Tags", "Retain until", "Document type"},
    6: {
        "Sender",
        "Priority",
        "Reply date",
        "Reply reference",
        "Acknowledgement",
        "Closure evidence",
    },
    7: {
        "Registration",
        "Period",
        "Filed date",
        "Filing reference",
        "Acknowledgement",
        "Amendment reference",
    },
    8: {"Finding", "Response", "Resolution", "Evidence"},
}
terminal = {"Archived", "Closed", "Filed", "Completed"}


def text(x, n=200):
    if not isinstance(x, str) or not x.strip() or len(x) > n or "\x00" in x:
        abort(400, "Invalid text")
    return x.strip()


def number(x):
    if type(x) != int or x < 1 or x > 2**63 - 1:
        abort(400, "Expected positive integer")
    return x


def iso(s):
    s = text(s, 10)
    if date.fromisoformat(s).isoformat() != s:
        abort(400, "Use YYYY-MM-DD")
    return s


def quarter(s):
    d = date.fromisoformat(s)
    return f"{d.year-(d.month<4)} Q{(d.month-4)%12//3+1}"


def schema(d, required, optional=()):
    if (
        not isinstance(d, dict)
        or not set(required) <= d.keys()
        or d.keys() - set(required) - set(optional)
    ):
        abort(400, "Missing or unexpected fields")
    return d


def check_owner(k, owner):
    if not g.q(
        "select 1 from grants where entity=? and module=? and action='update' and user=?",
        (g.e, k, text(owner)),
    ).fetchone():
        abort(400, "Invalid owner")
    return owner


def details(k, values, prior=None):
    import app

    name = app.fields[k]
    schema(values, [] if prior else [name], extra[k] | {name, "Notes"})
    info = dict(prior or {})
    for key, val in values.items():
        val = text(val, 3000)
        if key in ("Follow-up", "Retain until", "Reply date", "Filed date"):
            iso(val)
        if key in ("Email", "Sender") and not re.fullmatch(
            r"[^\s@?&#]+@[^\s@?&#]+", val
        ):
            abort(400, "Invalid address")
        if key == "Repeat" and val not in ("Once", "Weekly", "Monthly", "Quarterly"):
            abort(400, "Invalid recurrence")
        if key == "Reminder days" and not 0 <= int(val) <= 365:
            abort(400)
        if key == "Dispute" and val not in ("None", "Open", "Resolved"):
            abort(400)
        if key == "Folder":
            path = PurePosixPath(val)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not path.parts
                or "\\" in val
            ):
                abort(400, "Invalid relative folder")
            val = str(path)
        if key == "Retain until" and val < info.get(key, ""):
            abort(409, "Retention cannot be shortened")
        info[key] = val
    if k == 7 and not all(info.get(x) for x in ("Registration", "Period")):
        abort(400, "Missing registration or period")
    if k == 8 and not info.get("Finding"):
        abort(400, "Missing audit finding")
    return info


def amount(info):
    import app

    if "Base" not in info:
        abort(400, "Base required")
    base, c, s, h, t, a = [app.cents(info.get(x, "0")) for x in taxes]
    total = base + c + s + h - t + a
    if min(c, s, h, t) < 0 or (h and (c or s)) or base <= 0 or total <= 0:
        abort(400, "Check invoice amounts")
    return total


def get_row(k, i):
    import app

    number(i)
    if not g.q(
        "select 1 from item where entity=? and kind=? and id=?", (g.e, k, i)
    ).fetchone():
        abort(404)
    return dict(app.record(i))


def validate_write(r, v):
    import app

    app.require(r["kind"], "update")
    if number(v) != r["version"]:
        abort(409, "Stale version")
    app.unlocked(r["day"])
    if r["state"] == "Archived":
        abort(409, "Archived")


def public(r):

    d = dict(r)
    d["details"] = json.loads(d["details"])
    if (
        d.get("parent")
        and not g.q(
            """select 1 from item p join grants a on a.entity=p.entity and a.module=p.kind
 where p.id=? and p.entity=? and a.user=? and a.action='read'""",
            (d["parent"], g.e, g.u),
        ).fetchone()
    ):
        d["parent"] = None
    if d["kind"] in (3, 4):
        d["outstanding"] = d["amount"] - d["paid"]
        d["age_days"] = (
            max(0, (date.today() - date.fromisoformat(d["due"])).days)
            if d["outstanding"]
            else 0
        )
    if d["kind"] == 8:
        d["original_quarter"] = quarter(d["day"])
        d["current_quarter"] = d["details"].get("Quarter") or d["original_quarter"]
    d["overdue"] = (
        d["due"] < str(date.today())
        and d["state"] not in terminal
        and d.get("outstanding", 1) > 0
    )
    return d


def output(k, i):
    d = public(get_row(k, i))
    for key, sql in [
        ("attachments", "select name,v,length(body) bytes from attachment"),
        ("settlements", "select day,reference,value from settlement"),
        ("credits", "select day,ref,value from credit"),
    ]:
        d[key] = [dict(x) for x in g.q(sql + " where entity=? and id=?", (g.e, i))]
    return {"data": d, "provisional": True}


def page():
    l = int(request.args.get("limit", "50"))
    start = int(request.args.get("offset", "0"))
    if not 1 <= l <= 100 or not 0 <= start <= 10000000:
        abort(400)
    return l, start


@bp.before_request
def authorize():
    import app

    name = request.view_args.get("name")
    k = modules.get(name)
    if not k:
        abort(404)
    app.require(k)
    allowed = {"e"}
    if request.endpoint == "modules.collection" and request.method in ("GET", "HEAD"):
        allowed.update(("state", "owner", "from", "to", "q", "limit", "offset"))
    elif request.endpoint in ("modules.history", "modules.snapshots"):
        allowed.update(("limit", "offset"))
    if request.args.keys() - allowed or any(
        len(v) != 1 for _, v in request.args.lists()
    ):
        abort(400, "Unexpected query")
    if request.method not in ("GET", "HEAD", "OPTIONS") and not g.db.in_transaction:
        abort(403)


@bp.route("/<name>", methods=["GET", "POST"])
def collection(name):
    import app

    k = modules[name]
    if request.method == "POST":
        app.require(k, "create")
        data = schema(
            request.get_json(),
            ("ref", "title", "day", "due", "owner", "details"),
            ["parent", "occurrences"] if k == 2 else ["parent"],
        )
        parent = data.get("parent")
        if "parent" in data:
            app.record(number(parent))
        info = details(k, data["details"])
        owner = check_owner(k, data["owner"])
        day = date.fromisoformat(iso(data["day"]))
        due = date.fromisoformat(iso(data["due"]))
        if day > due:
            abort(400, "Due before record")
        if k == 8:
            info["Quarter"] = quarter(str(day))
        value = amount(info) if k in (3, 4) else 0
        count = number(data.get("occurrences", 1))
        rep = info.get("Repeat", "Once")
        if count > 52 or count > 1 and rep == "Once":
            abort(400, "Invalid occurrences")
        ref = text(data["ref"], 100).upper()
        ids = []
        for n in range(count):
            dt = (
                day + timedelta(days=7 * n)
                if rep == "Weekly"
                else shift(day, n * (3 if rep == "Quarterly" else 1))
            )
            app.unlocked(str(dt))
            i = g.q(
                """insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details,parent)
   values(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    g.e,
                    k,
                    ref if not n else f"{ref}-{n+1}",
                    text(data["title"]),
                    str(dt),
                    str(dt + (due - day)),
                    owner,
                    g.u,
                    app.flows[k].split(">")[0],
                    value,
                    json.dumps(info),
                    parent if not n else ids[0],
                ),
            ).lastrowid
            app.log(i, "Create")
            ids.append(i)
        return dict(output(k, ids[0]), ids=ids), 201
    where = ["entity=?", "kind=?"]
    params = [g.e, k]
    for key, condition in [
        ("state", "state=?"),
        ("owner", "owner=?"),
        ("from", "day>=?"),
        ("to", "day<=?"),
        ("q", "(instr(lower(title||' '||ref||' '||details),lower(?))>0)"),
    ]:
        if key in request.args:
            where.append(condition)
            params.append((iso if key in ("from", "to") else text)(request.args[key]))
    if "state" not in request.args:
        where.append("state!='Archived'")
    l, start = page()
    ids = [
        r[0]
        for r in g.q(
            "select id from item where "
            + " and ".join(where)
            + " order by due,id limit ? offset ?",
            (*params, l + 1, start),
        )
    ]
    return dict(
        data=[public(get_row(k, i)) for i in ids[:l]],
        more=len(ids) > l,
        provisional=True,
    )


def update(r, action, **changes):
    import app

    if not set(changes) <= {
        "title",
        "owner",
        "details",
        "due",
        "amount",
        "state",
        "maker",
    }:
        abort(400)
    assignment = ",".join(f"{k}=?" for k in changes)
    sql = (
        "update item set version=version+1"
        + ("," + assignment if changes else "")
        + " where id=? and entity=? and version=?"
    )
    if g.q(sql, (*changes.values(), r["id"], g.e, r["version"])).rowcount != 1:
        abort(409)
    app.log(r["id"], action)
    return output(r["kind"], r["id"])


@bp.route("/<name>/<int:i>", methods=["GET", "PATCH", "DELETE"])
def item(name, i):
    import app

    k = modules[name]
    if request.method in ("GET", "HEAD"):
        return output(k, i)
    data = schema(
        request.get_json(),
        ["version"],
        (
            ("title", "due", "details", "owner")
            if request.method == "PATCH"
            else ["reason"]
        ),
    )
    r = get_row(k, i)
    validate_write(r, data["version"])
    initial = app.flows[k].split(">")[0]
    if request.method == "DELETE":
        app.require(k, "approve")
        if (
            r["state"] != initial
            or r["paid"]
            or g.q(
                "select 1 from item where entity=? and parent=? and state!='Archived'",
                (g.e, i),
            ).fetchone()
        ):
            abort(409)
        return update(r, "Archive " + text(data.get("reason")), state="Archived")
    if r["state"] in terminal or r["state"] == "Submitted" or len(data) < 2:
        abort(409)
    changes = {}
    if "owner" in data:
        changes["owner"] = check_owner(k, data["owner"])
    if "title" in data:
        changes["title"] = text(data["title"])
    if "due" in data:
        changes["due"] = iso(data["due"])
        if changes["due"] < r["day"]:
            abort(400)
    if k in (3, 4) and r["state"] != initial:
        if (
            set(changes) - {"owner"}
            or not isinstance(data.get("details", {}), dict)
            or set(data.get("details", {})) - {"Follow-up", "Dispute", "Notes", "Email"}
        ):
            abort(409)
    if k in (6, 7) and r["state"] in ("Approved", "Acknowledged"):
        if (
            set(changes) - {"owner"}
            or not isinstance(data.get("details", {}), dict)
            or set(data.get("details", {}))
            - {
                "Closure evidence",
                "Acknowledgement",
                "Filing reference",
                "Filed date",
                "Reply date",
                "Reply reference",
            }
        ):
            abort(409)
    if "details" in data:
        info = details(k, data["details"], json.loads(r["details"]))
        if k in (3, 4) and r["state"] == initial:
            changes["amount"] = amount(info)
        changes["details"] = json.dumps(info)
    return update(r, "Edit", **changes)


@bp.post("/<name>/<int:i>/actions")
def action(name, i):
    import app

    k = modules[name]
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    a = text(data.get("action"))
    extras = {
        "comment": ["text"],
        "carry": ["quarter"],
        "settle": ["value", "date", "reference"],
        "credit": ["value", "date", "reference"],
    }
    schema(data, ["action", "version", *extras.get(a, [])])
    r = get_row(k, i)
    validate_write(r, data["version"])
    state = r["state"]
    info = json.loads(r["details"])
    if a == "comment":
        return update(r, "Comment · " + text(data["text"], 3000))
    if a in ("settle", "credit"):
        if k not in (3, 4) or state != "Approved":
            abort(409)
        if a == "credit":
            app.require(k, "approve")
        dt = iso(data["date"])
        app.unlocked(dt)
        ref = text(data["reference"], 100).upper()
        value = app.cents(text(data["value"]))
        if dt < r["day"] or not 0 < value <= r["amount"] - r["paid"]:
            abort(400, "Invalid settlement")
        sql = (
            "insert into settlement values(?,?,?,?,?)"
            if a == "settle"
            else "insert into credit values(?,?,?,?,?)"
        )
        g.q(sql, (g.e, i, ref, value, dt))
        return update(r, f"{a} {ref} INR {app.money(value)}")
    if a == "carry":
        if k != 8 or state in ("Closed", "Submitted"):
            abort(409)
        q = text(data["quarter"])
        current = info.get("Quarter") or quarter(r["day"])
        if not re.fullmatch(r"\d{4} Q[1-4]", q) or q <= current:
            abort(400)
        info["Quarter"] = q
        return update(r, "Carry " + current + " to " + q, details=json.dumps(info))
    steps = app.flows[k].split(">")
    if a in ("Approved", "Closed", "Completed", "Return", "Reopen", "Archived"):
        app.require(k, "approve")
        if a in ("Approved", "Closed", "Completed", "Return") and (
            r["maker"] == g.u
            or g.q(
                """select 1 from event where entity=? and id=? and user=? and action in ('Create','Submitted','Scheduled')""",
                (g.e, i, g.u),
            ).fetchone()
        ):
            abort(403)
    if a == "Return" and state == "Submitted":
        new = steps[0]
    elif a == "Reopen" and state == "Closed" and k in (6, 8):
        new = steps[0]
    elif k == 2 and (
        (state in ("Open", "In progress") and a == "Blocked")
        or (state == "Blocked" and a == "In progress")
    ):
        new = a
    elif state in steps and steps[steps.index(state) + 1 :][:1] == [a]:
        new = a
    else:
        abort(409, "Invalid transition")
    if (
        k == 6
        and a == "Closed"
        and not (
            info.get("Closure evidence")
            or info.get("Acknowledgement")
            or g.q(
                "select 1 from attachment where entity=? and id=?", (g.e, i)
            ).fetchone()
        )
    ):
        abort(400, "Provide closure evidence")
    if (
        k == 7
        and a == "Filed"
        and not (
            info.get("Filed date")
            and (info.get("Filing reference") or info.get("Acknowledgement"))
        )
    ):
        abort(400, "Provide filing date and reference")
    if k == 8 and a == "Closed" and not info.get("Resolution"):
        abort(400, "Provide resolution")
    return update(r, a, state=new, maker=g.u if a == "Submitted" else r["maker"])


@bp.get("/<name>/<int:i>/history")
def history(name, i):
    get_row(modules[name], i)
    l, start = page()
    return {
        "data": [
            dict(x)
            for x in g.q(
                "select stamp,seq,user,action from event where entity=? and id=? order by seq desc limit ? offset ?",
                (g.e, i, l, start),
            )
        ]
    }


@bp.post("/<name>/<int:i>/attachments")
def upload(name, i):
    import app

    r = get_row(modules[name], i)
    schema(request.form, ["version"], ["token"])
    if len(request.files.getlist("file")) != 1 or set(request.files) != {"file"}:
        abort(400)
    validate_write(r, int(request.form["version"]))
    if r["state"] in terminal:
        abort(409)
    file = request.files["file"]
    filename = text(file.filename, 200)
    if re.search(r"[/\\\x00-\x1f]", filename):
        abort(400)
    app.attach(i, r["version"] + 1)
    return update(r, "Attached " + filename), 201


@bp.get("/<name>/<int:i>/attachments/<int:v>")
def download(name, i, v):
    import app

    get_row(modules[name], i)
    f = g.q(
        "select name,body from attachment where entity=? and id=? and v=?",
        (g.e, i, number(v)),
    ).fetchone()
    if not f:
        abort(404)
    response = send_file(
        io.BytesIO(f["body"]),
        mimetype="application/octet-stream",
        download_name=f["name"],
        as_attachment=True,
    )
    app.log(i, "Download " + str(v))
    return response


@bp.route("/<name>/snapshots", methods=["GET", "POST"])
def snapshots(name):
    import app, workspace

    if name != "audit":
        abort(404)
    if request.method == "POST":
        app.require(8, "approve")
        end = iso(schema(request.get_json(), ["end"])["end"])
        if end >= str(date.today()) or end[5:] not in (
            "03-31",
            "06-30",
            "09-30",
            "12-31",
        ):
            abort(400)
        data = workspace.audit(end)
        g.q(
            "insert into audit_close(entity,period,payload,author) values(?,?,?,?)",
            (g.e, end, json.dumps(data), g.u),
        )
        app.log(None, "Captured audit register " + end)
        return {"data": data, "end": end, "provisional": True}, 201
    l, start = page()
    rows = [
        dict(row)
        for row in g.q(
            "select period,payload,author,stamp from audit_close where entity=? order by period desc limit ? offset ?",
            (g.e, l, start),
        )
    ]
    for row in rows:
        row["payload"] = json.loads(row["payload"])
    return {"data": rows, "provisional": True}
