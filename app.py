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
st.caption("High-speed DuckDB processor • Name, Age, Address, Phone, Email & Medicare Eligibility (65+)")

# Construct official NCSBE S3 URL safely
S3_HOST = "https://" + ".".join(["s3", "amazonaws", "com"]) + "/dl." + ".".join(["ncsbe", "gov"]) + "/data"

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

ALL_NC_SOURCES = dict(NC_MAJOR)
existing_urls = set(NC_MAJOR.values())
for cid in range(1, 101):
    url = f"{S3_HOST}/ncvoter{cid}.zip"
    if url not in existing_urls:
        ALL_NC_SOURCES[f"NC County #{cid:03d}"] = url

DATA_DIR = "data_cache"
os.makedirs(DATA_DIR, exist_ok=True)

def load_nc_zip(url: str) -> str:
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

# Global Sidebar Filters
with st.sidebar:
    st.header("1. Age & Contact Filters")
    min_age = st.number_input("Minimum Age", min_value=18, max_value=110, value=65)
    max_age = st.number_input("Maximum Age", min_value=18, max_value=110, value=85)
    only_with_phone = st.checkbox("Require Phone Number", value=True)
    max_rows = st.number_input("Max Records to Export", min_value=100, max_value=250000, value=10000, step=1000)

tab1, tab2 = st.tabs(["⚡ North Carolina (1-Click Live)", "🌴 Florida & Other States (File / Bulk Filter)"])

# TAB 1: LIVE NORTH CAROLINA ENGINE
with tab1:
    selected_sources = st.multiselect(
        "Select North Carolina Counties (100 Available)",
        options=list(ALL_NC_SOURCES.keys()),
        default=["Wake County, NC (Raleigh)"]
    )
    if st.button("⚡ Extract NC Contact Data", type="primary"):
        if not selected_sources:
            st.warning("Please select at least one county.")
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
                with st.spinner("Filtering contacts with DuckDB..."):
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
                    df = con.execute(f"""
                        SELECT DISTINCT * FROM ({full_sql})
                        WHERE age BETWEEN {min_age} AND {max_age}
                        {phone_filter}
                        LIMIT {max_rows}
                    """).df()
                    con.close()

                st.success(f"Extracted **{len(df):,}** NC contacts.")
                st.dataframe(df, use_container_width=True)
                st.download_button(
                    label=f"📥 Download {len(df):,} NC Contacts (CSV)",
                    data=df.to_csv(index=False).encode("utf-8"),
                    file_name=f"nc_contacts_age_{min_age}_to_{max_age}.csv",
                    mime="text/csv",
                    type="primary"
                )

# TAB 2: FLORIDA & MULTI-STATE BULK FILTER ENGINE
with tab2:
    st.info("Upload any Florida or US state CSV/TXT dataset (supports millions of rows) to filter by **State (FL)**, **Age**, and **Phone/Email** in seconds.")
    uploaded_file = st.file_uploader("Upload Florida / State CSV or TXT File", type=["csv", "txt"])
    target_state_filter = st.text_input("Filter by State Code (leave blank for all states in file)", value="FL")

    if uploaded_file is not None:
        temp_path = os.path.join(DATA_DIR, uploaded_file.name)
        with open(temp_path, "wb") as f:
            f.write(uploaded_file.getbuffer())

        con = duckdb.connect()
        preview_df = con.execute(f"SELECT * FROM read_csv_auto('{temp_path}', ignore_errors=true, all_varchar=true) LIMIT 5").df()
        cols = list(preview_df.columns)
        st.write("**Detected Columns:**", cols)

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            name_col = st.selectbox("Name Column", cols, index=0)
            age_or_dob_col = st.selectbox("Age or Birth Year/DOB Column", cols, index=min(1, len(cols)-1))
        with c2:
            state_col = st.selectbox("State Column", ["(None - Force FL)"] + cols, index=0)
            city_col = st.selectbox("City Column", ["(None)"] + cols, index=0)
        with c3:
            phone_col = st.selectbox("Phone Column", ["(None)"] + cols, index=0)
            email_col = st.selectbox("Email Column", ["(None)"] + cols, index=0)
        with c4:
            addr_col = st.selectbox("Address Column", ["(None)"] + cols, index=0)
            zip_col = st.selectbox("Zip Column", ["(None)"] + cols, index=0)

        if st.button("⚡ Filter Florida / State File", type="primary"):
            current_year = datetime.now().year
            state_expr = "'FL'" if state_col == "(None - Force FL)" else f"UPPER(TRIM({state_col}))"
            city_expr = "''" if city_col == "(None)" else city_col
            phone_expr = "''" if phone_col == "(None)" else phone_col
            email_expr = "''" if email_col == "(None)" else email_col
            addr_expr = "''" if addr_col == "(None)" else addr_col
            zip_expr = "''" if zip_col == "(None)" else zip_col

            # Automatically handles exact age (e.g., 68) OR birth year/DOB (e.g., 1955 or 04/12/1955)
            age_calc = f"""
                CASE 
                    WHEN TRY_CAST({age_or_dob_col} AS INTEGER) BETWEEN 18 AND 120 THEN TRY_CAST({age_or_dob_col} AS INTEGER)
                    WHEN TRY_CAST(RIGHT(TRIM({age_or_dob_col}), 4) AS INTEGER) BETWEEN 1900 AND {current_year} 
                        THEN ({current_year} - TRY_CAST(RIGHT(TRIM({age_or_dob_col}), 4) AS INTEGER))
                    WHEN TRY_CAST(LEFT(TRIM({age_or_dob_col}), 4) AS INTEGER) BETWEEN 1900 AND {current_year} 
                        THEN ({current_year} - TRY_CAST(LEFT(TRIM({age_or_dob_col}), 4) AS INTEGER))
                    ELSE NULL
                END
            """

            st_where = f"AND state = '{target_state_filter.strip().upper()}'" if target_state_filter.strip() else ""
            ph_where = "AND LENGTH(TRIM(phone_number)) >= 10" if (only_with_phone and phone_col != "(None)") else ""

            query = f"""
                SELECT DISTINCT * FROM (
                    SELECT 
                        {name_col} AS full_name,
                        {age_calc} AS age,
                        {state_expr} AS state,
                        {city_expr} AS city,
                        {zip_expr} AS zip_code,
                        {addr_expr} AS street_address,
                        {phone_expr} AS phone_number,
                        {email_expr} AS email,
                        CASE 
                            WHEN ({age_calc}) >= 65 THEN 'Medicare Eligible (65+)'
                            ELSE 'Under-65 Commercial Demographic'
                        END AS coverage_eligibility
                    FROM read_csv_auto('{temp_path}', ignore_errors=true, all_varchar=true)
                )
                WHERE age BETWEEN {min_age} AND {max_age}
                {st_where}
                {ph_where}
