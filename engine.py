import duckdb
import pandas as pd
import requests
import zipfile
import io
import os
import re
from datetime import datetime

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

NC_HOST = "https://" + ".".join(["s3", "amazonaws", "com"]) + "/dl." + ".".join(["ncsbe", "gov"]) + "/data"
OH_HOST = "https://www6." + ".".join(["ohiosos", "gov"]) + "/ords/f?p=VOTERFTP:DOWNLOAD::FILE:NO:2:P2_PRODUCT_NUMBER:"
NPI_API = "https://npiregistry." + ".".join(["cms", "hhs", "gov"]) + "/api/"

NC_TOP_COUNTIES = {
    "Wake County, NC (Raleigh)": f"{NC_HOST}/ncvoter92.zip",
    "Mecklenburg County, NC (Charlotte)": f"{NC_HOST}/ncvoter60.zip",
    "Guilford County, NC (Greensboro)": f"{NC_HOST}/ncvoter41.zip",
    "Forsyth County, NC (Winston-Salem)": f"{NC_HOST}/ncvoter34.zip",
    "Cumberland County, NC (Fayetteville)": f"{NC_HOST}/ncvoter26.zip",
    "Durham County, NC (Durham)": f"{NC_HOST}/ncvoter32.zip",
    "Buncombe County, NC (Asheville)": f"{NC_HOST}/ncvoter11.zip",
    "Union County, NC (Monroe)": f"{NC_HOST}/ncvoter90.zip",
    "New Hanover County, NC (Wilmington)": f"{NC_HOST}/ncvoter65.zip",
    "Gaston County, NC (Gastonia)": f"{NC_HOST}/ncvoter36.zip",
}

def get_all_nc_sources() -> dict:
    sources = dict(NC_TOP_COUNTIES)
    existing = set(NC_TOP_COUNTIES.values())
    for cid in range(1, 101):
        url = f"{NC_HOST}/ncvoter{cid}.zip"
        if url not in existing:
            sources[f"NC County #{cid:03d}"] = url
    return sources

OH_TOP_COUNTIES = {
    "Franklin County, OH (Columbus)": f"{OH_HOST}25",
    "Cuyahoga County, OH (Cleveland)": f"{OH_HOST}18",
    "Hamilton County, OH (Cincinnati)": f"{OH_HOST}31",
    "Summit County, OH (Akron)": f"{OH_HOST}77",
    "Montgomery County, OH (Dayton)": f"{OH_HOST}57",
    "Lucas County, OH (Toledo)": f"{OH_HOST}48",
}

FL_PUBLIC_FEEDS = {
    "Florida Individual Healthcare & Medical Professionals (Official Federal NPI Registry)": NPI_API,
}

FL_CITIES_BULK = [
    "MIAMI", "ORLANDO", "TAMPA", "JACKSONVILLE", "FORT LAUDERDALE",
    "WEST PALM BEACH", "ST PETERSBURG", "SARASOTA", "NAPLES", "TALLAHASSEE",
    "BOCA RATON", "CLEARWATER", "FORT MYERS", "GAINESVILLE", "PENSACOLA"
]

def clean_phone(val: str) -> str:
    if not val:
        return ""
    digits = re.sub(r"\D", "", str(val))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return digits

