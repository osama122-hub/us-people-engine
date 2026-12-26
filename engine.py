import os
import re
import io
import zipfile
import requests
import duckdb
import pandas as pd

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

FL_DOR_PORTAL_URL = "https://" + ".".join(["floridarevenue", "com"]) + "/property/Pages/DataPortal.aspx"
DATAGOV_API = "https://hub." + ".".join(["arcgis", "com"]) + "/api/search/v1/collections/all/items"

def search_datagov_florida(query: str, rows: int = 20) -> list:
    headers = {"User-Agent": "Mozilla/5.0"}
    params = {
        "q": f"Florida {query}".strip(),
        "filter": "type:Feature Service OR type:CSV",
        "limit": rows
    }
    resp = requests.get(DATAGOV_API, params=params, headers=headers, timeout=30)
    resp.raise_for_status()
    features = resp.json().get("features", [])
    datasets = []
    for feat in features:
        props = feat.get("properties", {})
        item_id = feat.get("id", "")
        title = props.get("title", "Florida Open Dataset")
        org = props.get("source", "Florida Public Agency")
        links = feat.get("links", [])
        direct_csv = next((l.get("href") for l in links if "csv" in str(l.get("type", "")).lower() or str(l.get("href", "")).endswith(".csv")), "")
        if not direct_csv and item_id and "Feature Service" in str(props.get("type", "")):
            direct_csv = "https://hub." + ".".join(["arcgis", "com"]) + f"/api/download/v1/items/{item_id}/csv?layers=0"
        if direct_csv:
            datasets.append({
                "title": title,
                "organization": org,
                "csv_url": direct_csv
            })
    return datasets

def search_archive_florida(query: str, rows: int = 20) -> list:
    headers = {"User-Agent": "Mozilla/5.0"}
    params = {
        "q": f"Florida AND ({query}) AND format:(Comma Separated Values)",
        "fl[]": ["identifier", "title", "creator", "date"],
        "rows": rows,
        "output": "json"
    }
    resp = requests.get(ARCHIVE_API, params=params, headers=headers, timeout=30)
    resp.raise_for_status()
    docs = resp.json().get("response", {}).get("docs", [])
    items = []
    for d in docs:
        ident = d.get("identifier", "")
        if ident:
            items.append({
                "identifier": ident,
                "title": d.get("title", ident),
                "creator": d.get("creator", "Public Archive"),
                "date": str(d.get("date", ""))[:10],
                "details_url": "https://" + ".".join(["archive", "org"]) + f"/details/{ident}"
            })
    return items

def fetch_archive_csv_files(identifier: str) -> list:
    meta_url = "https://" + ".".join(["archive", "org"]) + f"/metadata/{identifier}"
    resp = requests.get(meta_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    files = resp.json().get("files", [])
    csv_urls = []
    for f in files:
        fname = f.get("name", "")
        if fname.lower().endswith(".csv"):
            csv_urls.append("https://" + ".".join(["archive", "org"]) + f"/download/{identifier}/{fname}")
    return csv_urls

def download_public_csv(url: str, cache_name: str) -> str:
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", cache_name) + ".csv"
    out_path = os.path.join(DATA_DIR, safe_name)
    if not os.path.exists(out_path):
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(url, headers=headers, timeout=90)
        resp.raise_for_status()
        content = resp.content
        if content[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                csv_members = [m for m in zf.namelist() if m.lower().endswith((".csv", ".txt"))]
                target = csv_members[0] if csv_members else zf.namelist()[0]
                with open(out_path, "wb") as f:
                    f.write(zf.read(target))
        else:
            with open(out_path, "wb") as f:
                f.write(content)
    return out_path

def process_fl_property_roll(file_path: str, city_filter: str, only_senior_65: bool, max_rows: int) -> pd.DataFrame:
    con = duckdb.connect()
    sample = con.execute(f"SELECT * FROM read_csv_auto('{file_path}', ignore_errors=true, all_varchar=true) LIMIT 1").df()
    cols_upper = {c.upper(): c for c in sample.columns}

    name_col = cols_upper.get("OWN_NAME", sample.columns[0])
    addr_col = cols_upper.get("OWN_ADDR1", "''")
    city_col = cols_upper.get("OWN_CITY", "''")
    state_col = cols_upper.get("OWN_STATE", "'FL'")
    zip_col = cols_upper.get("OWN_ZIPCD", "''")

    senior_cols = [cols_upper[c] for c in ["EXMPT_02", "EXMPT_03", "SENIOR_EXMPT"] if c in cols_upper]
    if senior_cols:
        conds = " OR ".join([f"TRY_CAST({c} AS DOUBLE) > 0" for c in senior_cols])
        senior_expr = f"CASE WHEN ({conds}) THEN 'Verified Senior Homestead (65+)' ELSE 'General FL Property Owner' END"
        senior_where = f"AND ({conds})" if only_senior_65 else ""
    else:
        senior_expr = "'FL Property Owner (Check Exemption Code)'"
        senior_where = ""

    ct_where = f"AND UPPER(TRIM(city)) LIKE '%{city_filter.strip().upper()}%'" if (city_filter.strip() and city_col != "''") else ""

    sql = (
        f"SELECT DISTINCT * FROM ("
        f"SELECT TRIM({name_col}) AS owner_name, 'FL' AS state, TRIM({city_col}) AS city, "
        f"TRIM({zip_col}) AS zip_code, TRIM({addr_col}) AS mailing_address, "
        f"{senior_expr} AS senior_status, "
        f"'Florida Dept. of Revenue Public Property Roll (100% Public Domain)' AS source_notice "
        f"FROM read_csv_auto('{file_path}', ignore_errors=true, all_varchar=true) "
        f"WHERE UPPER(TRIM({state_col})) = 'FL' {senior_where}"
        f") WHERE owner_name IS NOT NULL AND owner_name <> '' {ct_where} LIMIT {max_rows}"
    )
    df = con.execute(sql).df()
    con.close()
    return df
