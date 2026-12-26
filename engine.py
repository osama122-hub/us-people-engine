import os
import io
import zipfile
import requests
import duckdb
import pandas as pd
from urllib.parse import quote

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

FL_DOR_PORTAL_URL = "https://" + ".".join(["floridarevenue", "com"]) + "/property/Pages/DataPortal.aspx"
FL_DOR_DIR_BASE = "https://" + ".".join(["floridarevenue", "com"]) + "/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/"

FL_67_COUNTIES = {
    "Alachua": "11", "Baker": "12", "Bay": "13", "Bradford": "14", "Brevard": "15",
    "Broward": "16", "Calhoun": "17", "Charlotte": "18", "Citrus": "19", "Clay": "20",
    "Collier": "21", "Columbia": "22", "Miami-Dade": "23", "DeSoto": "24", "Dixie": "25",
    "Duval": "26", "Escambia": "27", "Flagler": "28", "Franklin": "29", "Gadsden": "30",
    "Gilchrist": "31", "Glades": "32", "Gulf": "33", "Hamilton": "34", "Hardee": "35",
    "Hendry": "36", "Hernando": "37", "Highlands": "38", "Hillsborough": "39", "Holmes": "40",
    "Indian River": "41", "Jackson": "42", "Jefferson": "43", "Lafayette": "44", "Lake": "45",
    "Lee": "46", "Leon": "47", "Levy": "48", "Liberty": "49", "Madison": "50",
    "Manatee": "51", "Marion": "52", "Martin": "53", "Monroe": "54", "Nassau": "55",
    "Okaloosa": "56", "Okeechobee": "57", "Orange": "58", "Osceola": "59", "Palm Beach": "60",
    "Pasco": "61", "Pinellas": "62", "Polk": "63", "Putnam": "64", "St. Johns": "65",
    "St. Lucie": "66", "Santa Rosa": "67", "Sarasota": "68", "Seminole": "69", "Sumter": "70",
    "Suwannee": "71", "Taylor": "72", "Union": "73", "Volusia": "74", "Wakulla": "75",
    "Walton": "76", "Washington": "77"
}

def fetch_fl_county_nal_from_dor(county_name: str, roll_year: str = "2026") -> str:
    code = FL_67_COUNTIES.get(county_name, "")
    cache_csv = os.path.join(DATA_DIR, f"fl_nal_{county_name.lower().replace(' ', '_')}_{roll_year}.csv")
    if os.path.exists(cache_csv):
        return cache_csv

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "*/*"
    }

    clean_cname = county_name.replace("Miami-Dade", "Dade")
    candidate_urls = [
        f"{FL_DOR_DIR_BASE}{roll_year}F/{quote(f'{clean_cname} {code} Final NAL {roll_year}.zip')}",
        f"{FL_DOR_DIR_BASE}{roll_year}P/{quote(f'{clean_cname} {code} Preliminary NAL {roll_year}.zip')}",
        f"{FL_DOR_DIR_BASE}{roll_year}F/{quote(f'{county_name} {code} Final NAL {roll_year}.zip')}",
        f"{FL_DOR_DIR_BASE}{roll_year}P/{quote(f'{county_name} {code} Preliminary NAL {roll_year}.zip')}",
    ]

    last_err = None
    for url in candidate_urls:
        try:
            resp = requests.get(url, headers=headers, timeout=120)
            if resp.status_code == 200 and resp.content[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                    csv_files = [m for m in zf.namelist() if m.lower().endswith((".csv", ".txt"))]
                    target = csv_files[0] if csv_files else zf.namelist()[0]
                    with open(cache_csv, "wb") as out_f:
                        out_f.write(zf.read(target))
                return cache_csv
        except Exception as e:
            last_err = e

    raise RuntimeError(
        f"FDOR direct link for {county_name} ({roll_year}) was blocked or unavailable ({last_err or 'HTTP 403/404'}). "
        f"Download the county ZIP directly from {FL_DOR_PORTAL_URL} and drop it in Option 2 below."
    )
