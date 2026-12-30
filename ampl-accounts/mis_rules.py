"""Entity-scoped MIS masters and append-only classification decisions."""

import csv, io, json, re, unicodedata
from datetime import date
from flask import Blueprint, g, abort, request

bp = Blueprint("mis_rules", __name__, url_prefix="/api/mis")
LABELS = ("cleaned", "category", "subcategory", "purpose")
CATEGORIES = {"income", "expense", "loan", "void", "transfer", "other"}


def norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def rights(action="read"):
    from app import require

    require(1)
    if action != "read":
        require(1, action)


def note(action):
    from app import log

    log(None, "MIS " + action)


def fields(obj, required=(), optional=()):
    if (
        type(obj) != dict
        or set(obj) - set(required) - set(optional)
        or set(required) - obj.keys()
    ):
        abort(400, "Check required or unexpected fields")
    return obj


def text(v):
    if type(v) != str or not v.strip() or len(v) > 500 or "\x00" in v:
        abort(400, "Non-empty string required")
    return v.strip()


def number(v):
    if type(v) != int or not 0 < v < 2**63:
        abort(400, "Positive integer required")
    return v


def get(table, id):
    r = g.q(
        f"select * from {table} where entity=? and id=?", (g.e, number(id))
    ).fetchone()
    if not r:
        abort(404)
    return r


def listing(table, order="id", where="", params=()):
    rights()
    n = int(request.args.get("limit", "50"))
    start = int(request.args.get("offset", "0"))
    if not (1 <= n <= 200 and 0 <= start < 2**31):
        abort(400)
    return {
        "items": [
            dict(r)
            for r in g.q(
                f"select * from {table} where entity=? {where} order by {order} desc limit ? offset ?",
                (g.e, *params, n, start),
            )
        ]
    }


def account(account_id):
    rights()
    r = get("mis_account", account_id)
    if not r["approved_by"] or not r["active"]:
        abort(409, "Account inactive or awaiting approval")
    return r


@bp.get("/accounts")
def accounts():
    return listing("mis_account")


@bp.post("/accounts")
def add_account():
    rights("create")
    p = fields(
        request.get_json(),
        ["provider", "suffix", "name", "ledger"],
        ["legacy", "currency"],
    )
    provider = " ".join(text(p["provider"]).split())
    suffix = text(p["suffix"])
    if not re.fullmatch("[0-9]{4}", suffix) or p.get("currency", "INR") != "INR":
        abort(400, "Use four suffix digits and INR")
    name = text(p["name"])
    legacy = text(p["legacy"]) if p.get("legacy") is not None else None
    if legacy and norm(name) == norm(legacy):
        abort(409, "Alias matches account name")
    names = {norm(v) for v in (name, legacy) if v}
    for old in g.q(
        "select provider,suffix,name,legacy from mis_account where entity=?", (g.e,)
    ):
        if (
            norm(old["provider"]) == norm(provider) and old["suffix"] == suffix
        ) or names.intersection(norm(old[k]) for k in ["name", "legacy"] if old[k]):
            abort(409, "Account suffix or alias collision")
    i = g.q(
        "insert into mis_account(entity,provider,suffix,name,ledger,legacy,maker) values(?,?,?,?,?,?,?)",
        (g.e, provider, suffix, name, text(p["ledger"]), legacy, g.u),
    ).lastrowid
    note(f"account {i} created")
    return {"id": i}, 201


@bp.post("/accounts/<int:i>/<action>")
def account_action(i, action):
    rights("approve")
    fields(request.get_json())
    a = get("mis_account", i)
    if a["maker"] == g.u:
        abort(403)
    if action == "approve" and not a["approved_by"]:
        g.q(
            "update mis_account set active=1,approved_by=? where entity=? and id=?",
            (g.u, g.e, i),
        )
    elif a["approved_by"] and action in ("activate", "deactivate"):
        g.q(
            "update mis_account set active=? where entity=? and id=?",
            (action == "activate", g.e, i),
        )
    else:
        abort(409)
    note(f"account {i} {action}")
    return {"id": i}


def labels(p):
    data = {k: text(p[k]) for k in LABELS}
    if data["category"] not in CATEGORIES:
        abort(400, "Unapproved treatment")
    return data


def salary(data):
    return bool(
        re.search(
            r"\b(salary|salaries|payroll|wages?)\b",
            norm(" ".join(data[k] for k in ("subcategory", "purpose", "cleaned"))),
        )
    )


