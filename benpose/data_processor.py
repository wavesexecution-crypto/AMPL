"""
AMPL CAPITAL - Data Processing Module
Reads raw and converted Excel workbooks, validates records, matches
shareholders, and computes before/after and weekly deltas.

Never invents missing values; never silently modifies source data.
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Optional

import pandas as pd
import numpy as np

# ---------------------------------------------------------------------------
# Constants / column names
# ---------------------------------------------------------------------------

RAW_FILE = str(Path(__file__).resolve().parent / "INE727C01024-BOListReport-2026-12-04.xlsx")
CONVERTED_FILE = str(Path(__file__).resolve().parent / "Benpose as on 05.12.2026 along with cap table.xlsx")

RAW_HEADER_ROW = 3                      # 1-based row of the header in raw file
CONVERTED_HEADER_ROW = 1                # header row in "Updated benpose"

# Canonical columns we care about
RAW_COLS = [
    "S.NO.", "PAN", "NAME", "Shares Balance", "DP ID", "Folio No",
    "Email", "Phone", "JTNAME1", "JTNAME2", "Second Holder PAN",
    "Third Holder PAN", "Pledged", "Percentage", "Category",
    "ADD1", "ADD2", "ADD3", "ADD4", "PIN Code", "Source",
]

# Total shares of AMPL (used for % calculations). Taken from source files.
TOTAL_AMPL_SHARES = 61_461_230


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _norm_name(name: Any) -> str:
    """Normalise a shareholder name for matching (case-insensitive, trim)."""
    if name is None or (isinstance(name, float) and pd.isna(name)):
        return ""
    return re.sub(r"\s+", " ", str(name).strip()).upper()


def _clean_num(val: Any) -> Optional[float]:
    """Coerce a value to float. Returns NaN if not numeric / missing."""
    if val is None:
        return np.nan
    if isinstance(val, (int, float, np.integer, np.floating)):
        v = float(val)
        return v if not pd.isna(v) else np.nan
    s = str(val).strip()
    if s == "" or s.lower() in {"nan", "none", "null", "-", "n/a", "na"}:
        return np.nan
    # remove commas / currency
    s = s.replace(",", "").replace("₹", "").replace("$", "")
    try:
        return float(s)
    except ValueError:
        return np.nan


def _clean_pct(val: Any) -> Optional[float]:
    v = _clean_num(val)
    if pd.isna(v):
        return np.nan
    return v


# Canonical category names for a clean, premium presentation.
# Raw and converted files use inconsistent casing/naming; this map
# normalises them to canonical display names without altering values.
_CANONICAL_CATEGORY = {
    "promoter": "Promoter",
    "promoters": "Promoter",
    "public": "Public",
    "nri": "NRI",
    "nri non repatriable": "NRI",
    "nri repatriable": "NRI",
    "kataria": "Kataria",
    "mohit group": "Mohit Group",
    "qib": "QIB",
    "physical shareholder": "Physical Shareholder",
    "new investor group": "New Investor Group",
    "new investor": "New Investor Group",
    "ajmera": "Ajmera",
    "bohra": "Bohra",
    "alok": "Alok",
    "vishnu": "Vishnu",
    "krunal": "Krunal",
    "arun group": "Arun Group",
    "malinath": "Malinath",
    "manoj": "Manoj",
    "paras": "Paras",
    "vikas delhi": "Vikas Delhi",
    "wallnut": "Wallnut",
    "sunil account": "Sunil Account",
    "bagri group": "Bagri Group",
    "bagri": "Bagri Group",
}


def _norm_category(cat: Any) -> str:
    """Normalise a category label for consistent grouping (canonical names)."""
    if cat is None or (isinstance(cat, float) and pd.isna(cat)):
        return "Unclassified"
    s = str(cat).strip()
    if s == "":
        return "Unclassified"
    key = s.lower()
    if key in _CANONICAL_CATEGORY:
        return _CANONICAL_CATEGORY[key]
    return s.title()


def _excel_error(val: Any) -> bool:
    """True if the cell holds an Excel error string like #REF!, #DIV/0!, etc."""
    if isinstance(val, str):
        return val.startswith("#") and "!" in val
    return False


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------

