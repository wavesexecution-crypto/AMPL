from datetime import date, timedelta
from calendar import monthrange
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import PurePosixPath
import io, json, time
from flask import g, request, abort, send_file

titles = [
    "Overview",
    "P&L, Cash Flow & MIS",
    "Task bar",
    "Payable Invoice Tracker",
    "Revenue Invoice Tracker",
    "Files and Folders",
    "Regulator Email Tracker",
    "GST and TDS Filing Tracker",
    "Audit Query Master · Quarter on Quarter",
    "Activity",
]
extra = {
    1: ["Account"],
    2: ["Repeat", "Reminder days"],
    3: ["Email", "Dispute", "Invoice lines"],
    4: ["Email", "Dispute", "Invoice lines"],
    5: ["Retain until"],
    6: ["Closure evidence", "Sender", "Reply date", "Reply reference", "Acknowledgement"],
    7: ["Filing reference", "Filed date", "Acknowledgement", "Amendment reference"],
    8: ["Finding", "Response", "Resolution"],
}
options = {
    "Repeat": ["Once", "Weekly", "Monthly", "Quarterly"],
    "Dispute": ["None", "Open", "Resolved"],
    "Category": ["Income", "Expense", "Cash in", "Cash out"],
}


def setup(db):
    db.execute(
        "create table if not exists credit(entity text,id integer,ref text,value integer,day text,primary key(entity,ref),foreign key(entity,id) references item(entity,id))"
    )
    db.execute(
        "create table if not exists audit_close(entity text,period text,payload text,author text,stamp text default current_timestamp,primary key(entity,period))"
    )


def shift(d, n):
    year, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return d.replace(year=year, month=m + 1, day=min(d.day, monthrange(year, m + 1)[1]))


def details(k, info):
    f = request.form
    for name in extra[k]:
        val = f.get(name, "").strip()
        if name in options and val and val not in options[name]:
            abort(400)
        if name in ["Reply date", "Filed date", "Retain until"] and val:
            date.fromisoformat(val)
        if name == "Reminder days" and val and not 0 <= int(val) <= 365:
            abort(400)
        if (
            name in ("Email", "Sender")
            and val
            and ("@" not in val or any(c in val for c in "?&#\r\n"))
        ):
            abort(400)
        if name in f:
            info[name] = val
    if k == 5:
        path = PurePosixPath(info.get("Folder", "").strip("/"))
        if ".." in path.parts:
            abort(400)
        info["Folder"] = str(path) if path.parts else "General"
    if k == 6 and request.files.get("message"):
        msg = BytesParser(policy=policy.default).parsebytes(
            request.files["message"].read()
        )
        body = msg.get_body(preferencelist=("plain",))
        info.update(
            Sender=parseaddr(str(msg.get("From", "")))[1],
            Subject=str(msg.get("Subject", "")),
            MessageID=str(msg.get("Message-ID", "")),
            Message=body.get_content()[:12000] if body else "No plain text body",
        )
    return info


def generate(i, log, unlocked):
    r = dict(g.q("select * from item where id=?", (i,)).fetchone())
    repeat = json.loads(r["details"]).get("Repeat")
    if repeat not in ("Weekly", "Monthly", "Quarterly"):
        return
    count = int(request.form.get("occurrences") or 1)
    if not 1 <= count <= 52:
        abort(400)
    for n in range(1, count):
        d = date.fromisoformat(r["day"])
        dt = (
            d + timedelta(days=7 * n)
            if repeat == "Weekly"
            else shift(d, n * (3 if repeat == "Quarterly" else 1))
        )
        due = dt + (date.fromisoformat(r["due"]) - d)
        unlocked(str(dt))
        child = g.q(
            """insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details,parent)
  values(?,2,?,?,?,?,?,?,'Open',0,?,?)""",
            (
                g.e,
                r["ref"] + "-" + str(n + 1),
                r["title"],
                str(dt),
                str(due),
                r["owner"],
                g.u,
                r["details"],
                i,
            ),
        ).lastrowid
        log(child, "Scheduled")


def quarters(fy):
    for n in range(4):
        start = shift(date(fy, 4, 1), 3 * n)
        yield str(start), str(shift(start, 3) - timedelta(days=1)), f"{fy} Q{n+1}"


def audit(end):
    result = {}
    for r in g.q("select * from item where entity=? and kind=8 and day<=?", (g.e, end)):
        result[str(r["id"])] = [r["ref"], r["title"], r["owner"], r["state"], r["due"]]
    return result


def snapshot(require, log):
    require(8, "approve")
    end = date.fromisoformat(request.form["end"])
    if end >= date.today() or end.month % 3 or (end + timedelta(days=1)).day != 1:
        abort(400)
    g.q(
        "insert into audit_close(entity,period,payload,author) values(?,?,?,?)",
        (g.e, str(end), json.dumps(audit(str(end))), g.u),
    )
    log(None, "Captured audit register for " + str(end))


