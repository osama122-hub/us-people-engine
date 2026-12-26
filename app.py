import streamlit as st
import duckdb
import os
from datetime import datetime
from engine import (
    DATA_DIR, NC_TOP_COUNTIES, OH_TOP_COUNTIES, FL_PUBLIC_FEEDS, get_all_nc_sources,
    clean_phone, download_and_extract, query_nc_files, query_oh_files, query_fl_public_feed
)

st.set_page_config(page_title="US People Data Engine", layout="wide")

st.title("🇺🇸 Compliant US People & Demographic Portal")
st.caption("High-speed DuckDB engine • Filtered by State, Age Limit, City & Public Registries")

with st.expander("⚖️ Built-In Compliance & Legitimate Use Guidelines", expanded=False):
    st.markdown(
        "- **Permitted Use:** Public demographic and state registry files are for lawful research, B2B/professional outreach, or permitted communications.\n"
        "- **Telemarketing / DNC:** Scrub any phone numbers against the **FTC National Do Not Call (DNC) Registry** before placing outbound sales calls.\n"
        "- **Insurance & Age Accuracy:** Ages **65+** in demographic tabs are labeled as **Medicare Eligible (Demographic)**. Never fabricate private insurance carriers."
    )

with st.sidebar:
    st.header("1. Global Filters")
    min_age = st.number_input("Minimum Age (NC/OH/Upload)", min_value=18, max_value=110, value=65)
    max_age = st.number_input("Maximum Age (NC/OH/Upload)", min_value=18, max_value=110, value=85)
    city_filter = st.text_input("Filter by City (optional)", value="")
    only_with_phone = st.checkbox("Require Phone Number", value=True)
    format_phones = st.checkbox("Format Phones (XXX) XXX-XXXX", value=True)
    max_rows = st.number_input("Max Records to Extract", min_value=100, max_value=250000, value=10000, step=1000)

tab1, tab2, tab3, tab4 = st.tabs([
    "🌴 Florida (Live Public Registries)",
    "⚡ North Carolina (Live Age + Phone)",
    "⚡ Ohio (Live Age + Address)",
    "📂 Custom State CSV Filter"
])

with tab1:
    st.info("Pulls live, 100% public **Florida State Registry (DBPR)** records with Name, FL City, Zip, Address & Public Phone—no file upload needed.")
    fl_choice = st.selectbox("Select Live Florida Public Dataset", list(FL_PUBLIC_FEEDS.keys()))
    if st.button("🌴 Extract Live Florida Contacts", type="primary"):
        with st.spinner("Fetching live Florida public registry..."):
            try:
                cache_key = "fl_" + fl_choice.split("-")[1].strip().split()[0].lower()
                df_fl_live = query_fl_public_feed(FL_PUBLIC_FEEDS[fl_choice], cache_key, city_filter, only_with_phone, max_rows)
                if format_phones and not df_fl_live.empty:
                    df_fl_live["phone_number"] = df_fl_live["phone_number"].apply(clean_phone)
                st.success(f"Extracted **{len(df_fl_live):,}** live Florida records!")
                st.dataframe(df_fl_live, use_container_width=True)
                st.download_button(f"📥 Download {len(df_fl_live):,} FL Records (CSV)", df_fl_live.to_csv(index=False).encode("utf-8"), "florida_live_contacts.csv", "text/csv", type="primary")
            except Exception as e:
                st.error(f"Could not fetch live Florida feed: {e}")

with tab2:
    all_nc = get_all_nc_sources()
    select_top = st.checkbox("Select All Top 10 Largest NC Counties", value=False)
    default_nc = list(NC_TOP_COUNTIES.keys()) if select_top else ["Wake County, NC (Raleigh)"]
    selected_nc = st.multiselect("North Carolina Counties (100 Available)", list(all_nc.keys()), default=default_nc)

    if st.button("⚡ Extract NC Contacts", type="primary"):
        if not selected_nc:
            st.warning("Select at least one county.")
        else:
            paths = []
            prog = st.progress(0)
            with st.spinner("Downloading & caching official NC records..."):
                for i, lbl in enumerate(selected_nc):
                    try:
                        url = all_nc[lbl]
                        paths.append(download_and_extract(url, url.split("/")[-1].replace(".zip", "")))
                    except Exception as e:
                        st.error(f"Error loading {lbl}: {e}")
                    prog.progress((i + 1) / len(selected_nc))
            if paths:
                df = query_nc_files(paths, min_age, max_age, only_with_phone, city_filter, max_rows)
                if format_phones and not df.empty:
                    df["phone_number"] = df["phone_number"].apply(clean_phone)
                st.success(f"Extracted **{len(df):,}** unique NC records!")
                st.dataframe(df, use_container_width=True)
                st.download_button(f"📥 Download {len(df):,} NC Records (CSV)", df.to_csv(index=False).encode("utf-8"), f"nc_data_{min_age}_{max_age}.csv", "text/csv", type="primary")

