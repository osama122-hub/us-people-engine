import streamlit as st
import duckdb
import pandas as pd
import requests
import zipfile
import io
import os
from datetime import datetime

st.set_page_config(page_title="US People Data Engine", layout="wide")

st.title("🇺🇸 US People & Demographic Data Engine")
st.caption("High-speed public record processor • Filtered by State, Age & Medicare Eligibility (65+)")

# Official public county dataset endpoints (North Carolina State Board of Elections - Public Domain)
NC_COUNTIES = {
    "Wake County, NC (Raleigh)": "https://amazonaws.com",
    "Mecklenburg County, NC (Charlotte)": "https://amazonaws.com",
    "Guilford County, NC (Greensboro)": "https://amazonaws.com",
    "Forsyth County, NC (Winston-Salem)": "https://amazonaws.com",
    "Durham County, NC (Durham)": "https://amazonaws.com",
}

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

def load_county_data(label: str, url: str) -> str:
    """Downloads and extracts official public county file if not already cached."""
    safe_name = url.split("/")[-1].replace(".zip", ".txt")
    txt_path = os.path.join(DATA_DIR, safe_name)
    
    if not os.path.exists(txt_path):
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(url, headers=headers, timeout=60)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            first_file = zf.namelist()[0]
            with open(txt_path, "wb") as f:
                f.write(zf.read(first_file))
    return txt_path

with st.sidebar:
    st.header("1. Select Public Data Source")
    selected_sources = st.multiselect(
        "Choose US Counties to Load",
        options=list(NC_COUNTIES.keys()),
        default=["Wake County, NC (Raleigh)"]
    )
    
    st.header("2. Filter Criteria")
    min_age = st.number_input("Minimum Age", min_value=18, max_value=110, value=65)
    max_age = st.number_input("Maximum Age", min_value=18, max_value=110, value=85)
    only_with_phone = st.checkbox("Only records with Phone Number", value=True)
    max_rows = st.number_input("Max Records to Export", min_value=100, max_value=100000, value=5000, step=500)
    
    run_btn = st.button("⚡ Extract People Data", type="primary", use_container_width=True)

if run_btn:
    if not selected_sources:
        st.warning("Please select at least one county source on the left.")
    else:
        file_paths = []
        with st.spinner("Fetching official public records..."):
            for label in selected_sources:
                try:
                    path = load_county_data(label, NC_COUNTIES[label])
                    file_paths.append(path)
                except Exception as e:
                    st.error(f"Could not load {label}: {e}")

        if file_paths:
            with st.spinner("Filtering thousands of records with DuckDB..."):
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
                            res_street_address AS address,
                            full_phone_number AS phone,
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
                phone_filter = "AND phone IS NOT NULL AND LENGTH(TRIM(phone)) >= 10" if only_with_phone else ""
                
                final_query = f"""
                    SELECT DISTINCT *
                    FROM ({full_sql})
                    WHERE age BETWEEN {min_age} AND {max_age}
                    {phone_filter}
                    LIMIT {max_rows}
                """
                
                df = con.execute(final_query).df()
                con.close()

            st.success(f"Done! Extracted **{len(df):,}** records in seconds.")
            st.dataframe(df, use_container_width=True)
            
            st.download_button(
                label=f"📥 Download {len(df):,} Records (CSV)",
                data=df.to_csv(index=False).encode("utf-8"),
                file_name=f"us_people_age_{min_age}_to_{max_age}.csv",
                mime="text/csv",
                type="primary"
            )
else:
    st.info("👈 Select your target areas, set the Age Limit on the left, and click **Extract People Data**.")
