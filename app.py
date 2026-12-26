import os
import duckdb
import streamlit as st
from engine import (
    DATA_DIR, FL_DOR_PORTAL_URL,
    search_datagov_florida, search_archive_florida, fetch_archive_csv_files,
    download_public_csv, process_fl_property_roll
)

st.set_page_config(page_title="Florida Open Public Data Portal", layout="wide")

st.title("🌴 Florida Open Public Data & Demographic Portal")
st.caption("Powered by Florida Dept. of Revenue Property Rolls, Data.gov Open API & Internet Archive Public Datasets")

with st.sidebar:
    st.header("1. Florida Target Filters")
    st.text_input("Target State", value="FL (Florida)", disabled=True)
    city_filter = st.text_input("Filter by Florida City (optional)", value="")
    only_senior_65 = st.checkbox("Filter Senior Homestead Exemption (Age 65+)", value=True)
    max_rows = st.number_input("Max Records to Extract", min_value=100, max_value=250000, value=10000, step=1000)

tab1, tab2, tab3 = st.tabs([
    "🏠 Florida Property Rolls (65+ Senior Homeowners)",
    "🏛️ Data.gov Live Florida Search",
    "📚 Internet Archive Public Datasets"
])

# TAB 1: FLORIDA DEPT OF REVENUE PROPERTY TAX ROLLS
with tab1:
    st.info(
        f"Florida counties publish free, open-access **NAL Property Tax Rolls** on the official "
        f"[Florida Department of Revenue Data Portal]({FL_DOR_PORTAL_URL}). "
        f"Upload any county NAL CSV/ZIP file below—our DuckDB engine automatically extracts **Florida Homeowners** "
        f"and filters for **Florida's Age 65+ Senior Homestead Exemption**."
    )
    dor_file = st.file_uploader("Upload Florida County NAL Property Roll (.csv, .txt, or .zip)", type=["csv", "txt", "zip"])

    if dor_file is not None:
        raw_path = os.path.join(DATA_DIR, dor_file.name)
        with open(raw_path, "wb") as f:
            f.write(dor_file.getbuffer())

        # If user uploaded a ZIP from FL DOR, unpack it first
        if dor_file.name.lower().endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(raw_path, "r") as zf:
                inner = [m for m in zf.namelist() if m.lower().endswith((".csv", ".txt"))][0]
                extracted_path = os.path.join(DATA_DIR, inner)
                with open(extracted_path, "wb") as out_f:
                    out_f.write(zf.read(inner))
                raw_path = extracted_path

        if st.button("🏠 Extract Florida Property Owners", type="primary"):
            with st.spinner("Processing Florida property roll in DuckDB..."):
                df_dor = process_fl_property_roll(raw_path, city_filter, only_senior_65, max_rows)
            st.success(f"Extracted **{len(df_dor):,}** Florida homeowner records!")
            st.dataframe(df_dor, use_container_width=True)
            st.download_button(
                label=f"📥 Download {len(df_dor):,} FL Property Records (CSV)",
                data=df_dor.to_csv(index=False).encode("utf-8"),
                file_name="florida_property_owners.csv",
                mime="text/csv",
                type="primary"
            )

# TAB 2: DATA.GOV LIVE FLORIDA SEARCH
with tab2:
    st.info("Search **Data.gov** live for open-access federal & Florida CSV datasets and load them directly into DuckDB.")
    dg_query = st.text_input("Search Data.gov Florida Datasets", value="Senior Population Demographics")
    if st.button("🔍 Search Data.gov", type="primary"):
        with st.spinner("Querying Data.gov Open API..."):
            try:
                st.session_state["dg_results"] = search_datagov_florida(dg_query)
            except Exception as e:
                st.error(f"Data.gov search error: {e}")

    dg_results = st.session_state.get("dg_results", [])
    if dg_results:
        titles = [f"{r['title']} ({r['organization']})" for r in dg_results]
        picked_idx = st.selectbox("Select a Public Dataset to Load", range(len(titles)), format_func=lambda i: titles[i])
        chosen = dg_results[picked_idx]
        st.caption(f"Direct Public CSV URL: `{chosen['csv_url']}`")

        if st.button("⚡ Download & Filter Selected Data.gov CSV"):
            with st.spinner("Downloading & querying public CSV..."):
                try:
                    csv_path = download_public_csv(chosen["csv_url"], f"datagov_{picked_idx}")
                    con = duckdb.connect()
                    df_dg = con.execute(f"SELECT * FROM read_csv_auto('{csv_path}', ignore_errors=true, all_varchar=true) LIMIT {max_rows}").df()
                    con.close()
                    st.success(f"Loaded **{len(df_dg):,}** rows from Data.gov!")
                    st.dataframe(df_dg, use_container_width=True)
                    st.download_button(
                        label=f"📥 Download {len(df_dg):,} Rows (CSV)",
                        data=df_dg.to_csv(index=False).encode("utf-8"),
                        file_name="datagov_florida_export.csv",
                        mime="text/csv"
                    )
                except Exception as e:
                    st.error(f"Could not parse remote CSV: {e}")

# TAB 3: INTERNET ARCHIVE PUBLIC DATASETS
with tab3:
    st.info("Search **Internet Archive** for public-domain historical Florida CSV datasets (avoid restricted voter rolls).")
    ia_query = st.text_input("Search Internet Archive Public Datasets", value="directory OR business OR demographics")
    if st.button("🔍 Search Internet Archive", type="primary"):
        with st.spinner("Searching Internet Archive..."):
            try:
                st.session_state["ia_results"] = search_archive_florida(ia_query)
            except Exception as e:
                st.error(f"Internet Archive search error: {e}")

    ia_results = st.session_state.get("ia_results", [])
    if ia_results:
        ia_labels = [f"{r['title']} ({r['date']})" for r in ia_results]
        ia_idx = st.selectbox("Select an Archive Collection", range(len(ia_labels)), format_func=lambda i: ia_labels[i])
        chosen_ia = ia_results[ia_idx]
        st.markdown(f"[View Original Archive Record]({chosen_ia['details_url']})")

        if st.button("⚡ Fetch & Load CSV from Archive"):
            with st.spinner("Checking Archive item for CSV files..."):
                try:
                    csv_links = fetch_archive_csv_files(chosen_ia["identifier"])
                    if not csv_links:
                        st.warning("No direct CSV file inside this archive item—try another item.")
                    else:
                        csv_path = download_public_csv(csv_links[0], f"ia_{chosen_ia['identifier']}")
                        con = duckdb.connect()
                        df_ia = con.execute(f"SELECT * FROM read_csv_auto('{csv_path}', ignore_errors=true, all_varchar=true) LIMIT {max_rows}").df()
                        con.close()
                        st.success(f"Loaded **{len(df_ia):,}** rows from Internet Archive!")
                        st.dataframe(df_ia, use_container_width=True)
                        st.download_button(
                            label=f"📥 Download {len(df_ia):,} Archive Rows (CSV)",
                            data=df_ia.to_csv(index=False).encode("utf-8"),
                            file_name="archive_florida_export.csv",
                            mime="text/csv"
                        )
                except Exception as e:
                    st.error(f"Archive load error: {e}")
