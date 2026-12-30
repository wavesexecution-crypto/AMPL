"""Entity-scoped statement ingestion. All database amounts are integer minor units."""

import csv, io, json, re, zipfile, hashlib, time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from flask import g, request, abort, Blueprint, current_app
from openpyxl import load_workbook
from xml.etree import ElementTree
from werkzeug.exceptions import HTTPException

bp = Blueprint("mis_import", __name__, url_prefix="/api/mis")


def permission(action):
    from app import require

    require(1)
    require(1, action)


def parse_day(value):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y"):
        try:
            d = datetime.strptime(value, fmt).date()
            if 1900 <= d.year < 9999:
                return d
        except ValueError:
            pass
    raise ValueError("Invalid transaction date")


def amount(s, signed=False):
    if not isinstance(s, str):
        raise ValueError("Provide amount as decimal text")
    s = s.strip()
    if (
        not re.fullmatch(r"-?(?:\d{1,12}|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d{1,2})?", s)
        or len(s) > 20
        or (s.startswith("-") and not signed)
    ):
        raise ValueError("Invalid monetary amount")
    v = int(Decimal(s.replace(",", "")) * 100)
    if abs(v) >= 10**14:
        raise ValueError("Amount out of range")
    return v


def excel(data):
    # Use XML decimal strings for numeric cells instead of converting through floats.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(f.file_size for f in z.infolist()) > 12_000_000:
            abort(413)
        wb = load_workbook(io.BytesIO(data), read_only=True)
        if len(wb.sheetnames) != 1:
            abort(422, "Use one worksheet per statement")
        sh = wb.active
        if (
            not sh.max_row
            or sh.max_row > 5001
            or not sh.max_column
            or sh.max_column > 60
        ):
            abort(422, "Check worksheet dimensions")
        xml = ElementTree.fromstring(z.read(sh._worksheet_path))
        numbers = {
            c.get("r"): c.findtext("{*}v")
            for c in xml.iterfind(".//{*}c")
            if c.get("t", "n") == "n"
        }
        result = []
        for row in sh:
            vals = []
            for cell in row:
                val = cell.value
                if cell.data_type in ("f", "e", "b"):
                    abort(422, "Use literal statement values")
                if isinstance(val, datetime):
                    val = val.date()
                if isinstance(val, float):
                    val = numbers[cell.coordinate]
                vals.append("" if val is None else str(val))
            result.append(vals)
        wb.close()
        return result


def read_table(data, name):
    try:
        if name.lower().endswith(".xlsx"):
            rows = excel(data)
        elif name.lower().endswith(".csv"):
            rows = list(
                csv.reader(
                    io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
                )
            )
        else:
            abort(415, "Expected CSV or XLSX")
    except HTTPException:
        raise
    except Exception:
        abort(422, "Unreadable statement")
    if not 2 <= len(rows) <= 5001 or not 1 <= len(rows[0]) <= 60:
        abort(422, "Expected 1–5000 data rows")
    aliases = {
        "transaction_date": "date",
        "txn_date": "date",
        "particular": "narration",
        "particulars": "narration",
        "description": "narration",
        "ref": "reference",
        "transaction_id": "reference",
        "transaction_reference": "reference",
        "source_transaction_reference": "reference",
        "account_id": "account",
        "source_account_identifier": "account",
        "account_suffix": "account",
        "withdrawal": "debit",
        "deposit": "credit",
        "running_balance": "balance",
    }
    keys = [re.sub(r"\W+", "_", c.strip().lower()) for c in rows[0]]
    keys = [aliases.get(k, k) for k in keys]
    if (
        "" in keys
        or len(keys) != len(set(keys))
        or not {"date", "narration", "debit", "credit"} <= set(keys)
    ):
        abort(422, "Need unique headers including date, narration, debit and credit")
    return [(dict(zip(keys, row)), row, len(row) == len(keys)) for row in rows[1:]]


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def parse_rows(records, account, opening):
    rows = []
    errors = []
    refs = set()
    running = opening
    for i, (fields, raw, valid) in enumerate(records, 2):
        try:
            if not valid:
                raise ValueError("Row length differs from header")
            if not any(fields.values()):
                raise ValueError("Blank row")
            if "account" in fields and fields["account"].strip() not in (
                account["suffix"],
                account["name"],
                account["legacy"] or None,
            ):
                raise ValueError("Account identifier mismatch")
            if (
                fields.get("currency", account["currency"]).strip().upper()
                != account["currency"]
            ):
                raise ValueError("Currency mismatch")
            d = parse_day(fields["date"].strip())
            note = fields["narration"]
            if not note.strip() or len(note) > 4000:
                raise ValueError("Invalid narration")
            debit, credit = [
                amount(fields[k].strip() or "0") for k in ("debit", "credit")
            ]
            if bool(debit) == bool(credit):
                raise ValueError("Supply exactly one positive debit or credit")
            ref = fields.get("reference", "").strip()
            if len(ref) > 300 or (ref and ref in refs):
                raise ValueError("Invalid or duplicate transaction reference")
            refs.add(ref)
            running += credit - debit
            if (
                fields.get("balance", "").strip()
                and amount(fields["balance"], True) != running
            ):
                raise ValueError("Statement running balance mismatch")
            fingerprint = digest(
                [d.isoformat(), " ".join(note.casefold().split()), debit, credit]
            )
            rows.append(
                dict(
                    day=d.isoformat(),
                    month=d.strftime("%Y-%m"),
                    quarter=(d.month - 4) % 12 // 3 + 1,
                    fy=d.year - int(d.month < 4),
                    narration=note,
                    ref=ref,
                    debit=debit,
                    credit=credit,
                    balance=running,
                    source_row=i,
                    raw=raw,
                    fingerprint=fingerprint,
                )
            )
        except ValueError as exc:
            errors.append(dict(source_row=i, reason=str(exc)))
    return rows, errors, running


