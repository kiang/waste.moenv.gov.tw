#!/usr/bin/env python3
"""
Crawl raw HTML pages from waste1.moenv.gov.tw permit system.
Saves raw HTML to raw/{stype}/list_p{page}.html and raw/{stype}/detail_{control_no}.html
"""

import requests
import re
import json
import time
import os
import sys
from bs4 import BeautifulSoup

BASE_URL = "https://waste1.moenv.gov.tw/Grant/GS-UC60/QryGrantData.aspx"

INSTITUTION_TYPES = {
    "R1": "清除機構",
    "R2": "處理同意設置",
    "R3": "處理機構",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Origin": "https://waste1.moenv.gov.tw",
    "Referer": BASE_URL,
}


def get_session():
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def extract_asp_fields(soup):
    fields = {}
    for name in ["__VIEWSTATE", "__VIEWSTATEGENERATOR", "__VIEWSTATEENCRYPTED",
                  "__EVENTVALIDATION", "__EVENTTARGET", "__EVENTARGUMENT"]:
        tag = soup.find("input", {"name": name})
        if tag:
            fields[name] = tag.get("value", "")
    return fields


def post_and_decode(session, data):
    resp = session.post(BASE_URL, data=data, timeout=60)
    resp.encoding = "big5"
    return resp.text


