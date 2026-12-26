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
DATAGOV_API = "https://catalog." + ".".join(["data", "gov"]) + "/api/3/action/package_search/"
ARCHIVE_API = "https://" + ".".join(["archive", "org"]) + "/advancedsearch.php"

def search_datagov_florida(query: str, rows: int = 15) -> list:
    """Searches official Data.gov public API for downloadable Florida CSV datasets."""
    headers = {"User-Agent": "Mozilla/5.0"}
    params = {
        "q": f"Florida {query}".strip(),
        "rows": rows
    }
    resp = requests.get(DATAGOV_API, params=params, headers=headers, timeout=30)
    resp.raise_for_status()
    results = resp.json().get("result", {}).get("results", [])
    datasets = []
    for pkg in results:
        title = pkg.get("title", "Untitled Dataset")
        org = pkg.get("organization", {}).get("title", "Public Agency")
        for res in pkg.get("resources", []):
            fmt = str(res.get("format", "")).upper()
            url = res.get("url", "")
            if ("CSV" in fmt or url.lower().endswith(".csv")) and url.startswith("http"):
                datasets.append({
                    "title": title,
                    "organization": org,
                    "csv_url": url
                })
                break
    return datasets

def search_archive_florida(query: str, rows: int = 20) -> list:
    """Searches Internet Archive for public-domain CSV datasets (including 2000-2020 archives)."""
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
                "details_url": f"https://archive.org{ident}"
            })
    return items

def fetch_archive_csv_files(identifier: str) -> list:
    """Finds direct CSV download links inside an Internet Archive item."""
    meta_url = f"https://archive.org{identifier}"
    resp = requests.get(meta_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    files = resp.json().get("files", [])
    csv_urls = []
    for f in files:
        fname = f.get("name", "")
        if fname.lower().endswith(".csv"):
            csv_urls.append(f"https://archive.org{identifier}/{fname}")
    return csv_urls

    return df
