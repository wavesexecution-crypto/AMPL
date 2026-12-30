import csv, io, re, zipfile, json, hashlib, secrets
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from email import policy
from email.parser import BytesParser
from functools import lru_cache
from flask import g, request, abort, render_template, redirect, flash

types = {
    "Income": 1,
    "Expense": 1,
    "Cash in": 1,
    "Cash out": 1,
    "Task": 2,
    "Purchase": 3,
    "Sale": 4,
    "File": 5,
    "Email": 6,
    "GST": 7,
    "TDS": 7,
    "Audit": 8,
}
aliases = {
    "ref": "ref|reference|reference no|invoice no|invoice number|bill no|voucher no|vch no|transaction id|utr|chq ref no|cheque no|query id|document no|chq no ref no|acknowledgement no",
    "title": "title|particulars|narration|description|party name|party|subject|query|task|details|transaction details|ledger name|finding",
    "day": "date|day|invoice date|transaction date|txn date|voucher date|posting date|bill date|received date|value date",
    "due": "due|due date|deadline|payment due date",
    "kind": "category|type|voucher type|vch type|module|return type|transaction type",
    "amount": "amount|value|total|net amount|invoice value|invoice amount|grand total|gross amount|amount inr|total amount|net payable",
    "debit": "debit|debit amount|withdrawal|withdrawal amt|withdrawals|dr|debit inr",
    "credit": "credit|credit amount|deposit|deposit amt|deposits|cr|credit inr",
    "party": "vendor|supplier|customer|client|regulator|party name|vendor name|customer name|gstin|folder|risk|priority",
    "match": "invoice ref|against invoice|invoice reference",
    "period": "period|tax period|quarter|return period",
}


def norm(s):
    return re.sub("[^a-z0-9]+", " ", str(s).lower()).strip()


lookup = {x: k for k, values in aliases.items() for x in values.split("|")}


def iso(s):
    s = str(s).split(" 00:00:00")[0].strip()
    for fmt in (
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d.%m.%Y",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%d %b %Y",
        "%d/%m/%y",
        "%Y/%m/%d",
        "%d %B %Y",
    ):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return s


def money(s):
    s = re.sub(r"(?i)^(?:₹|inr|rs\.?)\s*", "", str(s).strip())
    s = re.sub(r"(?i)\s*(dr|cr)$", "", s)
    if re.fullmatch(r"\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d{1,2})?", s):
        s = s.replace(",", "")
    return s


def classify(s):
    s = norm(s)
    for k in types:
        if norm(k) == s:
            return k
    for pattern, k in [
        ("sales?|receivable|revenue invoice", "Sale"),
        ("purchases?|payable|vendor invoice", "Purchase"),
        ("receipt|deposit|cr", "Cash in"),
        ("payment|withdrawal|dr", "Cash out"),
        ("gst|gstr", "GST"),
        ("tds", "TDS"),
        ("audit query", "Audit"),
        ("regulator", "Email"),
    ]:
        if re.match("(" + pattern + r")(\b|\d)", s):
            return k
    return ""


def tables(data, ext):
    if ext == ".xlsx":
        from openpyxl import load_workbook

        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(f.file_size for f in z.infolist()) > 20000000:
                raise ValueError
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        for sh in book:
            if sh.sheet_state == "visible":
                if (sh.max_row or 0) > 1500 or (sh.max_column or 0) > 100:
                    raise ValueError
                yield sh.title, sh.values
    elif ext == ".xls":
        import xlrd

        book = xlrd.open_workbook(file_contents=data)
        for sh in book.sheets():
            if sh.nrows > 1500 or sh.ncols > 100:
                raise ValueError
            yield sh.name, (
                [
                    (
                        xlrd.xldate_as_datetime(c.value, book.datemode)
                        if c.ctype == 3
                        else c.value
                    )
                    for c in sh.row(i)
                ]
                for i in range(sh.nrows)
            )
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252")
        delim = max(
            ",;\t",
            key=lambda x: max(
                (line.count(x) for line in text.splitlines()[:25]), default=0
            ),
        )
        yield "CSV", csv.reader(io.StringIO(text), delimiter=delim)


