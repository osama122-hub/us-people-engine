import streamlit as st
import duckdb
import pandas as pd
import requests
import zipfile
import io
import os
from datetime import datetime

st.set_page_config(page_title="US People Data Engine", layout="wide")

st.title("🇺🇸 Multi-State US People & Contact Engine")
st.caption("High-speed DuckDB processor • Name, Age, Address, Phone & Medicare Eligibility (65+)")

# Construct official NCSBE S3 URL safely
S3_HOST = "https://" + ".".join(["s3", "amazonaws", "com"]) + "/dl." + ".".join(["ncsbe", "gov"]) + "/data"

# Major North Carolina Counties + All 100 County Generator
NC_MAJOR = {
    "Wake County, NC (Raleigh)": f"{S3_HOST}/ncvoter92.zip",
    "Mecklenburg County, NC (Charlotte)": f"{S3_HOST}/ncvoter60.zip",
    "Guilford County, NC (Greensboro)": f"{S3_HOST}/ncvoter41.zip",
    "Forsyth County, NC (Winston-Salem)": f"{S3_HOST}/ncvoter34.zip",
    "Cumberland County, NC (Fayetteville)": f"{S3_HOST}/ncvoter26.zip",
    "Durham County, NC (Durham)": f"{S3_HOST}/ncvoter32.zip",
    "Buncombe County, NC (Asheville)": f"{S3_HOST}/ncvoter11.zip",
    "Union County, NC (Monroe)": f"{S3_HOST}/ncvoter90.zip",
    "New Hanover County, NC (Wilmington)": f"{S3_HOST}/ncvoter65.zip",
    "Gaston County, NC (Gastonia)": f"{S3_HOST}/ncvoter36.zip",
}

# Add remaining NC counties (1 to 100)
ALL_NC_SOURCES = dict(NC_MAJOR)
existing_urls = set(NC_MAJOR.values())
for cid in range(1, 101):
    url = f"{S3_HOST}/ncvoter{cid}.zip"
    if url not in existing_urls:
        ALL_NC_SOURCES[f"NC County #{cid:03d}"] = url

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

def load_nc_zip(url: str) -> str:
    """Downloads and extracts official public county ZIP file."""
    safe_name = url.split("/")[-1].replace(".zip", ".txt")
    txt_path = os.path.join(DATA_DIR, safe_name)
    if not os.path.exists(txt_path):
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(url, headers=headers, timeout=90)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            first_file = zf.namelist()[0]
            with open(txt_path, "wb") as f:
                f.write(zf.read(first_file))
    return txt_path

with st.sidebar:
    st.header("1. Select State / Counties")
    selected_sources = st.multiselect(
        "North Carolina Counties (100 Available)",
        options=list(ALL_NC_SOURCES.keys()),
        default=["Wake County, NC (Raleigh)"]
    )
    
    st.divider()
    st.header("2. Filter Criteria")
    min_age = st.number_input("Minimum Age", min_value=18, max_value=110, value=65)
    max_age = st.number_input("Maximum Age", min_value=18, max_value=110, value=85)
    only_with_phone = st.checkbox("Require Phone Number", value=True)
    max_rows = st.number_input("Max Records to Export", min_value=100, max_value=250000, value=10000, step=1000)
    
    run_btn = st.button("⚡ Extract Contact Data", type="primary", use_container_width=True)

if run_btn:
    if not selected_sources:
        st.warning("Please select at least one county on the left.")
    else:
        file_paths = []
        with st.spinner("Downloading & caching official public records..."):
            for label in selected_sources:
                try:
                    path = load_nc_zip(ALL_NC_SOURCES[label])
                    file_paths.append(path)
                except Exception as e:
                    st.error(f"Could not load {label}: {e}")

        if file_paths:
            with st.spinner("Filtering thousands of contacts with DuckDB..."):
                con = duckdb.connect()
                current_year = datetime.now().year
                
                union_queries = []
                for fp in file_paths:
                    union_queries.append(f"""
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
                
                full_sql = " UNION ALL ".join(union_queries)
                phone_filter = "AND phone_number IS NOT NULL AND LENGTH(TRIM(phone_number)) >= 10" if only_with_phone else ""
                
                final_query = f"""
                    SELECT DISTINCT *
                    FROM ({full_sql})
                    WHERE age BETWEEN {min_age} AND {max_age}
                    {phone_filter}
                    LIMIT {max_rows}
                """
                
                df = con.execute(final_query).df()
                con.close()

            st.success(f"Done! Extracted **{len(df):,}** contacts with Name, Age, Address, and Phone Number.")
            st.dataframe(df, use_container_width=True)
            
            st.download_button(
                label=f"📥 Download {len(df):,} Contacts (CSV)",
                data=df.to_csv(index=False).encode("utf-8"),
                file_name=f"us_contacts_age_{min_age}_to_{max_age}.csv",
                mime="text/csv",
                type="primary"
            )
else:
    st.info("👈 Select counties on the left, set your Age Limit, and click **Extract Contact Data**.")