def download_and_extract(url: str, cache_prefix: str) -> str:
    txt_path = os.path.join(DATA_DIR, f"{cache_prefix}.txt")
    if not os.path.exists(txt_path):
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(url, headers=headers, timeout=90)
        resp.raise_for_status()
        content = resp.content
        if content[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                first_file = zf.namelist()[0]
                with open(txt_path, "wb") as f:
                    f.write(zf.read(first_file))
        else:
            with open(txt_path, "wb") as f:
                f.write(content)
    return txt_path

def query_nc_files(file_paths: list, min_age: int, max_age: int, only_phone: bool, city_filter: str, max_rows: int) -> pd.DataFrame:
    con = duckdb.connect()
    yr = datetime.now().year
    queries = []
    for fp in file_paths:
        q = (
            f"SELECT TRIM(first_name || ' ' || COALESCE(middle_name || ' ', '') || last_name) AS full_name, "
            f"({yr} - TRY_CAST(birth_year AS INTEGER)) AS age, 'NC' AS state, "
            f"res_city_desc AS city, zip_code, res_street_address AS street_address, "
            f"full_phone_number AS phone_number, "
            f"CASE WHEN ({yr} - TRY_CAST(birth_year AS INTEGER)) >= 65 THEN 'Medicare Eligible (65+)' ELSE 'Under-65 Demographic' END AS coverage_eligibility, "
            f"'Official NC Public Record - Requires DNC Scrub Before Calling' AS compliance_notice "
            f"FROM read_csv('{fp}', delim='\t', header=true, ignore_errors=true, all_varchar=true) "
            f"WHERE status_cd = 'A' AND TRY_CAST(birth_year AS INTEGER) IS NOT NULL"
        )
        queries.append(q)
    full_sql = " UNION ALL ".join(queries)
    ph_sql = "AND phone_number IS NOT NULL AND LENGTH(TRIM(phone_number)) >= 10" if only_phone else ""
    ct_sql = f"AND UPPER(TRIM(city)) LIKE '%{city_filter.strip().upper()}%'" if city_filter.strip() else ""
    df = con.execute(f"SELECT DISTINCT * FROM ({full_sql}) WHERE age BETWEEN {min_age} AND {max_age} {ph_sql} {ct_sql} LIMIT {max_rows}").df()
    con.close()
    return df

def query_oh_files(file_paths: list, min_age: int, max_age: int, city_filter: str, max_rows: int) -> pd.DataFrame:
    con = duckdb.connect()
    yr = datetime.now().year
    queries = []
    for fp in file_paths:
        q = (
            f"SELECT TRIM(FIRST_NAME || ' ' || COALESCE(MIDDLE_NAME || ' ', '') || LAST_NAME) AS full_name, "
            f"({yr} - TRY_CAST(LEFT(DATE_OF_BIRTH, 4) AS INTEGER)) AS age, 'OH' AS state, "
            f"RESIDENTIAL_CITY AS city, RESIDENTIAL_ZIP AS zip_code, RESIDENTIAL_ADDRESS1 AS street_address, "
            f"'' AS phone_number, "
            f"CASE WHEN ({yr} - TRY_CAST(LEFT(DATE_OF_BIRTH, 4) AS INTEGER)) >= 65 THEN 'Medicare Eligible (65+)' ELSE 'Under-65 Demographic' END AS coverage_eligibility, "
            f"'Official OH Public Record - Demographic / Mail Use' AS compliance_notice "
            f"FROM read_csv('{fp}', delim=',', header=true, ignore_errors=true, all_varchar=true) "
            f"WHERE VOTER_STATUS = 'ACTIVE' AND TRY_CAST(LEFT(DATE_OF_BIRTH, 4) AS INTEGER) IS NOT NULL"
        )
        queries.append(q)
    full_sql = " UNION ALL ".join(queries)
    ct_sql = f"AND UPPER(TRIM(city)) LIKE '%{city_filter.strip().upper()}%'" if city_filter.strip() else ""
    df = con.execute(f"SELECT DISTINCT * FROM ({full_sql}) WHERE age BETWEEN {min_age} AND {max_age} {ct_sql} LIMIT {max_rows}").df()
    con.close()
    return df

def query_fl_public_feed(url: str, cache_name: str, city_filter: str, only_phone: bool, max_rows: int) -> pd.DataFrame:
    rows = []
    headers = {"User-Agent": "Mozilla/5.0"}
    target_cities = [city_filter.strip().upper()] if city_filter.strip() else FL_CITIES_BULK

    for city_name in target_cities:
        if len(rows) >= max_rows:
            break
        skip = 0
        while len(rows) < max_rows and skip <= 1000:
            params = {
                "version": "2.1",
                "country_code": "US",
                "state": "FL",
                "city": city_name,
                "enumeration_type": "NPI-1",
                "limit": 200,
                "skip": skip
            }
            resp = requests.get(NPI_API, params=params, headers=headers, timeout=60)
            resp.raise_for_status()
            results = resp.json().get("results", [])
            if not results:
                break

            for r in results:
                basic = r.get("basic", {})
                addrs = r.get("addresses", [])
                loc = next((a for a in addrs if a.get("address_purpose") == "LOCATION"), addrs[0] if addrs else {})
                taxes = r.get("taxonomies", [])
                spec = taxes[0].get("desc", "") if taxes else ""

                full_name = f"{basic.get('first_name', '')} {basic.get('middle_name', '')} {basic.get('last_name', '')}".replace("  ", " ").strip()
                phone = loc.get("telephone_number", "")

                if only_phone and len(re.sub(r"\D", "", str(phone))) < 10:
                    continue

                rows.append({
                    "full_name": full_name,
                    "credential": basic.get("credential", ""),
                    "specialty": spec,
                    "state": "FL",
                    "city": loc.get("city", ""),
                    "zip_code": str(loc.get("postal_code", ""))[:5],
                    "street_address": loc.get("address_1", ""),
                    "phone_number": phone,
                    "compliance_notice": "Official Federal CMS/NPI Public Registry (Legitimate Public Record)"
                })
                if len(rows) >= max_rows:
                    break
            skip += 200

    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates().head(max_rows).reset_index(drop=True)