def duplicates(account_id, source, rows):
    ambiguous = []
    for r in rows:
        if (
            r["ref"]
            and g.q(
                "SELECT 1 FROM mis_tx WHERE entity=? AND account_id=? AND source=? AND ref=? AND rejected=0",
                (g.e, account_id, source, r["ref"]),
            ).fetchone()
        ):
            abort(409, "Previously posted reference at row " + str(r["source_row"]))
        if g.q(
            """SELECT 1 FROM mis_tx WHERE entity=? AND account_id=? AND rejected=0 AND
            ((source!=? AND ((ref=? AND ref!='') OR (day=? AND debit=? AND credit=?)))
             OR (fingerprint=? AND (ref='' OR ?='')))""",
            (
                g.e,
                account_id,
                source,
                r["ref"],
                r["day"],
                r["debit"],
                r["credit"],
                r["fingerprint"],
                r["ref"],
            ),
        ).fetchone():
            ambiguous.append(r["source_row"])
    return ambiguous


def get_batch(i):
    b = g.q("SELECT * FROM mis_batch WHERE entity=? AND id=?", (g.e, i)).fetchone()
    if not b:
        abort(404)
    return b


def describe(b):
    info = {
        k: b[k]
        for k in [
            "id",
            "status",
            "maker",
            "account_id",
            "source",
            "opening",
            "closing",
            "computed",
            "verified_opening",
            "verified_closing",
            "verifier",
            "created",
            "digest",
        ]
    }
    payload = json.loads(b["payload"])
    info["rows"] = payload["rows"]
    info["statement_id"] = payload.get("statement_id", "")
    info["overlap_rows"] = payload["overlap"]
    return info


def body(keys):
    data = request.get_json() if request.is_json else {}
    if not isinstance(data, dict) or set(data) - set(keys):
        abort(400, "Invalid body")
    return data


def stage(account, source, name, data, records, params, checkpoint=None):
    from app import log

    try:
        opening = amount(params.get("opening"), True)
        closing = (
            None
            if params.get("closing") in (None, "")
            else amount(params["closing"], True)
        )
    except ValueError as exc:
        abort(422, str(exc))
    aid = account["id"]
    rows, errors, running = parse_rows(records, account, opening)
    if not rows and not errors:
        abort(422, "No transactions")
    if not errors and closing is not None and closing != running:
        errors.append({"reason": "Closing balance mismatch"})
    if errors:
        return {"errors": errors, "row_count": len(records), "computed": running}, 422
    statement_id = params.get("statement_id", "").strip()
    if len(statement_id) > 100:
        abort(422, "Statement identifier too long")
    if any(a["day"] > b["day"] for a, b in zip(rows, rows[1:])):
        abort(
            422,
            "Statement must follow ascending transaction dates and source running order",
        )
    identity = digest(
        [statement_id, opening, [[r["ref"], r["fingerprint"]] for r in rows]]
    )
    old = g.q(
        "SELECT * FROM mis_batch WHERE entity=? AND account_id=? AND source=? AND digest=? AND status!='cancelled'",
        (g.e, aid, source, identity),
    ).fetchone()
    if old:
        if old["opening"] != opening or old["closing"] != closing:
            abort(409, "Same rows with changed balances")
        return dict(describe(old), replayed=True)
    overlap = duplicates(aid, source, rows)
    payload = json.dumps(
        {
            "rows": rows,
            "statement_id": statement_id,
            "overlap": overlap,
            "ledger": account["ledger"],
            "currency": account["currency"],
        }
    )
    i = g.q(
        """INSERT INTO mis_batch(entity,account_id,maker,source,digest,original,filename,payload,opening,closing,computed,status,checkpoint)
 VALUES (?,?,?,?,?,?,?,?,?,?,?,'draft',?)""",
        (
            g.e,
            aid,
            g.u,
            source,
            identity,
            data,
            name,
            payload,
            opening,
            closing,
            running,
            checkpoint,
        ),
    ).lastrowid
    log(None, f"MIS preview {i} ({len(rows)} rows)")
    return describe(get_batch(i)), 201