with tab3:
    selected_oh = st.multiselect("Ohio Counties", list(OH_TOP_COUNTIES.keys()), default=["Franklin County, OH (Columbus)"])
    if st.button("⚡ Extract OH Contacts", type="primary"):
        if not selected_oh:
            st.warning("Select at least one Ohio county.")
        else:
            paths = []
            with st.spinner("Downloading official OH records..."):
                for lbl in selected_oh:
                    try:
                        url = OH_TOP_COUNTIES[lbl]
                        paths.append(download_and_extract(url, f"oh_{url.split(':')[-1]}"))
                    except Exception as e:
                        st.error(f"Error loading {lbl}: {e}")
            if paths:
                df_oh = query_oh_files(paths, min_age, max_age, city_filter, max_rows)
                st.success(f"Extracted **{len(df_oh):,}** unique OH records!")
                st.dataframe(df_oh, use_container_width=True)
                st.download_button(f"📥 Download {len(df_oh):,} OH Records (CSV)", df_oh.to_csv(index=False).encode("utf-8"), f"oh_data_{min_age}_{max_age}.csv", "text/csv", type="primary")

with tab4:
    st.info("Upload any compliant US state CSV/TXT dataset to filter by **State**, **Age**, **City**, and **Phone/Email** in seconds.")
    up_file = st.file_uploader("Upload State CSV or TXT File", type=["csv", "txt"])
    st_code = st.text_input("Filter by State Code (leave blank for all states)", value="FL")

    if up_file is not None:
        t_path = os.path.join(DATA_DIR, up_file.name)
        with open(t_path, "wb") as f:
            f.write(up_file.getbuffer())
        con = duckdb.connect()
        cols = list(con.execute(f"SELECT * FROM read_csv_auto('{t_path}', ignore_errors=true, all_varchar=true) LIMIT 1").df().columns)

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            name_c = st.selectbox("Name Column", cols, index=0)
            age_c = st.selectbox("Age or Birth Year/DOB Column", cols, index=min(1, len(cols) - 1))
        with c2:
            state_c = st.selectbox("State Column", ["(None - Force FL)"] + cols, index=0)
            city_c = st.selectbox("City Column", ["(None)"] + cols, index=0)
        with c3:
            phone_c = st.selectbox("Phone Column", ["(None)"] + cols, index=0)
            email_c = st.selectbox("Email Column", ["(None)"] + cols, index=0)
        with c4:
            addr_c = st.selectbox("Address Column", ["(None)"] + cols, index=0)
            zip_c = st.selectbox("Zip Column", ["(None)"] + cols, index=0)

        if st.button("⚡ Filter Uploaded File", type="primary"):
            yr = datetime.now().year
            s_expr = "'FL'" if state_c == "(None - Force FL)" else f"UPPER(TRIM({state_c}))"
            c_expr = "''" if city_c == "(None)" else city_c
            p_expr = "''" if phone_c == "(None)" else phone_c
            e_expr = "''" if email_c == "(None)" else email_c
            a_expr = "''" if addr_c == "(None)" else addr_c
            z_expr = "''" if zip_c == "(None)" else zip_c

            age_sql = (
                f"CASE WHEN TRY_CAST({age_c} AS INTEGER) BETWEEN 18 AND 120 THEN TRY_CAST({age_c} AS INTEGER) "
                f"WHEN TRY_CAST(RIGHT(TRIM({age_c}), 4) AS INTEGER) BETWEEN 1900 AND {yr} THEN ({yr} - TRY_CAST(RIGHT(TRIM({age_c}), 4) AS INTEGER)) "
                f"WHEN TRY_CAST(LEFT(TRIM({age_c}), 4) AS INTEGER) BETWEEN 1900 AND {yr} THEN ({yr} - TRY_CAST(LEFT(TRIM({age_c}), 4) AS INTEGER)) "
                f"ELSE NULL END"
            )
            w_st = f"AND state = '{st_code.strip().upper()}'" if st_code.strip() else ""
            w_ct = f"AND UPPER(TRIM(city)) LIKE '%{city_filter.strip().upper()}%'" if (city_filter.strip() and city_c != "(None)") else ""
            w_ph = "AND LENGTH(TRIM(phone_number)) >= 10" if (only_with_phone and phone_c != "(None)") else ""

            q_fl = (
                f"SELECT DISTINCT * FROM ("
                f"SELECT {name_c} AS full_name, {age_sql} AS age, {s_expr} AS state, {c_expr} AS city, "
                f"{z_expr} AS zip_code, {a_expr} AS street_address, {p_expr} AS phone_number, {e_expr} AS email, "
                f"CASE WHEN ({age_sql}) >= 65 THEN 'Medicare Eligible (65+)' ELSE 'Under-65 Demographic' END AS coverage_eligibility, "
                f"'User-Uploaded File - Verify Opt-In & DNC Compliance' AS compliance_notice "
                f"FROM read_csv_auto('{t_path}', ignore_errors=true, all_varchar=true)"
                f") WHERE age BETWEEN {min_age} AND {max_age} {w_st} {w_ct} {w_ph} LIMIT {max_rows}"
            )
            res = con.execute(q_fl).df()
            con.close()
            if format_phones and not res.empty and "phone_number" in res.columns:
                res["phone_number"] = res["phone_number"].apply(clean_phone)
            st.success(f"Filtered **{len(res):,}** records in seconds!")
            st.dataframe(res, use_container_width=True)
            st.download_button(f"📥 Download {len(res):,} Filtered Records (CSV)", res.to_csv(index=False).encode("utf-8"), f"fl_filtered_{min_age}_{max_age}.csv", "text/csv", type="primary")
