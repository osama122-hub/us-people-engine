import os
import zipfile
import streamlit as st
from engine import (
    DATA_DIR, FL_DOR_PORTAL_URL, FL_67_COUNTIES,
    fetch_fl_county_nal_from_dor, process_fl_property_roll
)

st.set_page_config(page_title="Florida 67-County 65+ Homeowner Portal", layout="wide")

st.title("🌴 Florida 67-County Homeowner & 65+ Senior Data Portal")
st.caption("Zero-login, 100% free Florida Department of Revenue NAL Property Roll processor")

with st.sidebar:
    st.header("1. Florida Target Filters")
    st.text_input("Target State", value="FL (Florida)", disabled=True)
    city_filter = st.text_input("Filter by Florida City (optional)", value="")
    only_senior_65 = st.checkbox("Filter Age 65+ Senior Homestead Exemption", value=True)
    max_rows = st.number_input("Max Records to Extract", min_value=100, max_value=250000, value=10000, step=1000)

st.subheader("Option 1: Direct 1-Click Florida County Downloader (All 67 Counties)")
c1, c2 = st.columns([2, 1])
with c1:
    selected_county = st.selectbox("Select Florida County (67 Counties)", list(FL_67_COUNTIES.keys()), index=0)
with c2:
    roll_year = st.selectbox("Tax Roll Year", ["2025", "2024", "2023"], index=0)

if st.button("⚡ Fetch & Extract Florida County Homeowners", type="primary"):
    with st.spinner(f"Fetching {selected_county} County ({roll_year}) NAL roll & filtering in DuckDB..."):
        try:
            csv_path = fetch_fl_county_nal_from_dor(selected_county, roll_year)
            df_res = process_fl_property_roll(csv_path, city_filter, only_senior_65, max_rows)
            st.success(f"Extracted **{len(df_res):,}** Florida homeowner records from **{selected_county} County**!")
            st.dataframe(df_res, use_container_width=True)
            st.download_button(
                label=f"📥 Download {len(df_res):,} {selected_county} Records (CSV)",
                data=df_res.to_csv(index=False).encode("utf-8"),
                file_name=f"fl_{selected_county.lower().replace(' ', '_')}_{roll_year}_homeowners.csv",
                mime="text/csv",
                type="primary"
            )
        except Exception as e:
            st.warning(str(e))

st.divider()
st.subheader("Option 2: Direct Upload (If County File Was Downloaded Manually)")
st.markdown(f"Grab any county NAL `.zip` or `.csv` directly from the official [Florida Dept. of Revenue Data Portal]({FL_DOR_PORTAL_URL}) and drop it here for instant DuckDB filtering:")

uploaded_nal = st.file_uploader("Upload Florida NAL File (.zip, .csv, or .txt)", type=["zip", "csv", "txt"])
if uploaded_nal is not None:
    raw_path = os.path.join(DATA_DIR, uploaded_nal.name)
    with open(raw_path, "wb") as f:
        f.write(uploaded_nal.getbuffer())

    if uploaded_nal.name.lower().endswith(".zip"):
        with zipfile.ZipFile(raw_path, "r") as zf:
            inner = [m for m in zf.namelist() if m.lower().endswith((".csv", ".txt"))][0]
            extracted_path = os.path.join(DATA_DIR, inner)
            with open(extracted_path, "wb") as out_f:
                out_f.write(zf.read(inner))
            raw_path = extracted_path

    if st.button("🏠 Process Uploaded Florida County File", type="primary"):
        with st.spinner("Filtering Florida 65+ homeowners in DuckDB..."):
            df_up = process_fl_property_roll(raw_path, city_filter, only_senior_65, max_rows)
        st.success(f"Extracted **{len(df_up):,}** Florida homeowner records!")
        st.dataframe(df_up, use_container_width=True)
        st.download_button(
            label=f"📥 Download {len(df_up):,} Florida Records (CSV)",
            data=df_up.to_csv(index=False).encode("utf-8"),
            file_name="florida_65plus_homeowners.csv",
            mime="text/csv",
            type="primary"
        )