@bp.post("/imports/preview")
def preview():
    from mis_rules import account

    permission("create")
    if (
        set(request.form)
        - {"account_id", "opening", "closing", "token", "statement_id"}
        or any(len(request.form.getlist(key)) != 1 for key in request.form)
        or set(request.files) != {"file"}
        or len(request.files.getlist("file")) != 1
    ):
        abort(400, "Invalid statement fields")
    aid = request.form.get("account_id", type=int)
    if aid is None or not 0 < aid < 2**63:
        abort(422, "Invalid account")
    a = account(aid)
    f = request.files["file"]
    data = f.read()
    name = Path(f.filename or "").name
    return stage(a, "bank", name, data, read_table(data, name), request.form)


@bp.get("/imports/<int:i>")
def inspect_batch(i):
    permission("read")
    return describe(get_batch(i))


@bp.get("/imports")
def batches():
    permission("read")
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(400)
    if not 1 <= page <= 100000:
        abort(400)
    return {
        "page": page,
        "items": [
            dict(r)
            for r in g.q(
                "SELECT id,account_id,source,status,maker,created,opening,closing,computed FROM mis_batch WHERE entity=? ORDER BY id DESC LIMIT 50 OFFSET ?",
                (g.e, (page - 1) * 50),
            )
        ],
    }


@bp.post("/imports/<int:i>/cancel")
def cancel(i):
    from app import log

    permission("create")
    b = get_batch(i)
    if b["maker"] != g.u:
        abort(403)
    if b["status"] != "draft":
        abort(409)
    g.q("UPDATE mis_batch SET status='cancelled' WHERE entity=? AND id=?", (g.e, i))
    log(None, f"MIS preview cancelled {i}")
    return {"id": i, "status": "cancelled"}


def checked(b):
    from app import unlocked
    from mis_rules import account

    a = account(b["account_id"])
    p = json.loads(b["payload"])
    if p["currency"] != a["currency"] or p["ledger"] != a["ledger"]:
        abort(409, "Account mapping changed")
    for day in set(r["day"] for r in p["rows"]):
        unlocked(day)
    return p


@bp.post("/imports/<int:i>/commit")
def commit(i):
    from app import log
    from mis_rules import classify

    permission("create")
    b = get_batch(i)
    if b["maker"] != g.u:
        abort(403)
    if b["status"] in ("committed", "verified"):
        return describe(b)
    if b["status"] != "draft":
        abort(409)
    body([])
    p = checked(b)
    if g.q(
        "SELECT 1 FROM mis_batch WHERE entity=? AND account_id=? AND status='verified' AND id>?",
        (g.e, b["account_id"], i),
    ).fetchone():
        abort(409, "Earlier draft is stale. Cancel and preview again")
    overlapping = duplicates(b["account_id"], b["source"], p["rows"])
    if overlapping != p["overlap"]:
        abort(409, "Statement overlap changed. Cancel draft and preview again")
    for r in p["rows"]:
        d = dict(
            r,
            entity=g.e,
            batch_id=i,
            maker=g.u,
            source=b["source"],
            currency=p["currency"],
            account_id=b["account_id"],
            ledger=p["ledger"],
        )
        d["raw"] = json.dumps(r["raw"], ensure_ascii=False)
        tid = g.q(
            """INSERT INTO mis_tx(entity,batch_id,maker,source,currency,account_id,ledger,day,month,quarter,fy,narration,ref,debit,credit,balance,source_row,raw,fingerprint)
  VALUES(:entity,:batch_id,:maker,:source,:currency,:account_id,:ledger,:day,:month,:quarter,:fy,:narration,:ref,:debit,:credit,:balance,:source_row,:raw,:fingerprint)""",
            d,
        ).lastrowid
        classify(tid)
    g.q("UPDATE mis_batch SET status='committed' WHERE entity=? AND id=?", (g.e, i))
    log(None, f"MIS statement {i} committed pending reconciliation")
    return describe(get_batch(i))


