"""Append raw BO snapshots. Existing Neon membership is authoritative."""
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import openpyxl
from build_region import detect_region
from data_processor import _norm_name


def clean(value):
    return str(value or "").strip().upper()


def read_bo(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb.worksheets[0].values
        if clean(next(rows, [None])[0]) != "AMPL CAPITAL LIMITED":
            raise ValueError("Expected an AMPL Capital raw BO report")
        title = str(next(rows, [None])[0])
        match = re.search(r"AS ON\s+(\d{1,2}-[A-Za-z]+-\d{4})", title, re.I)
        if not match:
            raise ValueError("Missing BO reporting date")
        date = datetime.strptime(match[1], "%d-%B-%Y").date()
        headers = [clean(c) for c in next(rows, [])]
        if not {"NAME","PAN","SOURCE","DP ID","FOLIO NO","SHARES BALANCE"} <= set(headers):
            raise ValueError("Missing raw BO columns")
        records, declared = [], None
        for n, values in enumerate(rows, 4):
            if not any(v is not None for v in values):
                continue
            row = dict(zip(headers, values))
            name = str(row.get("NAME") or "").strip()
            shares = row.get("SHARES BALANCE")
            if declared is not None or not isinstance(shares, (int, float)) or shares < 0 or int(shares) != shares:
                raise ValueError(f"Invalid BO row or total at row {n}")
            if clean(name) in {"", "TOTAL", "GRAND TOTAL", "TOTAL SHARES"}:
                if row.get("S.NO.") or clean(row.get("PAN")) not in {"","TOTAL","GRAND TOTAL"} or row.get("FOLIO NO"):
                    raise ValueError(f"Missing shareholder name at row {n}")
                declared = shares
                continue
            source = clean(row.get("SOURCE"))
            mode = "Demat" if source in {"CDSL", "NSDL"} else "Physical"
            pan = clean(row.get("PAN"))
            if not re.fullmatch("[A-Z]{5}[0-9]{4}[A-Z]", pan):
                pan = None
            dp, folio = clean(row.get("DP ID")), clean(row.get("FOLIO NO"))
            account = (source, dp, folio) if folio else (source, dp, pan, _norm_name(name))
            address = " ".join(clean(row.get(f"ADD{i}")) for i in range(1,5))
            region = detect_region(address, clean(row.get("PIN CODE")).removesuffix(".0"))
            records.append((account, name, pan, mode, int(shares), region, n))
        if not records or not declared or sum(r[4] for r in records) != declared:
            raise ValueError("BO holdings do not reconcile with the workbook total")
        return date, records, int(declared)
    finally:
        wb.close()


def account_keys(records):
    # Duplicate accounts remain separate, including identical repeated rows.
    seen = defaultdict(int)
    for account, name, pan, mode, shares, region, n in records:
        token = json.dumps([account, pan, seen[account, pan]])
        seen[account, pan] += 1
        yield hashlib.sha256(token.encode()).hexdigest(), name, pan, mode, shares, region, n


def assignments(cur, records):
    cur.execute("select name from private_groups")
    groups = {g for g, in cur.fetchall()}
    cur.execute("""select s.canonical_norm,i.id_value,g.name from private_members m
        join shareholders s on s.id=m.shareholder_id
        left join private_groups g on g.id=m.private_group_id
        left join shareholder_identifiers i on i.shareholder_id=s.id and i.id_type='pan'""")
    by_key, by_pan = {}, defaultdict(set)
    for key, pan, group in cur.fetchall():
        by_key[key] = group
        if pan:
            by_pan[pan].add(group)
    cur.execute("select account_key,canonical_norm from seai_accounts")
    keys = dict(cur.fetchall())
    for account, name, pan, mode, shares, region, n in account_keys(records):
        key = keys.get(account, "SEAI|" + account)
        group = None
        if mode == "Demat":
            if key in by_key:
                group = by_key[key]
            elif pan and by_pan[pan]:
                if len(by_pan[pan]) != 1:
                    raise ValueError(f"Conflicting group assignments for BO row {n}. Review before importing.")
                group = next(iter(by_pan[pan]))
        category = group or ("Public" if mode == "Demat" else "Physical Shareholder")
        yield account, key, name, pan, mode, shares, region, category, group


def seai_compare(cur, previous_id, current_id):
    """Reconcile stored snapshots using stable shareholder IDs and exact share values."""
    from decimal import Decimal
    def read_snapshot(snapshot):
        cur.execute("select reporting_date,total_records,total_shares from benpos_snapshots where id=%s",(snapshot,))
        meta=cur.fetchone()
        if not meta:
            raise ValueError("SEAI Compare: snapshot missing.")
        cur.execute("""select shareholder_id,sum(shares),array_agg(distinct coalesce(private_group,category))
            from shareholder_holdings where snapshot_id=%s group by shareholder_id""",(snapshot,))
        rows={sid:(shares,tuple(sorted(groups))) for sid,shares,groups in cur.fetchall()}
        if len(rows)!=meta[1] or sum((r[0] for r in rows.values()),Decimal(0))!=meta[2]:
            raise ValueError("SEAI Compare: snapshot totals do not reconcile.")
        return meta,rows
    old,a=read_snapshot(previous_id)
    new,b=read_snapshot(current_id)
    if new[0]<=old[0]:
        raise ValueError("SEAI Compare: reporting dates are out of order.")
    common=a.keys() & b.keys()
    added=b.keys()-a.keys()
    exited=a.keys()-b.keys()
    increases=sum((max(b[k][0]-a[k][0],0) for k in common),Decimal(0))
    decreases=sum((max(a[k][0]-b[k][0],0) for k in common),Decimal(0))
    new_shares=sum((b[k][0] for k in added),Decimal(0))
    exited_shares=sum((a[k][0] for k in exited),Decimal(0))
    change=new[2]-old[2]
    if increases-decreases+new_shares-exited_shares!=change:
        raise ValueError("SEAI Compare: share movement does not reconcile.")
    return dict(previous_date=str(old[0]),current_date=str(new[0]),status="PASS",
                matched=len(common),new=len(added),exited=len(exited),
                changed_classifications=sum(a[k][1]!=b[k][1] for k in common),
                net_change=str(change),increases=str(increases),decreases=str(decreases),
                new_shares=str(new_shares),exited_shares=str(exited_shares))


def append_bo(cur, path):
    path = Path(path)
    date, records, total = read_bo(path)
    cur.execute("select pg_advisory_xact_lock(72701024)")
    cur.execute("""select b.reporting_date,f.filename,f.sha256,b.id from benpos_snapshots b
        left join source_files f on f.id=b.source_file_id
        where b.snapshot_kind='register' order by b.reporting_date desc limit 1""")
    previous = cur.fetchone()
    if not previous or date <= previous[0]:
        raise ValueError("Upload a BO dated after the latest register. Saved reports are protected.")
    cur.execute("""create table if not exists seai_accounts(
        account_key text primary key, canonical_norm text unique not null)""")
    cur.execute("select 1 from seai_accounts limit 1")
    if not cur.fetchone():
        # Bind the original row-based identities once using the verified original workbook.
        seed = Path(__file__).resolve().parent.parent / Path(previous[1]).name
        if not seed.is_file() or hashlib.sha256(seed.read_bytes()).hexdigest() != previous[2]:
            raise ValueError("Original BO missing or changed. Cannot safely link existing members.")
        _, old, _ = read_bo(seed)
        cur.execute("select canonical_norm from shareholders")
        known = {k for k, in cur.fetchall()}
        pairs = [(a, _norm_name(name) + "|BO_ROW:" + str(n))
                 for a,name,_,_,_,_,n in account_keys(old)]
        if any(k not in known for _,k in pairs):
            raise ValueError("Original BO identities do not match the saved register")
        cur.executemany("insert into seai_accounts values (%s,%s)", pairs)
    data = list(assignments(cur, records))
    report = dict(pipeline="SEAI Filter", snapshot=date.isoformat(), records=len(data), shares=total,
                  grouped=sum(bool(r[-1]) for r in data), physical=sum(r[4]=="Physical" for r in data))
    report.update(missing_pan=sum(not r[3] for r in data),
                  missing_location=sum(r[6][-1]=="unclassified" for r in data),
                  repeated_accounts=len(records)-len({(r[0],r[2]) for r in records}),
                  assignment_digest=hashlib.sha256(json.dumps([(r[1],r[-1]) for r in data]).encode()).hexdigest())
    cur.execute("""insert into source_files(filename,sha256,reporting_date,file_role,size_bytes)
        values (%s,%s,%s,'raw',%s) returning id""",
        (path.name,hashlib.sha256(path.read_bytes()).hexdigest(),date,path.stat().st_size))
    file_id = cur.fetchone()[0]
    cur.execute("""insert into benpos_snapshots(reporting_date,snapshot_kind,source_file_id,total_records,
        total_shares,validation_status,validation_report) values (%s,'register',%s,%s,%s,'success',%s) returning id""",
        (date,file_id,len(data),total,json.dumps(report)))
    snapshot = cur.fetchone()[0]
    cur.executemany("insert into seai_accounts values (%s,%s) on conflict(account_key) do nothing",
                    [(r[0],r[1]) for r in data])
    cur.executemany("""insert into shareholders(canonical_name,canonical_norm,display_name,status,first_seen_date,last_seen_date)
        values (%s,%s,%s,'current',%s,%s) on conflict(canonical_norm) do update
        set display_name=excluded.display_name,last_seen_date=excluded.last_seen_date,status='current'""",
        [(r[2],r[1],r[2],date,date) for r in data])
    cur.execute("select canonical_norm,id from shareholders where canonical_norm=any(%s)",([r[1] for r in data],))
    ids = dict(cur.fetchall())
    cur.executemany("""insert into shareholder_identifiers(shareholder_id,id_type,id_value,source)
        values (%s,'pan',%s,'SEAI Filter') on conflict do nothing""",
        [(ids[r[1]],r[3]) for r in data if r[3]])
    cur.executemany("""insert into shareholder_holdings(snapshot_id,shareholder_id,shares,ownership_pct,
        category,private_group,holding_mode) values (%s,%s,%s,%s,%s,%s,%s)""",
        [(snapshot,ids[k],v,v*100/total,cat,g,m) for _,k,_,_,m,v,_,cat,g in data])
    cur.executemany("""insert into shareholder_locations(shareholder_id,snapshot_id,country,state,city,level)
        values (%s,%s,%s,%s,%s,%s)""",[(ids[r[1]],snapshot,*r[6]) for r in data])
    cur.executemany("""insert into private_members(shareholder_id,private_group_id)
        values (%s,(select id from private_groups where name=%s)) on conflict(shareholder_id) do nothing""",
        [(ids[k],g) for _,k,_,_,m,v,_,cat,g in data if g])
    cur.execute("""select count(distinct shareholder_id),sum(shares),count(private_group)
        from shareholder_holdings where snapshot_id=%s""",(snapshot,))
    if cur.fetchone() != (len(data),total,report["grouped"]):
        raise ValueError("Saved BO reconciliation failed")
    report["compare"]=seai_compare(cur,previous[3],snapshot)
    cur.execute("update benpos_snapshots set validation_report=%s where id=%s",(json.dumps(report),snapshot))
    return report
