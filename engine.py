import os
import re
import duckdb
import pandas as pd
from datetime import datetime

DATA_DIR = "data_cache"
OPTIN_VAULT = os.path.join(DATA_DIR, "florida_65plus_optin_vault.csv")
os.makedirs(DATA_DIR, exist_ok=True)

PHONE_REGEX = re.compile(r"(?:\+?1[-.\s]?)?\(?([2-9][0-9]{2})\)?[-.\s]?([2-9][0-9]{2})[-.\s]?([0-9]{4})")

def clean_phone(val: str) -> str:
    if not val:
        return ""
    digits = re.sub(r"\D", "", str(val))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return digits

def save_optin_record(record: dict) -> int:
    df_new = pd.DataFrame([record])
    if os.path.exists(OPTIN_VAULT):
        df_old = pd.read_csv(OPTIN_VAULT, dtype=str)
        df_all = pd.concat([df_old, df_new], ignore_index=True).drop_duplicates(subset=["phone_number", "email"])
    else:
        df_all = df_new
    df_all.to_csv(OPTIN_VAULT, index=False)
    return len(df_all)

def load_optin_vault() -> pd.DataFrame:
    if os.path.exists(OPTIN_VAULT):
        return pd.read_csv(OPTIN_VAULT, dtype=str).fillna("")
    return pd.DataFrame()

def process_florida_file(file_path: str, col_map: dict, min_age: int, max_age: int, city_filter: str, only_phone: bool, max_rows: int) -> pd.DataFrame:
    con = duckdb.connect()
    yr = datetime.now().year

    # Support either combined Full Name OR First + Last Name columns
    if col_map.get("last_name") and col_map["last_name"] != "(None)":
        name_expr = f"TRIM(COALESCE({col_map['first_name']}, '') || ' ' || COALESCE({col_map['last_name']}, ''))"
    else:
        name_expr = f"TRIM({col_map['first_name']})"

    dob_col = col_map["dob_or_age"]
    age_expr = (
        f"CASE "
        f"WHEN TRY_CAST({dob_col} AS INTEGER) BETWEEN 18 AND 120 THEN TRY_CAST({dob_col} AS INTEGER) "
        f"WHEN TRY_CAST(RIGHT(TRIM({dob_col}), 4) AS INTEGER) BETWEEN 1900 AND {yr} THEN ({yr} - TRY_CAST(RIGHT(TRIM({dob_col}), 4) AS INTEGER)) "
        f"WHEN TRY_CAST(LEFT(TRIM({dob_col}), 4) AS INTEGER) BETWEEN 1900 AND {yr} THEN ({yr} - TRY_CAST(LEFT(TRIM({dob_col}), 4) AS INTEGER)) "
        f"ELSE NULL END"
    )

    state_expr = "'FL'" if col_map["state"] == "(Force FL)" else f"UPPER(TRIM({col_map['state']}))"
    city_expr = "''" if col_map["city"] == "(None)" else f"TRIM({col_map['city']})"
    zip_expr = "''" if col_map["zip"] == "(None)" else f"TRIM({col_map['zip']})"
    addr_expr = "''" if col_map["address"] == "(None)" else f"TRIM({col_map['address']})"
    phone_expr = "''" if col_map["phone"] == "(None)" else f"TRIM({col_map['phone']})"
    email_expr = "''" if col_map["email"] == "(None)" else f"TRIM({col_map['email']})"

    ct_where = f"AND UPPER(city) LIKE '%{city_filter.strip().upper()}%'" if (city_filter.strip() and col_map["city"] != "(None)") else ""
    ph_where = "AND LENGTH(REGEXP_REPLACE(phone_number, '[^0-9]', '', 'g')) >= 10" if (only_phone and col_map["phone"] != "(None)") else ""

    sql = (
        f"SELECT DISTINCT * FROM ("
        f"SELECT {name_expr} AS full_name, {age_expr} AS age, {state_expr} AS state, "
        f"{city_expr} AS city, {zip_expr} AS zip_code, {addr_expr} AS street_address, "
        f"{phone_expr} AS phone_number, {email_expr} AS email, "
        f"'Medicare Eligible (65+)' AS coverage_eligibility "
        f"FROM read_csv_auto('{file_path}', ignore_errors=true, all_varchar=true)"
        f") WHERE state = 'FL' AND age BETWEEN {min_age} AND {max_age} {ct_where} {ph_where} LIMIT {max_rows}"
    )
    df = con.execute(sql).df()
    con.close()
    return df