def rule(p, prev=None):
    required = (*LABELS, "pattern", "direction")
    optional = ("account_id", "match", "priority", "employee")
    fields(p, required, optional)
    labels_data = labels(p)
    direction = text(p["direction"])
    match = p.get("match", "exact")
    pattern = text(p["pattern"])
    employee = norm(text(p["employee"])) if p.get("employee") is not None else None
    scope = p.get("account_id")
    if scope is not None:
        account(scope)
    priority = p.get("priority", 0)
    if (
        type(priority) != int
        or not 0 <= priority <= 10000
        or direction not in ("credit", "debit")
        or match not in ("exact", "prefix", "contains")
    ):
        abort(400, "Invalid direction, match or priority")
    if salary(labels_data) and (
        not employee or direction != "debit" or p["category"] != "expense"
    ):
        abort(400, "Salary needs employee, debit and expense")
    version = prev["version"] + 1 if prev else 1
    i = g.q(
        """insert into mis_rule(entity,account_id,pattern,match,direction,priority,cleaned,category,subcategory,purpose,employee,version,previous,maker)
 values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            g.e,
            scope,
            pattern,
            match,
            direction,
            priority,
            *labels_data.values(),
            employee,
            version,
            prev["id"] if prev else None,
            g.u,
        ),
    ).lastrowid
    note(f"rule {i} version {version} drafted")
    return i


@bp.get("/rules")
def rules():
    return listing("mis_rule")


@bp.post("/rules")
def new_rule():
    rights("create")
    return {"id": rule(request.get_json())}, 201


@bp.post("/rules/import")
def import_rules():
    rights("create")
    if request.is_json:
        rows = request.get_json()
        if isinstance(rows, dict):
            rows = fields(rows, ["rules"])["rules"]
    else:
        data = request.files["file"]
        raw = data.read().decode("utf-8-sig")
        if data.filename.lower().endswith(".json"):
            rows = json.loads(raw)
            if isinstance(rows, dict):
                rows = fields(rows, ["rules"])["rules"]
        else:
            reader = csv.DictReader(io.StringIO(raw))
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(
                reader.fieldnames
            ):
                abort(400)
            rows = []
            for row in reader:
                if None in row or None in row.values():
                    abort(400)
                rows.append(
                    {
                        k: int(v) if k in ("priority", "account_id") else v
                        for k, v in row.items()
                        if v.strip()
                    }
                )
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        abort(400)
    ids = []
    for row in rows:
        if type(row) != dict:
            abort(400)
        for key, target in [
            ("narration", "pattern"),
            ("original_narration", "pattern"),
            ("custom_name", "cleaned"),
        ]:
            if key in row:
                if target in row:
                    abort(400)
                row[target] = row.pop(key)
        ids.append(rule(row))
    return {"ids": ids}, 201


@bp.post("/rules/<int:i>/<action>")
def transition(i, action):
    rights("create" if action == "revise" else "approve")
    r = get("mis_rule", i)
    if action == "revise":
        if r["state"] not in ("active", "inactive"):
            abort(409)
        return {"id": rule(request.get_json(), r)}, 201
    fields(request.get_json())
    if g.u == r["maker"]:
        abort(403)
    if action == "approve" and r["state"] == "draft":
        if r["previous"]:
            old = get("mis_rule", r["previous"])
            if old["state"] not in ("active", "inactive"):
                abort(409)
            g.q(
                "update mis_rule set state='superseded' where entity=? and id=?",
                (g.e, r["previous"]),
            )
        state = "active"
    elif action == "deactivate" and r["state"] == "active":
        state = "inactive"
    elif action == "activate" and r["state"] == "inactive":
        state = "active"
    else:
        abort(409)
    if r["account_id"] and state == "active":
        account(r["account_id"])
    g.q(
        "update mis_rule set state=?,approved_by=coalesce(approved_by,?) where entity=? and id=?",
        (state, g.u, g.e, i),
    )
    note(f"rule {i} {action}")
    return {"id": i, "state": state}


@bp.get("/payroll")
def payroll():
    rights("update")
    return listing("mis_payroll")


@bp.post("/payroll")
def add_payroll():
    from app import unlocked, cents

    rights("create")
    p = fields(request.get_json(), ["month", "employee", "expected", "evidence"])
    month = text(p["month"])
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
        abort(400)
    date.fromisoformat(month + "-01")
    unlocked(month)
    emp = norm(text(p["employee"]))
    expected = cents(text(p["expected"]))
    if expected <= 0:
        abort(400)
    version = g.q(
        "select coalesce(max(version),0)+1 from mis_payroll where entity=? and employee=? and month=?",
        (g.e, emp, month),
    ).fetchone()[0]
    i = g.q(
        "insert into mis_payroll(entity,employee,month,expected,evidence,maker,version) values(?,?,?,?,?,?,?)",
        (g.e, emp, month, expected, text(p["evidence"]), g.u, version),
    ).lastrowid
    note(f"payroll {i} drafted")
    return {"id": i, "version": version}, 201


@bp.post("/payroll/<int:i>/approve")
def approve_payroll(i):
    from app import unlocked

    rights("approve")
    fields(request.get_json())
    p = get("mis_payroll", i)
    unlocked(p["month"])
    if g.u == p["maker"]:
        abort(403)
    args = (g.e, p["employee"], p["month"])
    if (
        p["approved_by"]
        or g.q(
            "select 1 from mis_payroll where entity=? and employee=? and month=? and version>? and active=1",
            (*args, p["version"]),
        ).fetchone()
    ):
        abort(409)
    g.q(
        "update mis_payroll set active=0 where entity=? and employee=? and month=?",
        args,
    )
    g.q(
        "update mis_payroll set approved_by=?,active=1 where entity=? and id=?",
        (g.u, g.e, i),
    )
    note(f"payroll {i} approved")
    for row in list(
        g.q(
            """select tx_id from mis_review r join mis_tx t on t.entity=r.entity and t.id=r.tx_id where t.rejected=0 and r.entity=? and r.employee=? and substr(t.day,1,7)=? and r.payroll_id is not null and r.state='automatic'""",
            args,
        )
    ):
        classify(row["tx_id"])
    return {"id": i}


def history(i, action, payload):
    g.q(
        "insert into mis_decision(entity,tx_id,actor,action,payload) values(?,?,?,?,?)",
        (g.e, i, g.u, action, json.dumps(payload)),
    )
    note(f"transaction {i} {action}")


def match_rule(r, narration):
    pattern = norm(r["pattern"])
    if r["match"] == "exact":
        return narration == pattern
    if r["match"] == "prefix":
        return narration.startswith(pattern)
    return pattern in narration


def apply(i, data, reason, rid=None):
    g.q(
        "update mis_tx set status=?,cleaned=?,category=?,subcategory=?,purpose=?,reason=?,rule_id=? where entity=? and id=?",
        (
            "classified" if data else "review",
            *(data[k] if data else None for k in LABELS),
            reason,
            rid,
            g.e,
            i,
        ),
    )


def classify(tx_id):
    """Classify a newly imported or verified row in its caller's transaction."""
    from app import unlocked

    rights("update")
    t = get("mis_tx", tx_id)
    if t["rejected"]:
        abort(409)
    unlocked(t["day"])
    account(t["account_id"])
    old = g.q(
        "select state from mis_review where entity=? and tx_id=?", (g.e, tx_id)
    ).fetchone()
    if old and old["state"] in ("resolved", "submitted"):
        abort(409, "Manual decision underway or final")
    direction = "debit" if t["debit"] else "credit"
    matches = [
        r
        for r in g.q(
            """select * from mis_rule where entity=? and state='active' and direction=? and (account_id is null or account_id=?) order by priority desc,id""",
            (g.e, direction, t["account_id"]),
        )
        if match_rule(r, norm(t["narration"]))
    ]
    candidates = [r for r in matches if r["priority"] == matches[0]["priority"]]
    winner = candidates[0] if len(candidates) == 1 else None
    employees = {r["employee"] for r in matches if r["employee"]}
    employee = next(iter(employees)) if len(employees) == 1 else None
    reasons = []
    if not t["reconciled"]:
        reasons.append("unreconciled")
    if not matches:
        reasons.append("unknown narration")
    elif (
        not winner
        or len(employees) > 1
        or any(labels(r) != labels(winner) for r in matches)
    ):
        reasons.append("conflicting rules")
    pay = None
    if employee and t["debit"]:
        month = t["day"][:7]
        if g.q(
            """select 1 from mis_review r join mis_tx t on t.entity=r.entity and t.id=r.tx_id
    where t.rejected=0 and r.entity=? and r.employee=? and r.tx_id<? and t.debit>0 and substr(t.day,1,7)=?""",
            (g.e, employee, tx_id, month),
        ).fetchone():
            reasons.append("repeated employee payment")
        if winner and salary(winner):
            pay = g.q(
                "select * from mis_payroll where entity=? and employee=? and month=? and active=1",
                (g.e, employee, month),
            ).fetchone()
            if not pay:
                reasons.append("payroll unavailable")
            elif pay["expected"] != t["debit"]:
                reasons.append(
                    "above payroll" if t["debit"] > pay["expected"] else "below payroll"
                )
        elif winner and not winner["employee"]:
            reasons.append("ambiguous employee context")
    if winner and re.search(
        r"\b(reimburs\w*|bonus)\b",
        norm(" ".join(winner[k] for k in ["purpose", "subcategory", "cleaned"])),
    ):
        reasons.append("verify reimbursement or bonus evidence")
    if winner and salary(winner) and not employee:
        reasons.append("missing employee")
    data = None if reasons else labels(winner)
    rid = winner["id"] if data else None
    reason = ", ".join(reasons) if reasons else f"rule {rid} v{winner['version']}"
    payroll = pay["id"] if pay else None
    apply(tx_id, data, reason, rid)
    g.q(
        """insert into mis_review(entity,tx_id,employee,payroll_id,reason,state) values(?,?,?,?,?,?)
 on conflict(entity,tx_id) do update set employee=excluded.employee,payroll_id=excluded.payroll_id,
 reason=excluded.reason,state=excluded.state,version=version+1""",
        (g.e, tx_id, employee, payroll, reason, "automatic" if data else "pending"),
    )
    history(
        tx_id,
        "classified" if data else "pending",
        dict(
            reason=reason,
            matches=[r["id"] for r in matches],
            payroll=payroll,
            labels=data,
        ),
    )


@bp.get("/reviews")
def reviews():
    state = request.args.get("state", "open")
    if state not in ("pending", "submitted", "automatic", "resolved", "open"):
        abort(400)
    where = (
        "and r.state in ('pending','submitted')" if state == "open" else "and r.state=?"
    )
    rights()
    limit = int(request.args.get("limit", 50))
    offset = int(request.args.get("offset", 0))
    if not 1 <= limit <= 200 or not 0 <= offset < 2**31:
        abort(400)
    return {
        "items": [
            dict(r)
            for r in g.q(
                f"""select r.*, t.account_id,t.day,t.narration,t.debit,t.credit,t.reconciled,t.category,t.cleaned,t.subcategory,t.purpose from mis_review r join mis_tx t on t.entity=r.entity and t.id=r.tx_id where t.rejected=0 and r.entity=? {where} order by r.tx_id limit ? offset ?""",
                (g.e, *([state] if state != "open" else []), limit, offset),
            )
        ]
    }


@bp.get("/reviews/<int:i>/history")
def decisions(i):
    return listing("mis_decision", "id", "and tx_id=?", (i,))


@bp.post("/reviews/<int:i>/<action>")
def review(i, action):
    from app import unlocked

    rights("approve" if action in ("approve", "return") else "update")
    tx = get("mis_tx", i)
    unlocked(tx["day"])
    if not tx["reconciled"]:
        abort(409, "Verify source balances first")
    r = g.q("select * from mis_review where entity=? and tx_id=?", (g.e, i)).fetchone()
    if not r:
        abort(404)
    p = request.get_json()
    if not isinstance(p, dict) or number(p.get("version")) != r["version"]:
        abort(409, "Refresh review version")
    if action == "retry" and r["state"] == "pending":
        fields(p, ["version"])
        classify(i)
    elif action == "submit" and r["state"] != "submitted":
        fields(p, (*LABELS, "evidence", "version"), ["propose_rule", "employee"])
        decision = labels(p)
        decision["evidence"] = text(p["evidence"])
        employee = norm(text(p["employee"])) if "employee" in p else r["employee"]
        if salary(decision) and (
            not employee or not tx["debit"] or decision["category"] != "expense"
        ):
            abort(400, "Salary requires employee and debit expense")
        if type(p.get("propose_rule", False)) != bool:
            abort(400)
        if p.get("propose_rule"):
            decision["draft"] = rule(
                {
                    **labels(p),
                    "pattern": tx["narration"],
                    "account_id": tx["account_id"],
                    "direction": "debit" if tx["debit"] else "credit",
                    "employee": employee,
                }
            )
        g.q(
            """update mis_review set employee=?,state='submitted',proposed=?,maker=?,approved_by=null,version=version+1 where entity=? and tx_id=?""",
            (employee, json.dumps(decision), g.u, g.e, i),
        )
        apply(i, None, "manual decision awaiting approval")
        history(i, "submitted", decision)
    elif action in ("approve", "return") and r["state"] == "submitted":
        if g.u in (r["maker"], tx["maker"]):
            abort(403)
        fields(p, ["version", "evidence"])
        evidence = text(p["evidence"])
        accepted = action == "approve"
        data = json.loads(r["proposed"])
        reason = "manual decision approved" if accepted else "returned for review"
        apply(i, data if accepted else None, reason)
        g.q(
            """update mis_review set state=?,reason=?,approved_by=?,version=version+1 where entity=? and tx_id=?""",
            ("resolved" if accepted else "pending", reason, g.u, g.e, i),
        )
        history(i, action, dict(evidence=evidence, proposal=data))
    else:
        abort(409)
    return dict(
        g.q(
            "select tx_id,version,state,reason from mis_review where entity=? and tx_id=?",
            (g.e, i),
        ).fetchone()
    )
