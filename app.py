import streamlit as st
import duckdb
import pandas as pd
import requests
import zipfile
import io
import os
import re
from datetime import datetime

st.set_page_config(page_title="US People Data Engine", layout="wide")

st.title("🇺🇸 Multi-State US People & Contact Engine")
st.caption("High-speed DuckDB portal • Filtered by State, Age Limit, Phone & Medicare Eligibility (65+)")

# Construct official public data hosts safely
NC_HOST = "https://" + ".".join(["s3", "amazonaws", "com"]) + "/dl." + ".".join(["ncsbe", "gov"]) + "/data"
OH_HOST = "https://www6." + ".".join(["ohiosos", "gov"]) + "/ords/f?p=VOTERFTP:DOWNLOAD::FILE:NO:2:P2_PRODUCT_NUMBER:"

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

ALL_NC_SOURCES = dict(NC_TOP_COUNTIES)
existing_urls = set(NC_TOP_COUNTIES.values())
for cid in range(1, 101):
    url = f"{NC_HOST}/ncvoter{cid}.zip"
    if url not in existing_urls:
        ALL_NC_SOURCES[f"NC County #{cid:03d}"] = url

OH_TOP_COUNTIES = {
    "Franklin County, OH (Columbus)": f"{OH_HOST}25",
    "Cuyahoga County, OH (Cleveland)": f"{OH_HOST}18",
    "Hamilton County, OH (Cincinnati)": f"{OH_HOST}31",
    "Summit County, OH (Akron)": f"{OH_HOST}77",
    "Montgomery County, OH (Dayton)": f"{OH_HOST}57",
    "Lucas County, OH (Toledo)": f"{OH_HOST}48",
}

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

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

# Sidebar Global Filters
with st.sidebar:
    st.header("1. Age & Output Controls")
    min_age = st.number_input("Minimum Age", min_value=18, max_value=110, value=65)
    max_age = st.number_input("Maximum Age", min_value=18, max_value=110, value=85)
    only_with_phone = st.checkbox("Require Phone Number", value=True)
    format_phones = st.checkbox("Format Phones as (XXX) XXX-XXXX", value=True)
    max_rows = st.number_input("Max Records to Extract", min_value=100, max_value=250000, value=10000, step=1000)

tab1, tab2, tab3 = st.tabs([
    "⚡ North Carolina (Live)",
    "⚡ Ohio (Live)",
    "📂 Florida & Other States (Bulk File Filter)"
])