def spreadsheet(data, ext, hint):
    for sheet, rows in tables(data, ext):
        any_content = False
        cols = {}
        for n, row in enumerate(rows, 1):
            cells = [str(x).strip() if x is not None else "" for x in row]
            if not any(cells):
                continue
            any_content = True
            found = {
                lookup[norm(x)]: i for i, x in enumerate(cells) if norm(x) in lookup
            }
            if (
                len(found) >= 2
                and ("day" in found or "ref" in found)
                and not iso(cells[0])[:4].isdigit()
            ):
                cols = found
                continue
            if not cols:
                continue
            r = {k: cells[i] for k, i in cols.items() if i < len(cells)}
            if not any(r.values()):
                continue
            if not r.get("title"):
                r["title"] = r.get("party", "")
            r["original"] = " · ".join(f"{k} = {v}" for k, v in r.items() if v)[:2000]
            kind = hint or classify(r.get("kind", "")) or classify(sheet)
            sides = [
                x
                for x in ["debit", "credit"]
                if money(r.get(x, "")) not in ("", "-", "0", "0.00", "0.0")
            ]
            if len(sides) == 1:
                if not kind and "kind" not in cols:
                    kind = "Cash in" if sides[0] == "credit" else "Cash out"
                if not r.get("amount"):
                    r["amount"] = r[sides[0]]
            if hint and r.get("kind") and classify(r["kind"]) != hint:
                r["warning"] = "Destination overrides source type"
            if (
                len(sides) == 1
                and kind in ("Cash in", "Cash out")
                and (kind == "Cash in") != (sides[0] == "credit")
            ):
                r["warning"] = "Confirm debit or credit direction"
            if len(sides) > 1:
                r["warning"] = "Both debit and credit populated"
            if not kind:
                r["warning"] = "Check source type " + r.get("kind", "")
            if r.get("ref", "").endswith(".0") and r["ref"][:-2].isdigit():
                r["ref"] = r["ref"][:-2]
            if kind in ("Cash in", "Cash out") and not r.get("match"):
                m = re.search(r"\bINV[-/][A-Z0-9/-]+", r["title"], re.I)
                if m:
                    r["match"] = m[0]
            r.update(kind=kind, line=f"{sheet} · {n}")
            yield r
        if not cols and any_content:
            raise ValueError("Missing headers")


@lru_cache(maxsize=1)
def engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def ocr(data):
    import numpy as np
    from PIL import Image

    im = Image.open(io.BytesIO(data))
    if im.width * im.height > 16000000:
        raise ValueError
    im.thumbnail((2200, 2200))
    result, _ = engine()(np.array(im.convert("RGB"))[:, :, ::-1].copy())
    return "\n".join(x[1] for x in result or [])