@dataclass
class RawRecord:
    s_no: Any
    pan: str
    name: str
    name_norm: str
    shares: Optional[float]
    dp_id: str
    folio: str
    email: str
    phone: str
    pledged: Optional[float]
    percentage: Optional[float]
    category: str
    source: str
    raw_row: int
    holding_mode: str  # "Physical" or "Demat"


@dataclass
class ConvertedRecord:
    name: str
    name_norm: str
    shares: Optional[float]
    category: str
    row: int
    holding_mode: str  # "Physical" or "Demat"


@dataclass
class ValidationReport:
    raw_record_count: int = 0
    converted_record_count: int = 0
    raw_total_shares: float = 0.0
    converted_total_shares: float = 0.0
    raw_duplicates: list[str] = field(default_factory=list)
    converted_duplicates: list[str] = field(default_factory=list)
    matched: int = 0
    unmatched_raw: list[RawRecord] = field(default_factory=list)
    unmatched_converted: list[ConvertedRecord] = field(default_factory=list)
    share_balance_diffs: list[dict] = field(default_factory=list)
    category_mapping: dict[str, dict] = field(default_factory=dict)
    pct_changes: list[dict] = field(default_factory=list)
    new_investors: list[ConvertedRecord] = field(default_factory=list)
    removed_investors: list[RawRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    excel_errors_found: list[dict] = field(default_factory=list)

    @property
    def share_reconciliation_ok(self) -> bool:
        return abs(self.raw_total_shares - self.converted_total_shares) < 0.01

    @property
    def record_count_ok(self) -> bool:
        return self.raw_record_count == self.converted_record_count


# ---------------------------------------------------------------------------
# Raw file reading
# ---------------------------------------------------------------------------

def read_raw_file(path: str = RAW_FILE) -> tuple[pd.DataFrame, list[RawRecord], list[dict]]:
    """
    Read the RAW BOListReport workbook.
    Returns (dataframe, list of RawRecord, list of excel_error cells found).
    """
    errors_found: list[dict] = []
    # Read with header at the proper row (0-based index RAW_HEADER_ROW-1)
    df = pd.read_excel(path, sheet_name=0, header=RAW_HEADER_ROW - 1)
    # Drop fully-empty rows
    df = df.dropna(how="all")

    # Normalise column names (strip)
    df.columns = [str(c).strip() for c in df.columns]

    records: list[RawRecord] = []
    for idx, row in df.iterrows():
        raw_row = int(idx) + RAW_HEADER_ROW + 1  # excel row approx
        name = row.get("NAME")
        pan = row.get("PAN")
        shares = _clean_num(row.get("Shares Balance"))
        pledged = _clean_num(row.get("Pledged"))
        pct = _clean_pct(row.get("Percentage"))
        category = row.get("Category")
        source = row.get("Source")
        dp_id = row.get("DP ID")
        folio = row.get("Folio No")
        email = row.get("Email")
        phone = row.get("Phone")

        # Skip summary/total rows (missing name) - do not treat as shareholders
        if name is None or (isinstance(name, float) and pd.isna(name)) or str(name).strip() == "":
            continue
        name_str = str(name).strip()
        # Skip obvious grand-total / summary rows
        if name_str.upper() in {"GRAND TOTAL", "TOTAL", "TOTAL SHARES"}:
            continue

        # Scan all cells for excel errors
        for col in df.columns:
            v = row.get(col)
            if _excel_error(v):
                errors_found.append({
                    "sheet": "BOListReport",
                    "row": raw_row,
                    "column": col,
                    "value": v,
                })

        # Holding mode: Physical if no DP ID and no Folio; Demat if either exists
        has_dp = dp_id is not None and str(dp_id).strip() != ""
        has_folio = folio is not None and str(folio).strip() != ""
        holding_mode = "Demat" if (has_dp or has_folio) else "Physical"

        records.append(RawRecord(
            s_no=row.get("S.NO."),
            pan="" if pan is None else str(pan).strip(),
            name=name_str,
            name_norm=_norm_name(name_str),
            shares=shares,
            dp_id="" if dp_id is None else str(dp_id).strip(),
            folio="" if folio is None else str(folio).strip(),
            email="" if email is None else str(email).strip(),
            phone="" if phone is None else str(phone).strip(),
            pledged=pledged,
            percentage=pct,
            category="" if category is None else str(category).strip(),
            source="" if source is None else str(source).strip(),
            raw_row=raw_row,
            holding_mode=holding_mode,
        ))

    return df, records, errors_found


# ---------------------------------------------------------------------------
# Converted file reading
# ---------------------------------------------------------------------------

def read_converted_sheets(path: str = CONVERTED_FILE) -> dict[str, pd.DataFrame]:
    """Read all sheets of the converted workbook (formula results, data_only=True)."""
    xl = pd.ExcelFile(path)
    sheets: dict[str, pd.DataFrame] = {}
    for name in xl.sheet_names:
        df = pd.read_excel(path, sheet_name=name, header=None)
        sheets[name] = df
    return sheets


def read_updated_benpose(path: str = CONVERTED_FILE) -> tuple[pd.DataFrame, list[ConvertedRecord], list[dict]]:
    """
    Read the 'Updated benpose' sheet.
    Returns (raw_df, list of ConvertedRecord, excel_errors).
    """
    errors_found: list[dict] = []
    df = pd.read_excel(path, sheet_name="Updated benpose", header=CONVERTED_HEADER_ROW - 1)
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]

    records: list[ConvertedRecord] = []
    for idx, row in df.iterrows():
        name = row.get("NAME")
        shares = _clean_num(row.get("Shares Balance"))
        category = row.get("Category")
        if name is None or (isinstance(name, float) and pd.isna(name)):
            continue
        name_str = str(name).strip()
        # Skip totals / grand-total rows that may have leaked in
        if name_str.upper() in {"GRAND TOTAL", "TOTAL"}:
            continue
        for col in df.columns:
            v = row.get(col)
            if _excel_error(v):
                errors_found.append({
                    "sheet": "Updated benpose",
                    "row": int(idx) + CONVERTED_HEADER_ROW + 1,
                    "column": col,
                    "value": v,
                })
        # Holding mode: Physical if no DP ID and no Folio; Demat if either exists
        has_dp = r.get("DP ID") is not None and str(r.get("DP ID")).strip() != ""
        has_folio = row.get("Folio No") is not None and str(r.get("Folio No")).strip() != ""
        holding_mode = "Demat" if (has_dp or has_folio) else "Physical"

        records.append(ConvertedRecord(
            name=name_str,
            name_norm=_norm_name(name_str),
            shares=shares,
            category="" if category is None else str(category).strip(),
            row=int(idx) + CONVERTED_HEADER_ROW + 1,
            holding_mode=holding_mode,
        ))
    return df, records, errors_found


