"""Build regional shareholder dataset (region.json) from actual Benpos addresses.

Sources: 04-Dec-2026 raw BO list (ADD1-4 + PIN) is the only register carrying
addresses; Dec-05/Dec-12 converted registers supply per-snapshot holdings.
Region is attributed per identity (normalised name) from the raw record and
applied to snapshots where that identity is present. Missing/unusable address
data stays unclassified - never invented. Cities are matched by keyword scan
of the address text; Indian states come from the PIN prefix mapping.
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ""))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shareholding-app"))



BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "data", "region.json")

PIN_STATE = {
    "11": "Delhi", "12": "Haryana", "13": "Haryana", "14": "Punjab", "15": "Punjab",
    "16": "Chandigarh", "17": "Himachal Pradesh", "18": "Jammu & Kashmir", "19": "Jammu & Kashmir",
    "20": "Uttar Pradesh", "21": "Uttar Pradesh", "22": "Uttar Pradesh", "23": "Uttar Pradesh",
    "24": "Uttar Pradesh", "25": "Uttar Pradesh", "26": "Uttar Pradesh", "27": "Uttar Pradesh",
    "28": "Uttar Pradesh", "30": "Rajasthan", "31": "Rajasthan", "32": "Rajasthan", "33": "Rajasthan",
    "34": "Rajasthan", "35": "Sikkim", "36": "Gujarat", "37": "Gujarat", "38": "Gujarat", "39": "Gujarat",
    "40": "Maharashtra", "41": "Maharashtra", "42": "Maharashtra", "43": "Maharashtra", "44": "Maharashtra",
    "45": "Madhya Pradesh", "46": "Madhya Pradesh", "47": "Madhya Pradesh",
    "48": "Chhattisgarh", "49": "Chhattisgarh",
    "50": "Telangana", "51": "Andhra Pradesh", "52": "Andhra Pradesh", "53": "Andhra Pradesh",
    "54": "Andhra Pradesh", "55": "Andhra Pradesh",
    "56": "Karnataka", "57": "Karnataka", "58": "Karnataka", "59": "Karnataka",
    "60": "Tamil Nadu", "61": "Tamil Nadu", "62": "Tamil Nadu", "63": "Tamil Nadu",
    "64": "Tamil Nadu", "65": "Tamil Nadu",
    "67": "Kerala", "68": "Kerala", "69": "Kerala",
    "70": "West Bengal", "71": "West Bengal", "72": "West Bengal", "73": "West Bengal",
    "74": "West Bengal", "75": "West Bengal", "76": "West Bengal",
    "77": "Odisha", "78": "Odisha", "79": "Odisha",
    "80": "Bihar", "81": "Bihar", "82": "Bihar", "84": "Bihar", "85": "Bihar", "86": "Bihar",
    "83": "Jharkhand", "87": "Jharkhand", "88": "Jharkhand",
    "89": "Uttarakhand", "90": "Assam", "91": "Assam", "92": "Assam", "93": "Assam",
    "94": "Assam", "95": "Arunachal Pradesh", "96": "Assam", "97": "Assam", "98": "Assam",
    "99": "Assam",
}

# canonical city -> (aliases, lat, lon)
CITIES = {
    "Mumbai": (["MUMBAI"], 19.076, 72.877), "Delhi": (["NEW DELHI", "DELHI"], 28.704, 77.102),
    "Thane": (["THANE"], 19.218, 72.978), "Bengaluru": (["BENGALURU", "BANGALORE"], 12.971, 77.594),
    "Pune": (["PUNE"], 18.520, 73.856), "Ahmedabad": (["AHMEDABAD"], 23.022, 72.571),
    "Hyderabad": (["HYDERABAD"], 17.385, 78.486), "Surat": (["SURAT"], 21.170, 72.831),
    "Agra": (["AGRA"], 27.176, 78.008), "Kolkata": (["KOLKATA", "CALCUTTA"], 22.572, 88.363),
    "Jaipur": (["JAIPUR"], 26.912, 75.787), "Chennai": (["CHENNAI", "MADRAS"], 13.082, 80.270),
    "Nagpur": (["NAGPUR"], 21.145, 79.088), "Lucknow": (["LUCKNOW"], 26.846, 80.946),
    "Indore": (["INDORE"], 22.719, 75.857), "Vadodara": (["VADODARA", "BARODA"], 22.307, 73.181),
    "Ghaziabad": (["GHAZIABAD"], 28.669, 77.453), "Rajkot": (["RAJKOT"], 22.303, 70.802),
    "Gurugram": (["GURUGRAM", "GURGAON"], 28.459, 77.026), "Faridabad": (["FARIDABAD"], 28.408, 77.317),
    "Noida": (["NOIDA"], 28.570, 77.326), "Nashik": (["NASHIK"], 19.997, 73.789),
    "Patna": (["PATNA"], 25.594, 85.137), "Coimbatore": (["COIMBATORE"], 11.016, 76.955),
    "Kanpur": (["KANPUR"], 26.449, 80.331), "Bhopal": (["BHOPAL"], 23.259, 77.412),
    "Kochi": (["KOCHI", "COCHIN", "KOCCHI"], 9.931, 76.267), "Madurai": (["MADURAI"], 9.925, 78.119),
    "Vijayawada": (["VIJAYAWADA"], 16.506, 80.648), "Visakhapatnam": (["VISAKHAPATNAM"], 17.686, 83.218),
    "Bhubaneswar": (["BHUBANESWAR"], 20.296, 85.824), "Guwahati": (["GUWAHATI"], 26.144, 91.736),
    "Ranchi": (["RANCHI"], 23.344, 85.309), "Jamshedpur": (["JAMSHEDPUR"], 22.804, 86.202),
    "Ludhiana": (["LUDHIANA"], 30.900, 75.857), "Amritsar": (["AMRITSAR"], 31.634, 74.872),
    "Dehradun": (["DEHRADUN"], 30.316, 78.032), "Shimla": (["SHIMLA"], 31.104, 77.173),
    "Chandigarh": (["CHANDIGARH"], 30.733, 76.779), "Panaji": (["PANAJI", "PONDA", "MARGAO"], 15.490, 73.827),
    "Mangaluru": (["MANGALORE", "MANGALURU"], 12.914, 74.856), "Mysuru": (["MYSORE", "MYSURU"], 12.295, 76.639),
    "Warangal": (["WARANGAL"], 17.968, 79.594), "Moradabad": (["MORADABAD"], 28.984, 78.776),
    "Bareilly": (["BAREILLY"], 28.364, 79.413), "Aligarh": (["ALIGARH"], 27.880, 78.080),
    "Meerut": (["MEERUT"], 28.984, 77.706), "Varanasi": (["VARANASI", "BANARAS"], 25.317, 82.973),
    "Prayagraj": (["PRAYAGRAJ", "ALLAHABAD"], 25.436, 81.846), "Gorakhpur": (["GORAKHPUR"], 26.760, 83.373),
    "Raipur": (["RAIPUR"], 21.251, 81.829), "Bilaspur": (["BILASPUR"], 22.079, 82.750),
    "Jabalpur": (["JABALPUR"], 23.163, 79.933), "Gwalior": (["GWALIOR"], 26.228, 78.177),
    "Ujjain": (["UJJAIN"], 23.176, 75.788), "Kota": (["KOTA"], 25.213, 75.864),
    "Ajmer": (["AJMER"], 26.449, 74.639), "Jodhpur": (["JODHPUR"], 26.238, 73.024),
    "Udaipur": (["UDAIPUR"], 24.585, 73.712), "Bikaner": (["BIKANER"], 28.022, 73.311),
    "Amravati": (["AMRAVATI"], 20.937, 77.779), "Aurangabad": (["AURANGABAD"], 19.876, 75.343),
    "Kolhapur": (["KOLHAPUR"], 16.705, 74.243), "Solapur": (["SOLAPUR"], 17.659, 75.906),
    "Sangli": (["SANGLI"], 16.852, 74.581), "Satara": (["SATARA"], 17.680, 73.997),
    "Jalgaon": (["JALGAON"], 21.007, 75.562), "Akola": (["AKOLA"], 20.700, 77.008),
    "Nanded": (["NANDED"], 19.138, 77.321), "Thiruvananthapuram": (["THIRUVANANTHAPURAM", "TRIVANDRUM"], 8.524, 76.936),
    "Dubai": (["DUBAI"], 25.204, 55.270),
}
COUNTRY_COORDS = {
    "United Kingdom": (54.0, -2.5), "United States": (39.8, -98.6), "Switzerland": (46.8, 8.2),
    "Thailand": (13.4, 101.0), "United Arab Emirates": (24.2, 54.3), "Australia": (-25.3, 133.8),
    "Canada": (56.1, -106.3), "Singapore": (1.352, 103.8),
}
FOREIGN = [
    ("United Kingdom", r"UNITED KINGDOM|\bUK\b|LONDON|SLOUGH|FELTHAM|HOUNSLOW|TW\s?\d|SL\d|UB\d|HA\d|E\d{1,2}\s|N\d{1,2}\s|W\d|SE\d|SW\d"),
    ("Switzerland", r"SWITZERLAND|GENEVA"),
    ("Thailand", r"THAILAND|BANGKOK"),
    ("United Arab Emirates", r"UNITED ARAB EMIRATES|\bUAE\b|DUBAI"),
    ("United States", r"UNITED STATES|AMERICA|\bUSA\b"),
    ("Australia", r"AUSTRALIA"),
    ("Canada", r"CANADA"),
    ("Singapore", r"SINGAPORE"),
]
REGULATORY = {"Promoter", "Public", "QIB", "NRI", "Physical Shareholder"}

# Canonical city -> state mapping for when PIN-based lookup fails but city is found
CITY_STATE = {
    "Mumbai": "Maharashtra",
    "Delhi": "Delhi",
    "New Delhi": "Delhi",
    "Thane": "Maharashtra",
    "Bengaluru": "Karnataka",
    "Bangalore": "Karnataka",
    "Pune": "Maharashtra",
    "Ahmedabad": "Gujarat",
    "Hyderabad": "Telangana",
    "Surat": "Gujarat",
    "Agra": "Uttar Pradesh",
    "Kolkata": "West Bengal",
    "Jaipur": "Rajasthan",
    "Chennai": "Tamil Nadu",
    "Nagpur": "Maharashtra",
    "Lucknow": "Uttar Pradesh",
    "Indore": "Madhya Pradesh",
    "Vadodara": "Gujarat",
    "Ghaziabad": "Uttar Pradesh",
    "Rajkot": "Gujarat",
    "Gurugram": "Haryana",
    "Gurgaon": "Haryana",
    "Faridabad": "Haryana",
    "Noida": "Uttar Pradesh",
    "Nashik": "Maharashtra",
    "Patna": "Bihar",
    "Coimbatore": "Tamil Nadu",
    "Kanpur": "Uttar Pradesh",
    "Bhopal": "Madhya Pradesh",
    "Kochi": "Kerala",
    "Madurai": "Tamil Nadu",
    "Vijayawada": "Andhra Pradesh",
    "Visakhapatnam": "Andhra Pradesh",
    "Bhubaneswar": "Odisha",
    "Guwahati": "Assam",
    "Ranchi": "Jharkhand",
    "Jamshedpur": "Jharkhand",
    "Ludhiana": "Punjab",
    "Amritsar": "Punjab",
    "Dehradun": "Uttarakhand",
    "Shimla": "Himachal Pradesh",
    "Chandigarh": "Chandigarh",
    "Panaji": "Goa",
    "Mangaluru": "Karnataka",
    "Mysuru": "Karnataka",
    "Warangal": "Telangana",
    "Moradabad": "Uttar Pradesh",
    "Bareilly": "Uttar Pradesh",
    "Aligarh": "Uttar Pradesh",
    "Meerut": "Uttar Pradesh",
    "Varanasi": "Uttar Pradesh",
    "Prayagraj": "Uttar Pradesh",
    "Gorakhpur": "Uttar Pradesh",
    "Raipur": "Chhattisgarh",
    "Bilaspur": "Chhattisgarh",
    "Jabalpur": "Madhya Pradesh",
    "Gwalior": "Madhya Pradesh",
    "Ujjain": "Madhya Pradesh",
    "Kota": "Rajasthan",
    "Ajmer": "Rajasthan",
    "Udaipur": "Rajasthan",
    "Bikaner": "Rajasthan",
    "Amravati": "Maharashtra",
    "Aurangabad": "Maharashtra",
    "Kolhapur": "Maharashtra",
    "Solapur": "Maharashtra",
    "Sangli": "Maharashtra",
    "Satara": "Maharashtra",
    "Jalgaon": "Maharashtra",
    "Akola": "Maharashtra",
    "Nanded": "Maharashtra",
    "Thiruvananthapuram": "Kerala",
}


def detect_region(text, pin):
    """Returns (country, state, city, level) level in city|state|country|unclassified.

    Indian cities are checked FIRST because the overwhelming majority of
    addresses are Indian. Foreign patterns are only consulted when no
    Indian city or PIN-based state can be identified, preventing false
    positives where Indian address text happens to match foreign patterns
    (e.g. UK postcode patterns matching Indian address text).
    """
    # 1. Check Indian cities first
    city = None
    for canon, (aliases, _, _) in sorted(CITIES.items(), key=lambda kv: -max(len(a) for a in kv[1][0])):
        if any(re.search(r"\b" + re.escape(a) + r"\b", text) for a in aliases):
            city = canon
            break

    # 2. Check PIN-based state mapping for Indian addresses
    pin_state = PIN_STATE.get(pin[:2]) if re.fullmatch(r"\d{6}", pin or "") else None

    if city or pin_state:
        # Use PIN-based state if available, otherwise fall back to city's state
        state = pin_state if pin_state else CITY_STATE.get(city)
        return "India", state or "India (state unclassified)", city, ("city" if city else "state")

    # 3. Only then check foreign patterns
    for country, pat in FOREIGN:
        if re.search(pat, text):
            city = None
            for canon, (aliases, _, _) in CITIES.items():
                if any(re.search(r"\b" + re.escape(a) + r"\b", text) for a in aliases):
                    city = canon
                    break
            return country, country, city, ("city" if city else "country")

    return "Unclassified", None, None, "unclassified"


def main():
    import pandas as pd

    from data_processor import RAW_FILE, _norm_category, _norm_name, read_raw_file  # noqa: E402
    from gen_data import read_register  # noqa: E402
    ap = argparse.ArgumentParser()
    ap.add_argument("--previous", required=True)
    ap.add_argument("--current", required=True)
    args = ap.parse_args()

    df = pd.read_excel(RAW_FILE, sheet_name=0, header=2)
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]

    region_by_key = {}
    coverage = {"with_pin6": 0, "city_matched": 0, "state_only": 0, "country_only": 0, "unclassified": 0}
    for _, r in df.iterrows():
        name = r.get("NAME")
        if name is None or (isinstance(name, float) and pd.isna(name)):
            continue
        nm = str(name).strip()
        if nm.upper() in {"GRAND TOTAL", "TOTAL"}:
            continue
        k = _norm_name(nm)
        parts = [str(r.get(c)) for c in ["ADD1", "ADD2", "ADD3", "ADD4"] if pd.notna(r.get(c))]
        text = " ".join(parts).upper()
        pin = str(r.get("PIN Code") or "").strip()
        if re.fullmatch(r"\d{6}", pin):
            coverage["with_pin6"] += 1
        country, state, city, level = detect_region(text, pin)
        if level == "city":
            coverage["city_matched"] += 1
        elif level == "state":
            coverage["state_only"] += 1
        elif level == "country":
            coverage["country_only"] += 1
        else:
            coverage["unclassified"] += 1
        # largest-shares row wins attribution for duplicate names
        shares = r.get("Shares Balance") or 0
        if k not in region_by_key or shares > region_by_key[k]["_shares"]:
            region_by_key[k] = {"country": country, "state": state, "city": city,
                                "level": level, "_shares": float(shares)}
    for v in region_by_key.values():
        v.pop("_shares", None)

    _, raw_recs, _ = read_raw_file(RAW_FILE)
    prev_recs = read_register(args.previous)
    cur_recs = read_register(args.current)

    def agg_shares(recs, key="shares"):
        a = defaultdict(float); cats = {}
        for r in recs:
            nm, sh = (r["name_norm"], r["shares"]) if isinstance(r, dict) else (r.name_norm, r.shares or 0)
            a[nm] += sh
            cats[nm] = _norm_category(r["category"]) if isinstance(r, dict) else _norm_category(r.category)
        return a, cats

    raw_sh, raw_cat = agg_shares(raw_recs)
    prev_sh, prev_cat = agg_shares(prev_recs)
    cur_sh, cur_cat = agg_shares(cur_recs)
    totals = {"2026-12-04": sum(raw_sh.values()), "2026-12-05": sum(prev_sh.values()),
              "2026-12-12": sum(cur_sh.values())}

    identities = []
    display_names = {}
    for r in raw_recs:
        display_names.setdefault(r.name_norm, r.name)
    for r in prev_recs:
        display_names[r["name_norm"]] = r["name"]
    for r in cur_recs:
        display_names[r["name_norm"]] = r["name"]
    for k in sorted(set(raw_sh) | set(prev_sh) | set(cur_sh)):
        reg = region_by_key.get(k, {"country": "Unclassified", "state": None, "city": None, "level": "unclassified"})
        cat = cur_cat.get(k) or prev_cat.get(k) or raw_cat.get(k) or "Public"
        identities.append({
            "key": k, "name": display_names.get(k, k), "country": reg["country"], "state": reg["state"], "city": reg["city"],
            "level": reg["level"],
            "classification": cat,
            "privateGroup": cat if cat not in REGULATORY else None,
            "shares": {"2026-12-04": raw_sh.get(k), "2026-12-05": prev_sh.get(k), "2026-12-12": cur_sh.get(k)},
        })

    payload = {
        "meta": {"snapshots": [{"id": "2026-12-04", "label": "04-Dec-2026", "totalShares": totals["2026-12-04"]},
                               {"id": "2026-12-05", "label": "05-Dec-2026", "totalShares": totals["2026-12-05"]},
                               {"id": "2026-12-12", "label": "12-Dec-2026", "totalShares": totals["2026-12-12"]}],
                 "coverage": coverage, "identityCount": len(identities),
                 "attribution": "Region from 04-Dec-2026 raw Benpos address, applied by identity across snapshots; new identities without raw records are Unclassified"},
        "cityCoords": {c: [v[1], v[2]] for c, v in CITIES.items()},
        "countryCoords": COUNTRY_COORDS,
        "identities": identities,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    print("identities:", len(identities), "| coverage:", coverage)
    by_country = defaultdict(int)
    for i in identities:
        by_country[i["country"]] += 1
    print("by country:", dict(sorted(by_country.items(), key=lambda x: -x[1])[:8]))
    uncl = sum(1 for i in identities if i["country"] == "Unclassified")
    print("unclassified identities:", uncl)


if __name__ == "__main__":
    main()