def document(data, ext, hint, name):
    r = {
        "line": name,
        "kind": hint,
        "warning": "Verify extracted fields against original",
    }
    if hint == "File":
        return dict(
            r,
            title=name,
            ref=hashlib.sha256(data).hexdigest()[:12],
            day=str(date.today()),
            party="Imports",
        )
    if ext == ".eml":
        from email.utils import parsedate_to_datetime, parseaddr

        msg = BytesParser(policy=policy.default).parsebytes(data)
        body = msg.get_body(preferencelist=("plain",))
        return dict(
            r,
            kind="Email",
            title=str(msg.get("Subject", "")),
            day=(
                str(parsedate_to_datetime(msg["Date"]).date())
                if msg.get("Date")
                else ""
            ),
            party=parseaddr(str(msg.get("From", "")))[1],
            ref=str(msg.get("Message-ID") or hashlib.sha256(data).hexdigest()[:16]),
            notes=body.get_content()[:5000] if body else "",
        )
    if ext == ".pdf":
        import fitz

        parts = []
        with fitz.open(stream=data, filetype="pdf") as doc:
            if not 1 <= len(doc) <= 8:
                raise ValueError
            for p in doc:
                t = p.get_text()
                if len(t.strip()) < 30:
                    zoom = min(2.5, 2100 / max(p.rect.width, p.rect.height))
                    t = ocr(p.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png"))
                parts.append(t)
        text = "\n".join(parts)
    else:
        text = ocr(data)

    def grab(pat, val=r"[^\r\n]+"):
        m = re.search(r"(?im)^\s*(?:" + pat + r")\s*[:#-]?\s*(" + val + ")", text)
        return m[1].strip() if m else ""

    kind = hint or (
        "GST"
        if re.search(r"GSTR[- ]?\d", text, re.I)
        else "TDS" if re.search(r"TDS (return|statement)", text, re.I) else ""
    )
    party = grab(r"vendor|supplier|customer|bill to|party name")
    r.update(
        kind=kind,
        ref=grab(
            r"invoice\s*(?:number|no\.?|#)|bill no\.?|arn|acknowledgement (?:no\.?|number)",
            r"[\w./-]+",
        ),
        day=grab("invoice date|date|filing date"),
        due=grab("due date|payment due"),
        amount=grab(
            r"grand total|invoice total|amount due|net payable|total amount|total payable|total",
            r"(?:₹|INR|Rs\.?)?\s*[\d,.]+",
        ),
        party=party,
        title=party or name,
        notes=text[:4000],
    )
    return r


fields = ["kind", "ref", "title", "day", "due", "amount", "party", "match", "period"]


def setup(db):
    db.execute(
        """create table if not exists intake(key text primary key, entity text, maker text, name text, payload text, source blob, status text, stamp text default current_timestamp, reviewer text)"""
    )


def prepare(r):
    for f in fields:
        r[f] = str(r.get(f, "")).strip()
    r["ref"] = r["ref"].upper()
    r["match"] = r["match"].upper()
    r["day"] = iso(r["day"])
    r["due"] = iso(r["due"])
    r["amount"] = money(r["amount"])
    return r


def validate(rows, api):
    seen = set()
    targets = set()
    for r in rows:
        errors = r["errors"] = []
        k = types.get(r["kind"])
        r["target"] = None
        if r.get("skip"):
            continue
        if not k:
            errors.append("Choose destination")
        if not r["ref"] or not r["title"]:
            errors.append("Reference and title required")
        if max(map(len, (r["title"], r["ref"], r["party"], r["match"]))) > 400:
            errors.append("Field too long")
        key = (k, r["ref"])
        if (
            key in seen
            or g.q(
                "select 1 from item where entity=? and kind=? and ref=?", (g.e, *key)
            ).fetchone()
        ):
            errors.append("Duplicate reference")
        seen.add(key)
        try:
            dt = date.fromisoformat(r["day"])
            if str(dt) != r["day"] or not 1900 <= dt.year <= 9998:
                raise ValueError
            if r["due"] and date.fromisoformat(r["due"]) < dt:
                raise ValueError
        except ValueError:
            errors.append("Check date and deadline")
        if g.q(
            "select 1 from locks where entity=? and month=?", (g.e, r["day"][:7])
        ).fetchone():
            errors.append("Locked period")
        if k in (1, 3, 4):
            if (
                not re.fullmatch(r"\d{1,11}(?:\.\d{1,2})?", r["amount"])
                or Decimal(r["amount"]) <= 0
            ):
                errors.append("Check positive amount")
                continue
            r["value"] = api.cents(r["amount"])
        else:
            r["value"] = 0
        if r["kind"] in ("Cash in", "Cash out"):
            if g.q(
                "select 1 from settlement where entity=? and reference=?",
                (g.e, r["ref"]),
            ).fetchone():
                errors.append("Already settled")
            if r["match"]:
                target = 4 if r["kind"] == "Cash in" else 3
                api.require(target)
                invoice = g.q(
                    "select id from item where entity=? and ref=? and kind=? and state='Approved'",
                    (g.e, r["match"], target),
                ).fetchone()
                if not invoice:
                    errors.append("No approved invoice match")
                else:
                    inv = api.record(invoice[0])
                    if (
                        inv["amount"] - inv["paid"] != r["value"]
                        or inv["day"] > r["day"]
                        or invoice[0] in targets
                    ):
                        errors.append("Check balance, date or repeated match")
                    else:
                        r["target"] = invoice[0]
                        targets.add(invoice[0])
            elif not r.get("standalone"):
                errors.append("Enter invoice ref or confirm standalone cash")
        elif r["match"]:
            errors.append("Matching is for cash only")
        if k == 6 and r["party"] and "@" not in r["party"] and not r.get("verified"):
            r["warning"] = "Check sender or regulator"
        if k in (2, 3, 4, 6, 7, 8) and not r["due"] and not r.get("verified"):
            r["warning"] = "No deadline supplied. Enter one or verify same-day due date"
        if r.get("warning") and not r.get("verified"):
            errors.append("Confirm original")
    return any(r["errors"] for r in rows)


def post(batch, rows, api):
    for r in rows:
        if r["skip"]:
            continue
        kind = r["kind"]
        k = types[kind]
        api.require(k, "approve")
        api.unlocked(r["day"])
        detail = {
            api.fields[k]: kind if k in (1, 7) else r["party"] or r["title"],
            "Source": batch["name"],
            "Source row": r["line"],
            "Notes": r.get("notes", ""),
        }
        if k == 7:
            detail.update(Period=r["period"], Registration=r["party"])
        if k == 8:
            detail.update(Quarter=r["period"])
        if k == 6:
            detail.update(Sender=r["party"])
        if k == 1:
            detail.update(Account=r["party"] or r["title"])
        if k in (3, 4):
            detail["Imported invoice total"] = r["amount"]
        state = (
            "Published"
            if k == 1
            else "Approved" if k in (3, 4) else api.flows[k].split(">")[0]
        )
        parent = r["target"]
        if parent:
            mod = api.record(parent)["kind"]
            api.require(mod, "approve")
            api.unlocked(api.record(parent)["day"])
            g.q(
                "insert into settlement values(?,?,?,?,?)",
                (g.e, parent, r["ref"], r["value"], r["day"]),
            )
            g.q("update item set version=version+1 where id=?", (parent,))
            api.log(parent, "Reconciled " + r["ref"])
        i = g.q(
            "insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details,parent) values(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                g.e,
                k,
                r["ref"],
                r["title"],
                r["day"],
                r["due"] or r["day"],
                batch["maker"],
                batch["maker"],
                state,
                r["value"],
                json.dumps(detail),
                parent,
            ),
        ).lastrowid
        if batch["source"]:
            g.q(
                "insert into attachment values(?,?,?,?,?)",
                (g.e, i, 1, batch["name"], batch["source"]),
            )
        api.log(i, "Import approved · " + batch["key"])
    g.q(
        "update intake set status='Approved', reviewer=?, source=null where key=?",
        (g.u, batch["key"]),
    )


