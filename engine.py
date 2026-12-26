import os
import re
import io
import zipfile
import requests
import duckdb
import pandas as pd
from urllib.parse import urljoin, quote

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

FL_DOR_PORTAL_URL = "https://" + ".".join(["floridarevenue", "com"]) + "/property/Pages/DataPortal.aspx"
FL_DOR_DIR_BASE = "https://" + ".".join(["floridarevenue", "com"]) + "/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/"

# All 67 Official Florida Counties with FDOR County Codes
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

def fetch_fl_county_nal_from_dor(county_name: str, roll_year: str = "2025") -> str:
    """Attempts direct zero-login download of a county's NAL tax roll ZIP from Florida DOR."""
    code = FL_67_COUNTIES.get(county_name, "")
    cache_csv = os.path.join(DATA_DIR, f"fl_nal_{county_name.lower().replace(' ', '_')}_{roll_year}.csv")
    if os.path.exists(cache_csv):
        return cache_csv

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "*/*"
    }

    # Try standard FDOR NAL naming patterns across Final and Preliminary folders
    clean_cname = county_name.replace("Miami-Dade", "Dade")
    candidate_urls = [
        f"{FL_DOR_DIR_BASE}{roll_year}%20Final/{quote(f'{clean_cname} {code} Final NAL {roll_year}.zip')}",
        f"{FL_DOR_DIR_BASE}{roll_year}%20Preliminary/{quote(f'{clean_cname} {code} Preliminary NAL {roll_year}.zip')}",
        f"{FL_DOR_DIR_BASE}{roll_year}%20Final/{quote(f'{county_name} {code} Final NAL {roll_year}.zip')}",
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
        f"FDOR direct link for {county_name} ({roll_year}) was not matched automatically ({last_err or 'HTTP 403/404'}). "
        f"Download the county ZIP directly from {FL_DOR_PORTAL_URL} and drop it in the uploader below."
    )

def process_fl_property_roll(file_path: str, city_filter: str, only_senior_65: bool, max_rows: int) -> pd.DataFrame:
    """Queries Florida DOR NAL property tax CSV in DuckDB with Age 65+ Senior Exemption filtering."""
    con = duckdb.connect()
    sample = con.execute(f"SELECT * FROM read_csv_auto('{file_path}', ignore_errors=true, all_varchar=true) LIMIT 1").df()
    cols_upper = {c.upper(): c for c in sample.columns}

    name_col = cols_upper.get("OWN_NAME", sample.columns[0])
    addr_col = cols_upper.get("OWN_ADDR1", "''")
    city_col = cols_upper.get("OWN_CITY", "''")
    state_col = cols_upper.get("OWN_STATE", "'FL'")
    zip_col = cols_upper.get("OWN_ZIPCD", "''")

    # Florida Senior Citizen Homestead Exemption (Age 65+) is recorded in EXMPT_02 / EXMPT_03
    senior_cols = [cols_upper[c] for c in ["EXMPT_02", "EXMPT_03", "SENIOR_EXMPT"] if c in cols_upper]
    if senior_cols:
        conds = " OR ".join([f"TRY_CAST({c} AS DOUBLE) > 0" for c in senior_cols])
        senior_expr = f"CASE WHEN ({conds}) THEN 'Verified Senior Homestead (Age 65+)' ELSE 'General FL Homeowner' END"
        senior_where = f"AND ({conds})" if only_senior_65 else ""
    else:
        senior_expr = "'FL Property Owner (Check Exemption Code)'"
        senior_where = ""

    ct_where = f"AND UPPER(TRIM(city)) LIKE '%{city_filter.strip().upper()}%'" if (city_filter.strip() and city_col != "''") else ""

    sql = (
        f"SELECT DISTINCT * FROM ("
        f"SELECT TRIM({name_col}) AS homeowner_name, 'FL' AS state, TRIM({city_col}) AS city, "
        f"TRIM({zip_col}) AS zip_code, TRIM({addr_col}) AS mailing_address, "
        f"{senior_expr} AS age_demographic, "
        f"'Florida Dept. of Revenue Public Property Roll (100% Free Public Domain)' AS source_notice "
        f"FROM read_csv_auto('{file_path}', ignore_errors=true, all_varchar=true) "
        f"WHERE UPPER(TRIM({state_col})) = 'FL' {senior_where}"
        f") WHERE homeowner_name IS NOT NULL AND homeowner_name <> '' {ct_where} LIMIT {max_rows}"
    )
    df = con.execute(sql).df()
    con.close()
    return df
