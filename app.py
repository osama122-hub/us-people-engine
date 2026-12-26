import streamlit as st
import duckdb
import os
from datetime import datetime
from engine import run_multichannel_people_search, clean_phone

st.set_page_config(page_title="US Multi-Channel People Engine", layout="wide")

st.title("🇺🇸 Multi-Channel US People & Decision-Maker Engine")
st.caption("Queries multiple public web directories + company contact crawlers for verified US individuals")

with st.expander("⚖️ Built-In Compliance & Legitimate Use Guidelines", expanded=False):
    st.markdown(
        "- **Permitted B2B / Public Outreach:** Extracts publicly listed business owners, founders, and executives from public web directories and company websites.\n"
        "- **Email & Phone Compliance:** Follow **CAN-SPAM** rules for business emails and scrub phone numbers against the **FTC Do Not Call (DNC) Registry** before calling."
    )

US_STATES = [
    "FL", "TX", "CA", "NY", "NC", "OH", "GA", "IL", "PA", "AZ",
    "WA", "MA", "NJ", "VA", "CO", "TN", "IN", "MO", "MD", "WI"
]

tab1, tab2 = st.tabs([
    "🌐 Multi-Channel Live People Discovery (FL & All US States)",
    "📂 Bulk Demographic CSV / State File Filter"
])

with tab1:
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        target_state = st.selectbox("Target US State", US_STATES, index=0)
    with c2:
        target_city = st.text_input("City (optional, e.g., Miami, Orlando, Tampa)", value="")
    with c3:
        target_industry = st.text_input("Industry / Niche (e.g., Real Estate, Healthcare, Construction)", value="Real Estate")
    with c4:
        max_people = st.number_input("Target People Count", min_value=10, max_value=500, value=100, step=25)

    only_with_contact = st.checkbox("Only show people with verified Email OR Phone Number", value=True)

    if st.button("🚀 Run Multi-Channel People Discovery", type="primary"):
        with st.spinner(f"Scanning multiple public directories & crawling company contact pages in {target_state}..."):
            df_people = run_multichannel_people_search(target_state, target_city, target_industry, max_people)

        if not df_people.empty and only_with_contact:
            df_people = df_people[(df_people["email"].str.len() > 3) | (df_people["phone_number"].str.len() >= 10)].reset_index(drop=True)

        if df_people.empty:
            st.warning("No matching records found for that exact filter—try broadening the city or unchecking the contact filter.")
        else:
            st.success(f"Found **{len(df_people):,}** verified US individuals in **{target_state}** across multiple channels!")
            st.dataframe(df_people, use_container_width=True)
            st.download_button(
                label=f"📥 Download {len(df_people):,} People Contacts (CSV)",
                data=df_people.to_csv(index=False).encode("utf-8"),
                file_name=f"us_people_{target_state.lower()}_{target_industry.lower().replace(' ', '_')}.csv",
                mime="text/csv",
                type="primary"
            )

with tab2:
    st.info("Upload any large US state or consumer CSV/TXT dataset to filter by **State**, **Age Limit**, and **Phone/Email** in milliseconds.")
    os.makedirs("data_cache", exist_ok=True)
    up_file = st.file_uploader("Upload State CSV or TXT File", type=["csv", "txt"])

    f1, f2, f3 = st.columns(3)
    with f1:
        min_age = st.number_input("Min Age", min_value=18, max_value=110, value=65)
    with f2:
        max_age = st.number_input("Max Age", min_value=18, max_value=110, value=85)
    with f3:
        st_filter = st.text_input("State Filter (e.g., FL)", value="FL")

    if up_file is not None:
        t_path = os.path.join("data_cache", up_file.name)
        with open(t_path, "wb") as f:
            f.write(up_file.getbuffer())
        con = duckdb.connect()
        cols = list(con.execute(f"SELECT * FROM read_csv_auto('{t_path}', ignore_errors=true, all_varchar=true) LIMIT 1").df().columns)

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            name_c = st.selectbox("Name Column", cols, index=0)
            age_c = st.selectbox("Age / DOB Column", cols, index=min(1, len(cols) - 1))
        with m2:
            state_c = st.selectbox("State Column", ["(Force FL)"] + cols, index=0)
            city_c = st.selectbox("City Column", ["(None)"] + cols, index=0)
        with m3:
            phone_c = st.selectbox("Phone Column", ["(None)"] + cols, index=0)
            email_c = st.selectbox("Email Column", ["(None)"] + cols, index=0)
        with m4:
            max_csv_rows = st.number_input("Max Export Rows", min_value=100, max_value=250000, value=10000)

        if st.button("⚡ Filter Uploaded Dataset", type="primary"):
            yr = datetime.now().year
            s_expr = "'FL'" if state_c == "(Force FL)" else f"UPPER(TRIM({state_c}))"
            c_expr = "''" if city_c == "(None)" else city_c
            p_expr = "''" if phone_c == "(None)" else phone_c
            e_expr = "''" if email_c == "(None)" else email_c
            age_sql = (
                f"CASE WHEN TRY_CAST({age_c} AS INTEGER) BETWEEN 18 AND 120 THEN TRY_CAST({age_c} AS INTEGER) "
                f"WHEN TRY_CAST(RIGHT(TRIM({age_c}), 4) AS INTEGER) BETWEEN 1900 AND {yr} THEN ({yr} - TRY_CAST(RIGHT(TRIM({age_c}), 4) AS INTEGER)) "
                f"ELSE NULL END"
            )
            w_st = f"AND state = '{st_filter.strip().upper()}'" if st_filter.strip() else ""
            q = (
                f"SELECT DISTINCT * FROM (SELECT {name_c} AS full_name, {age_sql} AS age, {s_expr} AS state, "
                f"{c_expr} AS city, {p_expr} AS phone_number, {e_expr} AS email "
                f"FROM read_csv_auto('{t_path}', ignore_errors=true, all_varchar=true)) "
                f"WHERE age BETWEEN {min_age} AND {max_age} {w_st} LIMIT {max_csv_rows}"
            )
            res = con.execute(q).df()
            con.close()
            if not res.empty and "phone_number" in res.columns:
                res["phone_number"] = res["phone_number"].apply(clean_phone)
            st.success(f"Filtered **{len(res):,}** records in seconds!")
            st.dataframe(res, use_container_width=True)
            st.download_button(f"📥 Download {len(res):,} Filtered Records (CSV)", res.to_csv(index=False).encode("utf-8"), "filtered_people.csv", "text/csv", type="primary")