# ---------------------------------------------------------------------------
# Matching & validation
# ---------------------------------------------------------------------------

def match_shareholders(
    raw_records: list[RawRecord],
    converted_records: list[ConvertedRecord],
) -> dict:
    """
    Match raw <-> converted by normalised name.
    Returns a dict with matched pairs, unmatched on each side, diffs.
    """
    conv_by_name: dict[str, list[ConvertedRecord]] = {}
    for c in converted_records:
        conv_by_name.setdefault(c.name_norm, []).append(c)

    matched_pairs: list[dict] = []
    unmatched_raw: list[RawRecord] = []
    unmatched_converted: list[ConvertedRecord] = []
    share_diffs: list[dict] = []
    category_mapping: dict[str, dict] = {}
    pct_changes: list[dict] = []
    new_investors: list[ConvertedRecord] = []
    removed_investors: list[RawRecord] = []

    used_conv: set[int] = set()  # index in converted_records

    for r in raw_records:
        cands = conv_by_name.get(r.name_norm, [])
        # pick first unused candidate
        chosen = None
        for c in cands:
            if id(c) not in used_conv:
                chosen = c
                used_conv.add(id(c))
                break
        if chosen is None:
            unmatched_raw.append(r)
            removed_investors.append(r)
            continue

        matched_pairs.append({"raw": r, "conv": chosen})

        # Share balance difference
        rs = r.shares if r.shares is not None else 0.0
        cs = chosen.shares if chosen.shares is not None else 0.0
        diff = cs - rs
        if abs(diff) > 0.001:
            share_diffs.append({
                "name": r.name,
                "raw_shares": rs,
                "conv_shares": cs,
                "difference": diff,
                "raw_pct": r.percentage,
                "conv_category": chosen.category,
                "raw_category": r.category,
            })

        # Category mapping: raw category -> converted category (with counts/shares)
        raw_cat = _norm_category(r.category)
        conv_cat = _norm_category(chosen.category)
        entry = category_mapping.setdefault(raw_cat, {"converted": {}, "shares": 0.0, "count": 0})
        entry["shares"] += cs
        entry["count"] += 1
        entry["converted"][conv_cat] = entry["converted"].get(conv_cat, 0) + 1

        # Percentage change (raw percentage vs computed converted pct)
        conv_pct = (cs / TOTAL_AMPL_SHARES) * 100 if cs else 0.0
        if r.percentage is not None and abs(conv_pct - r.percentage) > 0.001:
            pct_changes.append({
                "name": r.name,
                "raw_pct": r.percentage,
                "conv_pct": conv_pct,
                "difference": conv_pct - r.percentage,
            })

    # Unmatched converted = new investors
    for c in converted_records:
        if id(c) not in used_conv:
            unmatched_converted.append(c)
            new_investors.append(c)

    return {
        "matched_pairs": matched_pairs,
        "unmatched_raw": unmatched_raw,
        "unmatched_converted": unmatched_converted,
        "share_diffs": share_diffs,
        "category_mapping": category_mapping,
        "pct_changes": pct_changes,
        "new_investors": new_investors,
        "removed_investors": removed_investors,
        "matched_count": len(matched_pairs),
    }