@bp.post("/imports/<int:i>/verify")
def verify(i):
    from app import log
    from mis_rules import classify

    permission("approve")
    b = get_batch(i)
    if b["maker"] == g.u:
        abort(403)
    if b["status"] != "committed":
        abort(409)
    p = checked(b)
    data = body(["opening", "closing", "evidence", "distinct_rows"])
    evidence = data.get("evidence")
    if not isinstance(evidence, str) or not 1 <= len(evidence.strip()) <= 1000:
        abort(422, "Evidence required")
    if p["overlap"] != data.get("distinct_rows", []):
        abort(409, "Confirm each possible duplicate by source row")
    try:
        opening = amount(data.get("opening"), True)
        closing = amount(data.get("closing"), True)
    except ValueError as exc:
        abort(422, str(exc))
    if b["opening"] != opening or b["computed"] != closing:
        abort(409, "Independent balance check failed")
    last_day = g.q(
        "select max(day) from mis_tx where entity=? and account_id=? and reconciled=1 and rejected=0",
        (g.e, b["account_id"]),
    ).fetchone()[0]
    if last_day and p["rows"][0]["day"] < last_day:
        abort(409, "Backdated statement would invalidate the balance chain")
    # Only accept statements extending the reconciled chain in source order.
    prev = g.q(
        """SELECT verified_closing FROM mis_batch WHERE entity=? AND account_id=? AND status='verified'
 ORDER BY verified_at DESC,id DESC LIMIT 1""",
        (g.e, b["account_id"]),
    ).fetchone()
    if prev and prev[0] != opening:
        abort(409, "Opening differs from previous verified close")
    if g.q(
        "SELECT 1 FROM mis_batch WHERE entity=? AND account_id=? AND status='committed' AND id<?",
        (g.e, b["account_id"], i),
    ).fetchone():
        abort(409, "Verify earlier statement first")
    g.q(
        """UPDATE mis_batch SET status='verified',verifier=?,evidence=?,verified_at=CURRENT_TIMESTAMP,
 verified_opening=?,verified_closing=? WHERE entity=? AND id=?""",
        (g.u, evidence.strip(), opening, closing, g.e, i),
    )
    g.q("UPDATE mis_tx SET reconciled=1 WHERE entity=? AND batch_id=?", (g.e, i))
    ids = list(
        g.q(
            "SELECT id FROM mis_tx WHERE entity=? AND batch_id=? ORDER BY source_row",
            (g.e, i),
        )
    )
    for (tid,) in ids:
        classify(tid)
    if b["source"] == "zoho":
        g.q(
            """INSERT INTO mis_sync(entity,account_id,checkpoint,batch_id) VALUES(?,?,?,?)
  ON CONFLICT(entity,account_id) DO UPDATE SET checkpoint=excluded.checkpoint,batch_id=excluded.batch_id
  WHERE excluded.checkpoint>=mis_sync.checkpoint""",
            (g.e, b["account_id"], b["checkpoint"], i),
        )
    log(None, f"MIS statement {i} balances independently verified")
    return describe(get_batch(i))


class ZohoReader:
    """Read-only banktransactions endpoint. The injected transport returns (status, bytes)."""

    def __init__(self, get, sleep=time.sleep):
        self.get = get
        self.sleep = sleep

    def pages(self, org, account, start, end):
        for page in range(1, 101):
            params = dict(
                organization_id=org,
                account_id=account,
                date_start=start,
                date_end=end,
                sort_column="date",
                page=page,
                per_page=100,
            )
            for attempt in range(4):
                try:
                    status, raw = self.get("/books/v3/banktransactions", params)
                except (TimeoutError, ConnectionError):
                    status = 503
                if status == 200:
                    break
                if status not in (429, 500, 502, 503, 504) or attempt == 3:
                    abort(502, "Zoho read failed")
                self.sleep(2**attempt)
            try:
                doc = json.loads(raw, parse_float=str)
                records = doc["banktransactions"]
                if doc["code"] != 0 or not isinstance(records, list):
                    raise ValueError
                more = doc.get("page_context", {}).get(
                    "has_more_page", len(records) >= 100
                )
                if not isinstance(more, bool):
                    raise ValueError
            except (ValueError, KeyError, TypeError, AttributeError):
                abort(502, "Invalid Zoho page")
            yield records, raw
            if not more:
                return
        abort(502, "Page limit exceeded")


