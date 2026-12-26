import re
import time
import requests
import pandas as pd
import duckdb
from bs4 import BeautifulSoup
from ddgs import DDGS
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, urljoin
from datetime import datetime

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_REGEX = re.compile(r"(?:\+?1[-.\s]?)?\(?([2-9][0-9]{2})\)?[-.\s]?([2-9][0-9]{2})[-.\s]?([0-9]{4})")

ROLE_KEYWORDS = [
    "Founder", "Co-Founder", "Owner", "CEO", "Chief Executive Officer",
    "President", "Managing Partner", "Principal", "Director"
]

def clean_phone(text: str) -> str:
    if not text:
        return ""
    m = PHONE_REGEX.search(str(text))
    if m:
        return f"({m.group(1)}) {m.group(2)}-{m.group(3)}"
    return ""

def extract_emails_from_text(text: str) -> list:
    if not text:
        return []
    found = EMAIL_REGEX.findall(text)
    clean = []
    for e in found:
        el = e.lower()
        if not any(el.endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js"]):
            if el not in clean:
                clean.append(el)
    return clean

def extract_person_name(title: str, snippet: str) -> tuple:
    """Extracts individual person name and job role from public profile/page titles."""
    role_found = "Business Owner / Executive"
    for r in ROLE_KEYWORDS:
        if re.search(rf"\b{re.escape(r)}\b", f"{title} {snippet}", re.IGNORECASE):
            role_found = r
            break

    # Pattern 1: "John Doe - Founder at Acme | LinkedIn"
    parts = re.split(r"\s[-|–—]\s", title)
    candidate = parts[0].strip()
    words = candidate.split()
    if 2 <= len(words) <= 4 and all(w[0].isupper() for w in words if w.isalpha()):
        # Exclude obvious company-only words
        bad_words = {"inc", "llc", "corp", "ltd", "group", "agency", "services", "solutions", "florida", "miami"}
        if not any(w.lower().strip(",.") in bad_words for w in words):
            return candidate, role_found

    return "", role_found

def crawl_website_for_contacts(url: str) -> dict:
    """Channel 2: Visits company site & /contact or /about pages to verify email and phone."""
    result = {"email": "", "phone": ""}
    if not url or not url.startswith("http"):
        return result
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    pages_to_check = [url]
    try:
        resp = requests.get(url, headers=headers, timeout=8)
        if resp.status_code == 200:
            html = resp.text
            emails = extract_emails_from_text(html)
            phone = clean_phone(html)
            if emails:
                result["email"] = emails[0]
            if phone:
                result["phone"] = phone

            if not result["email"] or not result["phone"]:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].lower()
                    if any(k in href for k in ["contact", "about", "team", "leadership"]):
                        full_sub = urljoin(url, a["href"])
                        if urlparse(full_sub).netloc == urlparse(url).netloc and full_sub not in pages_to_check:
                            pages_to_check.append(full_sub)
                            if len(pages_to_check) >= 3:
                                break

        for sub_url in pages_to_check[1:]:
            if result["email"] and result["phone"]:
                break
            r2 = requests.get(sub_url, headers=headers, timeout=6)
            if r2.status_code == 200:
                if not result["email"]:
                    em2 = extract_emails_from_text(r2.text)
                    if em2:
                        result["email"] = em2[0]
                if not result["phone"]:
                    ph2 = clean_phone(r2.text)
                    if ph2:
                        result["phone"] = ph2
    except Exception:
        pass
    return result

def run_multichannel_people_search(state: str, city: str, industry: str, target_count: int = 100) -> pd.DataFrame:
    """Combines multiple public search channels + live website contact crawling."""
    loc_str = f"{city} {state}".strip() if city.strip() else state.strip()
    ind_str = industry.strip() if industry.strip() else "Business"

    # Multi-channel search queries targeting individual founders, owners, and executives
    queries = [
        f'"{loc_str}" "{ind_str}" "Founder" OR "Owner" email "@"',
        f'"{loc_str}" "{ind_str}" "CEO" OR "President" contact phone',
        f'site:https://linkedin.com "{loc_str}" "{ind_str}" ("Founder" OR "Owner" OR "CEO")',
        f'"{loc_str}" "{ind_str}" "Managing Partner" OR "Principal" website',
    ]

    raw_hits = []
    seen_links = set()

    with DDGS() as ddgs:
        for q in queries:
            if len(raw_hits) >= target_count * 2:
                break
            try:
                for item in ddgs.text(q, region="us-en", max_results=40):
                    href = item.get("href", "")
                    if not href or href in seen_links:
                        continue
                    seen_links.add(href)
                    raw_hits.append(item)
            except Exception:
                time.sleep(1)

    records = []
    websites_to_crawl = []

    for idx, item in enumerate(raw_hits):
        title = item.get("title", "")
        body = item.get("body", "")
        href = item.get("href", "")
        combined = f"{title} {body}"

        person_name, role = extract_person_name(title, body)
        if not person_name:
            continue

        emails = extract_emails_from_text(combined)
        phone = clean_phone(combined)
        domain = urlparse(href).netloc.replace("www.", "")
        is_linkedin = "linkedin.com" in domain

        rec = {
            "full_name": person_name,
            "role_title": role,
            "state": state.upper(),
            "city": city.title() if city.strip() else "Statewide",
            "industry": ind_str,
            "email": emails[0] if emails else "",
            "phone_number": phone,
            "source_url": href,
            "channel": "Public Profile Index" if is_linkedin else "Company & Web Directory",
            "compliance_notice": "Public B2B/Executive Record - Verify DNC/CAN-SPAM Before Outreach"
        }
        records.append(rec)
        if not is_linkedin and (not rec["email"] or not rec["phone_number"]):
            websites_to_crawl.append((len(records) - 1, href))

        if len(records) >= target_count:
            break

    # Parallel Channel 2 Enrichment: crawl company websites for missing emails/phones
    if websites_to_crawl:
        with ThreadPoolExecutor(max_workers=10) as pool:
            future_map = {pool.submit(crawl_website_for_contacts, url): r_idx for r_idx, url in websites_to_crawl[:60]}
            for fut in as_completed(future_map):
                r_idx = future_map[fut]
                try:
                    enriched = fut.result()
                    if not records[r_idx]["email"] and enriched["email"]:
                        records[r_idx]["email"] = enriched["email"]
                    if not records[r_idx]["phone_number"] and enriched["phone"]:
                        records[r_idx]["phone_number"] = enriched["phone"]
                except Exception:
                    pass

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records).drop_duplicates(subset=["full_name", "source_url"]).head(target_count).reset_index(drop=True)
    return df