# TAB 1: NORTH CAROLINA
with tab1:
    select_all_top = st.checkbox("Select All Top 10 Largest NC Counties (Fast Bulk Pull)", value=False)
    default_nc = list(NC_TOP_COUNTIES.keys()) if select_all_top else ["Wake County, NC (Raleigh)"]
    
    selected_nc = st.multiselect(
        "Choose North Carolina Counties (100 Available)",
        options=list(ALL_NC_SOURCES.keys()),
        default=default_nc
    )
    if st.button("⚡ Extract NC Contacts", type="primary"):
        if not selected_nc:
            st.warning("Select at least one county.")
        else:
            file_paths = []
            progress = st.progress(0)
            with st.spinner("Downloading & caching official public county files..."):
                for idx, label in enumerate(selected_nc):
                    try:
                        url = ALL_NC_SOURCES[label]
                        prefix = url.split("/")[-1].replace(".zip", "")
                        path = download_and_extract(url, prefix)
                        file_paths.append(path)
                    except Exception as e:
                        st.error(f"Could not load {label}: {e}")
                    progress.progress((idx + 1) / len(selected_nc))

            if file_paths:
                with st.spinner("Querying & deduplicating contacts with DuckDB..."):
                    con = duckdb.connect()
                    current_year = datetime.now().year
                    queries = []
                    for fp in file_paths:
                        queries.append(f"""
                            SELECT 
                                TRIM(first_name || ' ' || COALESCE(middle_name || ' ', '') || last_name) AS full_name,
                                ({current_year} - TRY_CAST(birth_year AS INTEGER)) AS age,
                                'NC' AS state,
                                res_city_desc AS city,
                                zip_code,
                                res_street_address AS street_address,
                                full_phone_number AS phone_number,
                                CASE 
                                    WHEN ({current_year} - TRY_CAST(birth_year AS INTEGER)) >= 65 
                                    THEN 'Medicare Eligible (65+)'
                                    ELSE 'Under-65 Commercial Demographic'
                                END AS coverage_eligibility
                            FROM read_csv('{fp}', delim='\t', header=true, ignore_errors=true, all_varchar=true)
                            WHERE status_cd = 'A'
                              AND TRY_CAST(birth_year AS INTEGER) IS NOT NULL
                        """)
                    full_sql = " UNION ALL ".join(queries)
                    ph_clause = "AND phone_number IS NOT NULL AND LENGTH(TRIM(phone_number)) >= 10" if only_with_phone else ""
                    df = con.execute(f"""
                        SELECT DISTINCT * FROM ({full_sql})
                        WHERE age BETWEEN {min_age} AND {max_age}
                        {ph_clause}
                        LIMIT {max_rows}
                    """).df()
                    con.close()

                if format_phones and not df.empty:
                    df["phone_number"] = df["phone_number"].apply(clean_phone)

                st.success(f"Extracted **{len(df):,}** unique NC contacts!")
                st.dataframe(df, use_container_width=True)
                st.download_button(
                    label=f"📥 Download {len(df):,} NC Contacts (CSV)",
                    data=df.to_csv(index=False).encode("utf-8"),
                    file_name=f"nc_contacts_age_{min_age}_to_{max_age}.csv",
                    mime="text/csv",
                    type="primary"
                )

# TAB 2: OHIO
with tab2:
    selected_oh = st.multiselect(
        "Choose Ohio Counties",
        options=list(OH_TOP_COUNTIES.keys()),
        default=["Franklin County, OH (Columbus)"]
    )
    if st.button("⚡ Extract OH Contacts", type="primary"):
        if not selected_oh:
            st.warning("Select at least one Ohio county.")
        else:
            file_paths = []
            with st.spinner("Downloading official Ohio public records..."):
                for label in selected_oh:
                    try:
                        url = OH_TOP_COUNTIES[label]
                        cid = url.split(":")[-1]
                        path = download_and_extract(url, f"oh_county_{cid}")
                        file_paths.append(path)
                    except Exception as e:
                        st.error(f"Could not load {label}: {e}")

            if file_paths:
                with st.spinner("Filtering Ohio records with DuckDB..."):
                    con = duckdb.connect()
                    current_year = datetime.now().year
                    queries = []
                    for fp in file_paths:
                        queries.append(f"""
                            SELECT 
                                TRIM(FIRST_NAME || ' ' || COALESCE(MIDDLE_NAME || ' ', '') || LAST_NAME) AS full_name,
                                ({current_year} - TRY_CAST(LEFT(DATE_OF_BIRTH, 4) AS INTEGER)) AS age,
                                'OH' AS state,
                                RESIDENTIAL_CITY AS city,
                                RESIDENTIAL_ZIP AS zip_code,
                                RESIDENTIAL_ADDRESS1 AS street_address,
                                '' AS phone_number,
                                CASE 
                                    WHEN ({current_year} - TRY_CAST(LEFT(DATE_OF_BIRTH, 4) AS INTEGER)) >= 65 
                                    THEN 'Medicare Eligible (65+)'
                                    ELSE 'Under-65 Commercial Demographic'
                                END AS coverage_eligibility
                            FROM read_csv('{fp}', delim=',', header=true, ignore_errors=true, all_varchar=true)
                            WHERE VOTER_STATUS = 'ACTIVE'
                              AND TRY_CAST(LEFT(DATE_OF_BIRTH, 4) AS INTEGER) IS NOT NULL
                        """)
                    full_sql = " UNION ALL ".join(queries)
                    df_oh = con.execute(f"""
                        SELECT DISTINCT * FROM ({full_sql})