def register(api):
    @api.app.route("/imports", methods=["GET", "POST"])
    def centre():
        g.e = request.args.get("e", "Atlas Demo")
        g.scope = [g.e]
        api.require(0)
        api.require(1)
        api.require(1, "create")
        # The mixed legacy batch list can contain filenames from any register.
        for module in range(2,9):api.require(module)
        key = request.args.get("batch", "")
        batch = g.q(
            "select * from intake where entity=? and key=?", (g.e, key)
        ).fetchone()
        action = request.form.get("action")
        if action == "upload":
            f = request.files["source"]
            data = f.read()
            name = Path(f.filename).name
            ext = Path(name).suffix.lower()
            hint = request.form.get("hint", "")
            if hint and hint not in types:
                abort(400)
            if not data or ext not in (
                ".csv",
                ".xlsx",
                ".xls",
                ".pdf",
                ".png",
                ".jpg",
                ".jpeg",
                ".eml",
            ):
                abort(400, "Unsupported file")
            tab = ext in (".csv", ".xlsx", ".xls")
            try:
                rows = []
                for row in (
                    spreadsheet(data, ext, hint)
                    if tab
                    else [document(data, ext, hint, name)]
                ):
                    if len(rows) >= 100:
                        raise ValueError
                    rows.append(prepare(row))
                if not rows:
                    raise ValueError
            except Exception:
                api.app.logger.warning("Import parser rejected a file")
                flash(
                    "Could not read the file. Check headers, file type and limits. No records posted."
                )
                return redirect(api.url_for("centre", e=g.e))
            key = secrets.token_urlsafe(16)
            g.q(
                "insert into intake(key,entity,maker,name,payload,source,status) values(?,?,?,?,?,?,'Draft')",
                (key, g.e, g.u, name, json.dumps(rows), None if tab else data),
            )
            return redirect(api.url_for("centre", e=g.e, batch=key))
        rows = []
        if key:
            if not batch:
                abort(404)
            own = batch["maker"] == g.u
            if not own:
                api.require(1, "approve")
            if not own and batch["status"] == "Draft":
                abort(403)
            rows = json.loads(batch["payload"])
            for row in rows:
                if row.get("kind") in types:api.require(types[row["kind"]])
            if action:
                if batch["status"] == "Approved":
                    abort(409)
                if action == "discard" and own and batch["status"] == "Draft":
                    g.q("delete from intake where key=?", (key,))
                    return redirect(api.url_for("centre", e=g.e))
                if action == "return" and not own and batch["status"] == "Submitted":
                    g.q("update intake set status='Draft' where key=?", (key,))
                    api.log(None, "Returned " + key)
                    return redirect(api.url_for("centre", e=g.e))
                if action in ("save", "submit") and own and batch["status"] == "Draft":
                    for n, r in enumerate(rows):
                        for f in fields:
                            r[f] = request.form[f"{n}-{f}"]
                        for f in ["skip", "verified", "standalone"]:
                            r[f] = f"{n}-{f}" in request.form
                        prepare(r)
                        if not r["skip"] and r["kind"] in types:
                            api.require(types[r["kind"]], "create")
                    bad = validate(rows, api) or all(r["skip"] for r in rows)
                    status = "Submitted" if action == "submit" and not bad else "Draft"
                    g.q(
                        "update intake set payload=?,status=? where key=?",
                        (json.dumps(rows), status, key),
                    )
                    if status == "Submitted":
                        api.log(None, "Submitted " + key)
                    flash(
                        "Resolve flagged rows or exclude them."
                        if bad
                        else (
                            "Submitted for independent approval."
                            if status == "Submitted"
                            else "Review saved."
                        )
                    )
                elif action == "approve" and not own and batch["status"] == "Submitted":
                    if validate(rows, api):
                        abort(409, "Records changed. Return for corrections.")
                    post(batch, rows, api)
                    flash("Approved records posted to their registers.")
                else:
                    abort(403)
                return redirect(api.url_for("centre", e=g.e, batch=key))
            if batch["status"] != "Approved":
                validate(rows, api)
        batches = g.q(
            "select key,name,maker,status,stamp from intake where entity=? and (maker=? or (? and status!='Draft')) order by rowid desc limit 50",
            (g.e, g.u, api.can(1, "approve")),
        )
        return render_template(
            "centre.html",
            batch=batch,
            rows=rows,
            batches=batches,
            types=types,
            fields=fields,
        )