def edit(k, r, a, require, unlocked, cents, log):
    f = request.form
    i = r["id"]
    info = json.loads(r["details"])
    if a == "Credit note":
        if k not in (3, 4) or r["state"] != "Approved":
            abort(409)
        require(k, "approve")
        amount = cents(f["credit"])
        dt = date.fromisoformat(f["creditday"]).isoformat()
        unlocked(dt)
        if (
            not 0 < amount <= r["amount"] - r["paid"]
            or dt < r["day"]
            or not f["creditref"].strip()
        ):
            abort(400)
        g.q(
            "insert into credit values(?,?,?,?,?)",
            (g.e, i, f["creditref"].strip(), amount, dt),
        )
        a += f" {f['creditref']} INR {f['credit']}"
    else:
        if r["state"] in ("Published", "Archived", "Closed", "Completed"):
            abort(409)
        due = date.fromisoformat(f["revised"]).isoformat()
        if due < r["day"]:
            abort(400)
        if k == 5:
            info["Folder"] = f["Folder"]
            if (
                info.get("Retain until")
                and f.get("Retain until", "") < info["Retain until"]
            ):
                abort(409)
        if (
            k == 7
            and r["state"] == "Filed"
            and not f.get("Amendment reference", "").strip()
        ):
            abort(400, "Enter amendment reference")
        details(k, info)
        a += " · due " + r["due"] + " → " + due
        g.q("update item set details=?,due=? where id=?", (json.dumps(info), due, i))
    g.q("update item set version=version+1 where id=?", (i,))
    log(i, a)


def download(data, name):
    return send_file(io.BytesIO(data), as_attachment=True, download_name=name)


def calendar_file(rows):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AMPL//Accounts//EN"]
    for r in rows:
        if not r["open"]:
            continue
        title = (
            r["title"]
            .replace("\\", "\\\\")
            .replace("\n", " ")
            .replace("\r", " ")
            .replace(",", "\\,")
            .replace(";", "\\;")[:50]
        )
        days = int(r["info"].get("Reminder days") or 3)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:accounts-{r['id']}@ampl.local",
                "DTSTAMP:"
                + time.strftime(
                    "%Y%m%dT%H%M%SZ", time.gmtime()
                ),
                "DTSTART:" + r["due"].replace("-", "") + "T090000",
                "SUMMARY:" + title,
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"TRIGGER:-P{days}D",
                "DESCRIPTION:" + title,
                "END:VALARM",
                "END:VEVENT",
            ]
        )
    return download(
        ("\r\n".join(lines + ["END:VCALENDAR", ""])).encode(), "deadlines.ics"
    )