def save_html(raw_dir, filename, html):
    path = os.path.join(raw_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def get_list_records(soup):
    """Extract control numbers and postback info from a list page."""
    table = soup.find("table", id="dtgQryLevel1")
    if not table:
        return []

    records = []
    for row in table.find_all("tr")[1:]:
        cells = row.find_all("td")
        if not cells or len(cells) < 3:
            continue
        if cells[0].get("colspan"):
            continue

        first_link = cells[0].find("a")
        if not first_link:
            continue

        href = first_link.get("href", "")
        m = re.search(r"__doPostBack\('([^']+)','([^']*)'\)", href)
        if not m:
            continue

        cell_texts = [td.get_text(strip=True) for td in cells]
        control_no = cell_texts[2] if len(cell_texts) > 2 else None
        if not control_no:
            continue

        records.append({
            "control_no": control_no,
            "postback_target": m.group(1),
            "postback_arg": m.group(2),
        })

    return records


def get_page_links(soup):
    table = soup.find("table", id="dtgQryLevel1")
    if not table:
        return []

    pages = []
    for row in table.find_all("tr"):
        for link in row.find_all("a"):
            href = link.get("href", "")
            text = link.get_text(strip=True)
            if text == "..." or (text.isdigit() and int(text) > 1):
                m = re.search(r"__doPostBack\('([^']+)','([^']*)'\)", href)
                if m:
                    pages.append({
                        "page": text,
                        "target": m.group(1),
                        "arg": m.group(2),
                    })
    return pages


def crawl_type(stype, base_dir):
    label = INSTITUTION_TYPES[stype]
    raw_dir = os.path.join(base_dir, "raw", stype)
    os.makedirs(raw_dir, exist_ok=True)

    print(f"\n{'='*60}")
    print(f"Crawling {stype} ({label})")
    print(f"{'='*60}")

    session = get_session()

    # Get search page
    print("Loading search page...")
    resp = session.get(BASE_URL, timeout=30)
    resp.encoding = "big5"
    search_soup = BeautifulSoup(resp.text, "html.parser")

    # Submit search
    print(f"Submitting search for {stype}...")
    fields = extract_asp_fields(search_soup)
    data = {
        **fields,
        "Hid_PType": "Low",
        "Area": "0",
        "QrySType": stype,
        "dplGrade": "",
        "QrySNo": "",
        "QrySName": "",
        "HiddenField1": "",
        "txbAddr": "",
        "dplTreMethod": "",
        "QryWasteMidNo": "",
        "QryWasteMidName": "",
        "QryWasteNo": "",
        "QryWasteName": "",
        "ddlOverDate": "",
        "IssueStartDate": "",
        "IssueEndDate": "",
        "QryCar": "",
        "QryTec_Name": "",
        "QryTec_Per_No": "",
        "txbStoreAddr": "",
        "txbBoss": "",
        "txbTel": "",
        "txbOperatingAddr": "",
        "bntSubmit": "開始查詢",
        "txbIsUserView": "",
        "SortCmd": "",
    }
    list_html = post_and_decode(session, data)
    save_html(raw_dir, "list_p1.html", list_html)
    current_soup = BeautifulSoup(list_html, "html.parser")

    page_num = 1

    while True:
        records = get_list_records(current_soup)
        print(f"  Page {page_num}: {len(records)} records")

        for i, rec in enumerate(records):
            control_no = rec["control_no"]
            detail_file = f"detail_{control_no}.html"
            detail_path = os.path.join(raw_dir, detail_file)

            if os.path.exists(detail_path):
                print(f"    [{i+1}/{len(records)}] {control_no} cached, skip")
                # Still need to navigate: fetch detail then go back
                fields = extract_asp_fields(current_soup)
                detail_data = {
                    **fields,
                    "__EVENTTARGET": rec["postback_target"],
                    "__EVENTARGUMENT": rec["postback_arg"],
                    "Hid_PType": "Low",
                    "Area": "0",
                    "txbIsUserView": "",
                    "SortCmd": "",
                }
                detail_html = post_and_decode(session, detail_data)
                detail_soup = BeautifulSoup(detail_html, "html.parser")

                # Go back
                back_target = "lkbReturnA"
                for link in detail_soup.find_all("a"):
                    href = link.get("href", "")
                    m = re.search(r"__doPostBack\('(lkbReturnA|lnkGoBack)','([^']*)'\)", href)
                    if m:
                        back_target = m.group(1)
                        break

                fields = extract_asp_fields(detail_soup)
                back_data = {
                    **fields,
                    "__EVENTTARGET": back_target,
                    "__EVENTARGUMENT": "",
                    "Hid_PType": "Low",
                    "Area": "0",
                    "txbIsUserView": "",
                    "SortCmd": "",
                }
                back_html = post_and_decode(session, back_data)
                current_soup = BeautifulSoup(back_html, "html.parser")
                time.sleep(0.3)
                continue

            print(f"    [{i+1}/{len(records)}] Fetching {control_no}...", end=" ")
            sys.stdout.flush()

            try:
                fields = extract_asp_fields(current_soup)
                detail_data = {
                    **fields,
                    "__EVENTTARGET": rec["postback_target"],
                    "__EVENTARGUMENT": rec["postback_arg"],
                    "Hid_PType": "Low",
                    "Area": "0",
                    "txbIsUserView": "",
                    "SortCmd": "",
                }
                detail_html = post_and_decode(session, detail_data)
                save_html(raw_dir, detail_file, detail_html)
                detail_soup = BeautifulSoup(detail_html, "html.parser")

                # Go back to list
                back_target = "lkbReturnA"
                for link in detail_soup.find_all("a"):
                    href = link.get("href", "")
                    m = re.search(r"__doPostBack\('(lkbReturnA|lnkGoBack)','([^']*)'\)", href)
                    if m:
                        back_target = m.group(1)
                        break

                fields = extract_asp_fields(detail_soup)
                back_data = {
                    **fields,
                    "__EVENTTARGET": back_target,
                    "__EVENTARGUMENT": "",
                    "Hid_PType": "Low",
                    "Area": "0",
                    "txbIsUserView": "",
                    "SortCmd": "",
                }
                back_html = post_and_decode(session, back_data)
                current_soup = BeautifulSoup(back_html, "html.parser")
                print("OK")
            except Exception as e:
                print(f"ERROR: {e}")
                try:
                    session = get_session()
                    resp = session.get(BASE_URL, timeout=30)
                    resp.encoding = "big5"
                    search_soup = BeautifulSoup(resp.text, "html.parser")
                    fields = extract_asp_fields(search_soup)
                    submit_data = {
                        **fields,
                        "Hid_PType": "Low",
                        "Area": "0",
                        "QrySType": stype,
                        "dplGrade": "", "QrySNo": "", "QrySName": "",
                        "HiddenField1": "", "txbAddr": "", "dplTreMethod": "",
                        "QryWasteMidNo": "", "QryWasteMidName": "",
                        "QryWasteNo": "", "QryWasteName": "",
                        "ddlOverDate": "", "IssueStartDate": "", "IssueEndDate": "",
                        "QryCar": "", "QryTec_Name": "", "QryTec_Per_No": "",
                        "txbStoreAddr": "", "txbBoss": "", "txbTel": "",
                        "txbOperatingAddr": "", "bntSubmit": "開始查詢",
                        "txbIsUserView": "", "SortCmd": "",
                    }
                    list_html = post_and_decode(session, submit_data)
                    current_soup = BeautifulSoup(list_html, "html.parser")
                    # Navigate to current page
                    for p in range(2, page_num + 1):
                        page_links = get_page_links(current_soup)
                        target_link = next((pl for pl in page_links if pl["page"] == str(p)), None)
                        if not target_link:
                            target_link = next((pl for pl in page_links if pl["page"] == "..."), None)
                        if target_link:
                            fields = extract_asp_fields(current_soup)
                            nav_data = {
                                **fields,
                                "__EVENTTARGET": target_link["target"],
                                "__EVENTARGUMENT": target_link["arg"],
                                "Hid_PType": "Low", "Area": "0",
                                "txbIsUserView": "", "SortCmd": "",
                            }
                            nav_html = post_and_decode(session, nav_data)
                            current_soup = BeautifulSoup(nav_html, "html.parser")
                    print(f"    Recovered session, skipping {control_no}")
                except Exception as e2:
                    print(f"    Recovery failed: {e2}")

            time.sleep(0.5)

        # Navigate to next page
        page_links = get_page_links(current_soup)
        next_page = None
        for pl in page_links:
            if pl["page"] == str(page_num + 1):
                next_page = pl
                break
            elif pl["page"] == "...":
                next_page = pl
                break

        if not next_page:
            break

        page_num += 1
        print(f"  Navigating to page {page_num}...")
        fields = extract_asp_fields(current_soup)
        nav_data = {
            **fields,
            "__EVENTTARGET": next_page["target"],
            "__EVENTARGUMENT": next_page["arg"],
            "Hid_PType": "Low",
            "Area": "0",
            "txbIsUserView": "",
            "SortCmd": "",
        }
        list_html = post_and_decode(session, nav_data)
        save_html(raw_dir, f"list_p{page_num}.html", list_html)
        current_soup = BeautifulSoup(list_html, "html.parser")
        time.sleep(0.5)

    print(f"\nDone crawling {stype}. Raw pages in {raw_dir}/")


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    types_to_crawl = sys.argv[1:] if len(sys.argv) > 1 else ["R1", "R2", "R3"]

    for stype in types_to_crawl:
        if stype not in INSTITUTION_TYPES:
            print(f"Unknown type: {stype}. Valid: {list(INSTITUTION_TYPES.keys())}")
            continue
        crawl_type(stype, base_dir)

    print("\nAll done!")


if __name__ == "__main__":
    main()