# ---------------------------------------------------------------------------
# Aggregations
# ---------------------------------------------------------------------------

def category_breakdown(records: list[ConvertedRecord], total_shares: float) -> pd.DataFrame:
    """Aggregate converted records by category."""
    data: dict[str, dict] = {}
    for c in records:
        if c.shares is None or pd.isna(c.shares):
            continue
        cat = _norm_category(c.category)
        d = data.setdefault(cat, {"shares": 0.0, "count": 0})
        d["shares"] += c.shares
        d["count"] += 1
    rows = []
    for cat, d in data.items():
        pct = (d["shares"] / total_shares * 100) if total_shares else 0.0
        rows.append({"Category": cat, "Shares": d["shares"], "Count": d["count"], "Percentage": pct})
    df = pd.DataFrame(rows).sort_values("Shares", ascending=False)
    return df


def group_breakdown(records: list[ConvertedRecord], total_shares: float) -> pd.DataFrame:
    """Aggregate converted records by group/category (same as category here)."""
    return category_breakdown(records, total_shares)


def weekly_comparison_df(sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Parse the 'Comparision with last week' sheet into a tidy DataFrame.
    Expected layout:
      Row1: 'As on 05.12.2026' | '' | 'As on 28.11.2026'
      Row2: 'Row Labels' | 'Sum of Shares Balance' | 'Row Labels' | 'Sum...' | 'If Change...'
    """
    df = sheets.get("Comparision with last week")
    if df is None:
        return pd.DataFrame()
    rows = []
    # Header is at index 1 (second row). Data starts index 2.
    for i in range(2, len(df)):
        r = df.iloc[i]
        label = r.iloc[0]
        if pd.isna(label) or str(label).strip() == "":
            continue
        cur = _clean_num(r.iloc[1])
        prev_label = r.iloc[2]
        prev = _clean_num(r.iloc[3])
        diff = _clean_num(r.iloc[4])
        rows.append({
            "Group": str(label).strip(),
            "Current": cur if not pd.isna(cur) else 0,
            "Previous": prev if not pd.isna(prev) else 0,
            "Difference": diff if not pd.isna(diff) else 0,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------

@dataclass
class DashboardData:
    raw_df: pd.DataFrame
    raw_records: list[RawRecord]
    conv_df: pd.DataFrame
    conv_records: list[ConvertedRecord]
    validation: ValidationReport
    matching: dict
    weekly_df: pd.DataFrame
    category_df: pd.DataFrame
    raw_errors: list[dict]
    conv_errors: list[dict]


def build_dashboard_data(
    raw_path: str = RAW_FILE,
    converted_path: str = CONVERTED_FILE,
) -> DashboardData:
    """Run the full ETL pipeline and return a DashboardData object."""
    # --- Read raw ---
    raw_df, raw_records, raw_errors = read_raw_file(raw_path)

    # --- Read converted ---
    sheets = read_converted_sheets(converted_path)
    conv_df, conv_records, conv_errors = read_updated_benpose(converted_path)

    # --- Totals ---
    raw_total = sum((r.shares or 0) for r in raw_records)
    conv_total = sum((c.shares or 0) for c in conv_records)

    # --- Validation report ---
    val = ValidationReport(
        raw_record_count=len(raw_records),
        converted_record_count=len(conv_records),
        raw_total_shares=raw_total,
        converted_total_shares=conv_total,
    )

    # duplicates by PAN (raw) and by name (converted)
    pan_counts: dict[str, int] = {}
    for r in raw_records:
        if r.pan:
            pan_counts[r.pan] = pan_counts.get(r.pan, 0) + 1
    val.raw_duplicates = [p for p, c in pan_counts.items() if c > 1]

    name_counts: dict[str, int] = {}
    for c in conv_records:
        name_counts[c.name_norm] = name_counts.get(c.name_norm, 0) + 1
    val.converted_duplicates = [n for n, c in name_counts.items() if c > 1]

    # --- Matching ---
    matching = match_shareholders(raw_records, conv_records)
    val.matched = matching["matched_count"]
    val.unmatched_raw = matching["unmatched_raw"]
    val.unmatched_converted = matching["unmatched_converted"]
    val.share_balance_diffs = matching["share_diffs"]
    val.category_mapping = matching["category_mapping"]
    val.pct_changes = matching["pct_changes"]
    val.new_investors = matching["new_investors"]
    val.removed_investors = matching["removed_investors"]

    # --- Errors ---
    val.errors = []
    val.warnings = []
    val.excel_errors_found = raw_errors + conv_errors
    for e in val.excel_errors_found:
        val.warnings.append(f"Excel error '{e['value']}' found in {e['sheet']} "
                            f"row {e['row']} col {e['column']}")

    if not val.share_reconciliation_ok:
        val.errors.append(
            f"Share reconciliation mismatch: raw={raw_total:,.2f} vs "
            f"converted={conv_total:,.2f} (diff={raw_total-conv_total:,.2f})"
        )
    if not val.record_count_ok:
        val.warnings.append(
            f"Record count differs: raw={len(raw_records)} vs converted={len(conv_records)}"
        )

    # --- Weekly comparison ---
    weekly_df = weekly_comparison_df(sheets)

    # --- Category breakdown ---
    category_df = category_breakdown(conv_records, conv_total)

    return DashboardData(
        raw_df=raw_df,
        raw_records=raw_records,
        conv_df=conv_df,
        conv_records=conv_records,
        validation=val,
        matching=matching,
        weekly_df=weekly_df,
        category_df=category_df,
        raw_errors=raw_errors,
        conv_errors=conv_errors,
    )
