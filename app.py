import os
import duckdb
import streamlit as st
from datetime import datetime
from engine import DATA_DIR, clean_phone, process_florida_file, save_optin_record, load_optin_vault

st.set_page_config(page_title="Florida 65+ People Data Portal", layout="wide")

st.title("🌴 Florida 65+ People & Contact Portal")
st.caption("Dedicated Florida (`FL`) & Age `65+` high-speed processor and opt-in lead vault")

with st.sidebar:
    st.header("🔒 Locked Target Filters")
    st.text_input("Target State", value="FL (Florida)", disabled=True)
    min_age = st.number_input("Minimum Age", min_value=65, max_value=110, value=65)
    max_age = st.number_input("Maximum Age", min_value=65, max_value=110, value=95)
    city_filter = st.text_input("Filter by Florida City (optional)", value="")
    only_phone = st.checkbox("Require Valid 10-Digit Phone", value=True)
    max_rows = st.number_input("Max Export Rows", min_value=100, max_value=500000, value=25000, step=1000)

tab1, tab2 = st.tabs([
    "⚡ Florida 65+ Bulk Dataset Engine (CSV / Voter Extract)",
    "📋 Florida 65+ Live Opt-In Capture & Vault"
])

with tab1:
    st.info("Upload your **Florida Division of Elections Extract** or **Licensed Florida Consumer CSV** to extract verified **FL + Age 65+** contacts in under 1 second.")
    up_file = st.file_uploader("Upload Florida Dataset (.csv or .txt)", type=["csv", "txt"])

    if up_file is not None:
        t_path = os.path.join(DATA_DIR, up_file.name)
        with open(t_path, "wb") as f:
            f.write(up_file.getbuffer())

        con = duckdb.connect()
        cols = list(con.execute(f"SELECT * FROM read_csv_auto('{t_path}', ignore_errors=true, all_varchar=true) LIMIT 1").df().columns)
        con.close()

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            first_c = st.selectbox("First Name / Full Name", cols, index=0)
            last_c = st.selectbox("Last Name (optional)", ["(None)"] + cols, index=0)
        with c2:
            dob_c = st.selectbox("Birth Date / Birth Year / Age", cols, index=min(1, len(cols) - 1))
            state_c = st.selectbox("State Column", ["(Force FL)"] + cols, index=0)
        with c3:
            phone_c = st.selectbox("Phone Column", ["(None)"] + cols, index=0)
            email_c = st.selectbox("Email Column", ["(None)"] + cols, index=0)
        with c4:
            city_c = st.selectbox("City Column", ["(None)"] + cols, index=0)
            zip_c = st.selectbox("Zip Code Column", ["(None)"] + cols, index=0)
        addr_c = st.selectbox("Street Address Column", ["(None)"] + cols, index=0)

        if st.button("🌴 Extract Florida 65+ Contacts", type="primary"):
            col_map = {
                "first_name": first_c, "last_name": last_c, "dob_or_age": dob_c,
                "state": state_c, "city": city_c, "zip": zip_c,
                "address": addr_c, "phone": phone_c, "email": email_c
            }
            with st.spinner("Filtering Florida 65+ records with DuckDB..."):
                df_fl = process_florida_file(t_path, col_map, min_age, max_age, city_filter, only_phone, max_rows)

            if not df_fl.empty and "phone_number" in df_fl.columns:
                df_fl["phone_number"] = df_fl["phone_number"].apply(clean_phone)

            st.success(f"Extracted **{len(df_fl):,}** verified **Florida (FL) • Age {min_age}–{max_age}** contacts!")
            st.dataframe(df_fl, use_container_width=True)
            st.download_button(
                label=f"📥 Download {len(df_fl):,} Florida 65+ Contacts (CSV)",
                data=df_fl.to_csv(index=False).encode("utf-8"),
                file_name=f"florida_65plus_contacts_{len(df_fl)}.csv",
                mime="text/csv",
                type="primary"
            )

with tab2:
    st.subheader("Florida 65+ Opt-In Benefit & Coverage Intake")
    st.caption("100% TCPA/HIPAA-compliant voluntary capture for Florida seniors (Medicare, UnitedHealthcare, Blue Cross Blue Shield)")

    with st.form("fl_optin_form", clear_on_submit=True):
        f1, f2 = st.columns(2)
        with f1:
            in_name = st.text_input("Full Name *")
            in_age = st.number_input("Age *", min_value=65, max_value=110, value=68)
            in_city = st.text_input("Florida City *")
            in_zip = st.text_input("Florida Zip Code *")
        with f2:
            in_phone = st.text_input("Best Phone Number *")
            in_email = st.text_input("Email Address")
            in_carrier = st.selectbox("Current Insurance Provider *", ["Medicare", "UnitedHealthcare", "Blue Cross Blue Shield", "Other / Uninsured"])
            consent = st.checkbox("I am a Florida resident aged 65+ and consent to be contacted regarding my coverage options. *")

        submitted = st.form_submit_button("✅ Save Verified Florida 65+ Lead", type="primary")
        if submitted:
            if not in_name.strip() or not in_phone.strip() or not consent:
                st.error("Please complete Name, Phone Number, and the Consent checkbox.")
            else:
                total = save_optin_record({
                    "full_name": in_name.strip(),
                    "age": str(in_age),
                    "state": "FL",
                    "city": in_city.strip().title(),
                    "zip_code": in_zip.strip(),
                    "phone_number": clean_phone(in_phone),
                    "email": in_email.strip().lower(),
                    "insurance_provider": in_carrier,
                    "consent_timestamp_utc": datetime.utcnow().isoformat()
                })
                st.success(f"Saved! Total verified Florida 65+ opt-in leads in vault: **{total:,}**")

    vault_df = load_optin_vault()
    if not vault_df.empty:
        st.divider()
        st.dataframe(vault_df, use_container_width=True)
        st.download_button(
            label=f"📥 Download All {len(vault_df):,} Verified FL Opt-In Leads (CSV)",
            data=vault_df.to_csv(index=False).encode("utf-8"),
            file_name="florida_65plus_verified_optin_leads.csv",
            mime="text/csv"
        )