@bp.post("/zoho/preview")
def zoho():
    from mis_rules import account

    permission("create")
    data = body(["account_id", "opening", "closing", "start", "end"])
    aid = data.get("account_id")
    if type(aid) != int or not 0 < aid < 2**63:
        abort(400)
    a = account(aid)
    connection = current_app.config.get("MIS_ZOHO_READERS", {}).get((g.e, aid))
    if not connection:
        abort(503, "Zoho Books is not connected")
    org, external, reader = connection
    last = g.q(
        "SELECT checkpoint FROM mis_sync WHERE entity=? AND account_id=?", (g.e, aid)
    ).fetchone()
    try:
        start = parse_day(data.get("start", last[0] if last else ""))
        end = parse_day(data.get("end", ""))
        if end < start or (last and start.isoformat() > last[0]):
            raise ValueError
    except (TypeError, ValueError):
        abort(422, "Provide a contiguous date range")
    records = []
    pages = []
    skipped = 0
    for rows, raw in reader.pages(org, external, str(start), str(end)):
        pages.append(raw)
        if sum(map(len, pages)) > 5_000_000:
            abort(413)
        for row in rows:
            if (
                not isinstance(row, dict)
                or row.get("account_id") != external
                or row.get("debit_or_credit") not in ("debit", "credit")
            ):
                abort(502, "Invalid source account or direction")
            try:
                ref = row["transaction_id"]
                day = parse_day(row["date"])
                if (
                    not isinstance(ref, str)
                    or not ref.strip()
                    or not start <= day <= end
                ):
                    raise ValueError
                if row.get("status") == "excluded":
                    abort(422, "Resolve excluded Zoho transactions before import")
                fields = dict(
                    date=str(day),
                    reference=ref,
                    narration=row.get("description") or row.get("payee") or "",
                    currency=row["currency_code"],
                    debit="",
                    credit="",
                )
                fields[row["debit_or_credit"]] = str(row["amount"])
                if not all(isinstance(v, str) for v in fields.values()):
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                abort(502, "Invalid Zoho data")
            old = g.q(
                "SELECT raw FROM mis_tx WHERE entity=? AND account_id=? AND source='zoho' AND ref=? AND reconciled=1",
                (g.e, aid, ref.strip()),
            ).fetchone()
            if old:
                if json.loads(old[0]) != row:
                    abort(409, "Zoho transaction revision needs review")
                skipped += 1
            else:
                records.append((fields, row, True))
    if not records:
        return {
            "rows": [],
            "already_verified": skipped,
            "checkpoint": last[0] if last else None,
        }
    if len(records) > 5000:
        abort(413)
    return stage(
        a,
        "zoho",
        "banktransactions.json",
        b"[" + b",".join(pages) + b"]",
        records,
        data,
        str(end),
    )


@bp.post("/imports/<int:i>/reject")
def reject(i):
    from app import log, unlocked

    permission("approve")
    b = get_batch(i)
    if b["maker"] == g.u:
        abort(403)
    if b["status"] != "committed":
        abort(409)
    data = body(["evidence"])
    evidence = data.get("evidence")
    if not isinstance(evidence, str) or not 1 <= len(evidence.strip()) <= 1000:
        abort(422, "Evidence required")
    for r in g.q("SELECT id,day FROM mis_tx WHERE entity=? AND batch_id=?", (g.e, i)):
        unlocked(r["day"])
        g.q(
            "UPDATE mis_review SET state='resolved', reason='statement rejected',approved_by=?,version=version+1 WHERE entity=? AND tx_id=?",
            (g.u, g.e, r["id"]),
        )
        g.q(
            "INSERT INTO mis_decision(entity,tx_id,actor,action,payload) VALUES(?,?,?,'reject statement',?)",
            (g.e, r["id"], g.u, json.dumps(data)),
        )
    g.q(
        "UPDATE mis_tx SET rejected=1,reason='statement rejected' WHERE entity=? AND batch_id=?",
        (g.e, i),
    )
    g.q(
        "UPDATE mis_batch SET status='cancelled',verifier=?,verified_at=CURRENT_TIMESTAMP,evidence=? WHERE entity=? AND id=?",
        (g.u, evidence, g.e, i),
    )
    log(None, f"MIS rejected statement {i}")
    return describe(get_batch(i))