def report(k, rows, lo, hi, fy, require):
    from collections import defaultdict

    data = {}
    if k == 1:
        months = {}
        d = date.fromisoformat(lo).replace(day=1)
        if date.fromisoformat(hi).year - d.year > 20:
            abort(400)
        while str(d) <= hi:
            months[str(d)[:7]] = [0] * 4
            d = shift(d, 1)
        accounts = defaultdict(int)
        cats = options["Category"]
        for r in rows:
            cat = r["info"].get("Category")
            if r["state"] == "Published" and cat in cats:
                months[r["day"][:7]][cats.index(cat)] += r["amount"]
                accounts[cat, r["info"].get("Account") or r["title"]] += r["amount"]
        matrix = [
            [
                "Month",
                *cats,
                "Net result",
                "Net cash",
                "Change in result",
                "Change in cash",
            ]
        ]
        last = None
        for m, (inc, exp, cin, out) in months.items():
            net, cash = inc - exp, cin - out
            matrix.append(
                [
                    m,
                    inc,
                    exp,
                    cin,
                    out,
                    net,
                    cash,
                    net - last[0] if last else None,
                    cash - last[1] if last else None,
                ]
            )
            last = net, cash
        data.update(matrix=matrix, accounts=sorted(accounts.items()))
        if request.args.get("mis"):
            require(1, "export")
            from openpyxl import Workbook

            book = Workbook()
            book.active.title = "MIS"
            for line in matrix:
                book.active.append([v / 100 if isinstance(v, int) else v for v in line])
            for name, groups in [
                ("Profit and loss", cats[:2]),
                ("Cash flow", cats[2:]),
            ]:
                sheet = book.create_sheet(name)
                sheet.append(["Category", "Account", "INR"])
                for (cat, key), v in sorted(accounts.items()):
                    if cat in groups:
                        sheet.append([cat, key, v / 100])
                        sheet.cell(sheet.max_row, 2).data_type = "s"
                sheet.append(
                    [
                        "Net",
                        None,
                        sum(
                            v * (1 if c == groups[0] else -1)
                            for (c, _), v in accounts.items()
                            if c in groups
                        )
                        / 100,
                    ]
                )
            buf = io.BytesIO()
            book.save(buf)
            return download(buf.getvalue(), "MIS.xlsx")
    if k in (3, 4):
        buckets = dict.fromkeys(["Current", "1–30", "31–60", "61–90", "91+"], 0)
        for r in rows:
            r["credits"] = list(
                g.q(
                    "select * from credit where entity=? and id=? and day<=?",
                    (g.e, r["id"], hi),
                )
            )
            if r["state"] == "Approved":
                age = (date.fromisoformat(hi) - date.fromisoformat(r["due"])).days
                buckets[list(buckets)[sum(age > n for n in (0, 30, 60, 90))]] += (
                    r["amount"] - r["paid"]
                )
        data["age"] = buckets
    if k == 5:
        paths = defaultdict(int)
        for r in rows:
            parts = r["info"].get("Folder", "General").split("/")
            for n in range(1, len(parts) + 1):
                paths["/".join(parts[:n])] += 1
        data["folders"] = sorted(paths.items())
    if k == 8:
        history = {
            r["period"]: r
            for r in g.q("select * from audit_close where entity=?", (g.e,))
        }
        grid = {}
        cols = []
        for start, end, label in quarters(fy):
            snap = history.get(end)
            cols.append((label, end, snap))
            items = json.loads(snap["payload"]) if snap else audit(end)
            for key, (ref, title, owner, state, due) in items.items():
                cells = grid.setdefault((ref, title), ["—"] * 4)
                idx = len(cols) - 1
                cells[idx] = (
                    state
                    if snap or start <= str(date.today()) <= end
                    else "Pending close" if end < str(date.today()) else "—"
                )
                if (
                    not snap
                    and start <= str(date.today()) <= end
                    and state != "Closed"
                    and g.q("select day from item where id=?", (key,)).fetchone()[0]
                    < start
                ):
                    cells[idx] = "Carried · " + state
        data.update(grid=grid, cols=cols)
    if k in (2, 3, 4, 6, 7, 8):
        if request.args.get("calendar"):
            require(k, "export")
            return calendar_file(rows)
        data["agenda"] = [r for r in rows if r["open"]]
        data["alerts"] = [
            r
            for r in data["agenda"]
            if date.fromisoformat(r["due"])
            <= date.today() + timedelta(days=int(r["info"].get("Reminder days") or 3))
        ]
    return data


samples = {
    "REG-101": (
        "Reporting desk",
        "Quarterly return clarification",
        "Please explain the variance in the quarterly return and attach the supporting schedule.",
        3,
    ),
    "REG-102": (
        "Compliance desk",
        "Updated signatory list",
        "Please confirm the authorised signatories and provide the effective date of any changes.",
        7,
    ),
    "REG-103": (
        "Review desk",
        "Reconciliation evidence",
        "Please share the reconciliation statement for the previous month.",
        10,
    ),
}


def inbox():
    tracked = {
        r["ref"]: r
        for r in g.q(
            "select ref,id,state,day from item where entity=? and kind=6", (g.e,)
        )
    }
    return [(ref, *entry, tracked.get(ref)) for ref, entry in samples.items()]


def track(require, unlocked, log):
    require(6, "create")
    ref = request.form["sample"]
    if ref not in samples:
        abort(400)
    sender, title, message, days = samples[ref]
    d = date.today()
    unlocked(str(d))
    info = {
        "Sender": ref.lower() + "@regulator.example",
        "Regulator": sender,
        "Message": message,
        "Priority": "High" if days < 5 else "Normal",
    }
    i = g.q(
        """insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details)
 values(?,6,?,?,?,?,?,?,'Received',0,?)""",
        (
            g.e,
            ref,
            title,
            str(d),
            str(d + timedelta(days=days)),
            g.u,
            g.u,
            json.dumps(info),
        ),
    ).lastrowid
    log(i, "Tracked demo email")
    return i


def reply(r, log):
    body = request.form["body"].strip()
    if not body or len(body) > 4000 or r["state"] == "Closed":
        abort(400)
    info = json.loads(r["details"])
    ref = f"SIM-{r['id']}-{r['version']}"
    info.update(
        {
            "Reply date": str(date.today()),
            "Reply reference": ref,
            "Latest simulated reply": body,
        }
    )
    g.q(
        "update item set details=?,version=version+1,state=case when state='Received' then 'Preparing' else state end where id=?",
        (json.dumps(info), r["id"]),
    )
    log(r["id"], "Simulated reply " + ref + " · " + body)
