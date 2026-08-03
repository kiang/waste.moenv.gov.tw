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
    resp.encoding = "cp950"
    return resp.text


def save_html(raw_dir, filename, html):
    path = os.path.join(raw_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def _go_back(session, detail_soup):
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
    return BeautifulSoup(back_html, "html.parser")


def _submit_search(session, stype):
    resp = session.get(BASE_URL, timeout=30)
    resp.encoding = "cp950"
    search_soup = BeautifulSoup(resp.text, "html.parser")
    fields = extract_asp_fields(search_soup)
    data = {
        **fields,
        "Hid_PType": "Low", "Area": "0", "QrySType": stype,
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
    list_html = post_and_decode(session, data)
    return BeautifulSoup(list_html, "html.parser")


def _do_postback(session, soup, target, arg):
    fields = extract_asp_fields(soup)
    nav_data = {
        **fields,
        "__EVENTTARGET": target,
        "__EVENTARGUMENT": arg,
        "Hid_PType": "Low", "Area": "0",
        "txbIsUserView": "", "SortCmd": "",
    }
    nav_html = post_and_decode(session, nav_data)
    return BeautifulSoup(nav_html, "html.parser")


def _click_next_page(session, current_soup):
    """Click the next page link (the one right after the current page span)."""
    table = current_soup.find("table", id="dtgQryLevel1")
    if not table:
        return None

    for row in table.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) != 1 or not cells[0].get("colspan"):
            continue

        pag_cell = cells[0]
        children = list(pag_cell.children)
        found_current = False
        dots_link = None
        for child in children:
            if found_current and child.name == "a":
                link_text = child.get_text(strip=True)
                if link_text == "...":
                    dots_link = child
                    continue
                href = child.get("href", "")
                m = re.search(r"__doPostBack\('([^']+)','([^']*)'\)", href)
                if m:
                    return _do_postback(session, current_soup, m.group(1), m.group(2))
                return None
            if child.name == "span":
                found_current = True

        # Current span was the last numbered slot; click "..." to load
        # the next slot group, then click its first numbered link
        if dots_link:
            href = dots_link.get("href", "")
            m = re.search(r"__doPostBack\('([^']+)','([^']*)'\)", href)
            if m:
                next_group = _do_postback(session, current_soup, m.group(1), m.group(2))
                if next_group:
                    return _click_next_page(session, next_group)
        break

    return None


def _navigate_to_page(session, current_soup, target_page):
    """Navigate from page 1 to target_page by clicking next page repeatedly."""
    for p in range(2, target_page + 1):
        current_soup = _click_next_page(session, current_soup)
        if not current_soup:
            return None
    return current_soup


def _recover(session, stype, page_num):
    """Re-establish session and navigate back to the given page."""
    try:
        session = get_session()
        current_soup = _submit_search(session, stype)
        if page_num > 1:
            current_soup = _navigate_to_page(session, current_soup, page_num)
        return session, current_soup
    except Exception as e:
        print(f"    Recovery error: {e}")
        return session, None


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

    # Scan ALL cached list pages to find the first page needing work
    list_files = sorted(
        [f for f in os.listdir(raw_dir) if f.startswith("list_p") and f.endswith(".html")],
        key=lambda f: int(f.replace("list_p", "").replace(".html", ""))
    )

    start_page = 1
    last_complete = 0
    for lf in list_files:
        p = int(lf.replace("list_p", "").replace(".html", ""))
        with open(os.path.join(raw_dir, lf), "r", encoding="utf-8") as f:
            cached_soup = BeautifulSoup(f.read(), "html.parser")
        cached_records = get_list_records(cached_soup)
        if not cached_records:
            continue
        all_cached = all(
            os.path.exists(os.path.join(raw_dir, f"detail_{r['control_no']}.html"))
            for r in cached_records
        )
        if all_cached:
            last_complete = max(last_complete, p)
        else:
            start_page = p
            break
    else:
        if last_complete > 0:
            start_page = last_complete + 1

    session = get_session()

    print(f"Submitting search for {stype}...")
    current_soup = _submit_search(session, stype)
    save_html(raw_dir, "list_p1.html", str(current_soup))

    if start_page > 1:
        print(f"  Pages 1-{start_page - 1} fully cached, jumping to page {start_page}...")
        current_soup = _navigate_to_page(session, current_soup, start_page)
        if not current_soup:
            print("  All pages done!")
            return

    page_num = start_page

    while True:
        records = get_list_records(current_soup)
        print(f"  Page {page_num}: {len(records)} records")

        # Check if all records on this page are cached
        missing = [r for r in records
                   if not os.path.exists(os.path.join(raw_dir, f"detail_{r['control_no']}.html"))]

        if not missing:
            print(f"    All {len(records)} cached, skip page")
        else:
            print(f"    {len(records) - len(missing)} cached, {len(missing)} to fetch")

            for i, rec in enumerate(records):
                control_no = rec["control_no"]
                detail_file = f"detail_{control_no}.html"
                detail_path = os.path.join(raw_dir, detail_file)

                if os.path.exists(detail_path):
                    # Must still navigate to keep ASP.NET state in sync
                    fields = extract_asp_fields(current_soup)
                    detail_data = {
                        **fields,
                        "__EVENTTARGET": rec["postback_target"],
                        "__EVENTARGUMENT": rec["postback_arg"],
                        "Hid_PType": "Low", "Area": "0",
                        "txbIsUserView": "", "SortCmd": "",
                    }
                    detail_html = post_and_decode(session, detail_data)
                    detail_soup = BeautifulSoup(detail_html, "html.parser")
                    current_soup = _go_back(session, detail_soup)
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
                        "Hid_PType": "Low", "Area": "0",
                        "txbIsUserView": "", "SortCmd": "",
                    }
                    detail_html = post_and_decode(session, detail_data)
                    save_html(raw_dir, detail_file, detail_html)
                    detail_soup = BeautifulSoup(detail_html, "html.parser")
                    current_soup = _go_back(session, detail_soup)
                    print("OK")
                except Exception as e:
                    print(f"ERROR: {e}")
                    session, current_soup = _recover(session, stype, page_num)
                    if current_soup:
                        print(f"    Recovered, skipping {control_no}")
                    else:
                        print(f"    Recovery failed, aborting")
                        return

                time.sleep(0.5)

        # Stop if this page had fewer than 25 records (last page)
        if len(records) < 25:
            break

        # Scan ahead: find the next page that needs work
        # Look through cached list files; skip pages where all details exist.
        # A missing list file means we need to fetch that page.
        next_page = page_num + 1
        skipped = 0
        max_page = max(
            (int(f.replace("list_p", "").replace(".html", ""))
             for f in os.listdir(raw_dir)
             if f.startswith("list_p") and f.endswith(".html")),
            default=page_num
        )

        while next_page <= max_page:
            lf = os.path.join(raw_dir, f"list_p{next_page}.html")
            if not os.path.exists(lf):
                break
            with open(lf, "r", encoding="utf-8") as f:
                cached_soup = BeautifulSoup(f.read(), "html.parser")
            cached_records = get_list_records(cached_soup)
            if not cached_records:
                break
            all_cached = all(
                os.path.exists(os.path.join(raw_dir, f"detail_{r['control_no']}.html"))
                for r in cached_records
            )
            if not all_cached:
                break
            skipped += 1
            next_page += 1

        # If we scanned past max_page, everything is done
        if next_page > max_page and skipped > 0:
            lf_last = os.path.join(raw_dir, f"list_p{max_page}.html")
            if os.path.exists(lf_last):
                with open(lf_last, "r", encoding="utf-8") as f:
                    last_soup = BeautifulSoup(f.read(), "html.parser")
                last_records = get_list_records(last_soup)
                if last_records and len(last_records) < 25:
                    print(f"  Pages {page_num + 1}-{max_page} fully cached, all done!")
                    break

        if skipped > 0:
            print(f"  Pages {page_num + 1}-{page_num + skipped} fully cached, jumping to page {next_page}...")
            session = get_session()
            current_soup = _submit_search(session, stype)
            current_soup = _navigate_to_page(session, current_soup, next_page)
            if not current_soup:
                break
            page_num = next_page
        else:
            next_soup = _click_next_page(session, current_soup)
            if not next_soup:
                break
            page_num += 1
            current_soup = next_soup

        save_html(raw_dir, f"list_p{page_num}.html", str(current_soup))
        time.sleep(0.5)

    print(f"\nDone crawling {stype}. Raw pages in {raw_dir}/")


def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    types_to_crawl = sys.argv[1:] if len(sys.argv) > 1 else ["R1", "R2", "R3"]

    for stype in types_to_crawl:
        if stype not in INSTITUTION_TYPES:
            print(f"Unknown type: {stype}. Valid: {list(INSTITUTION_TYPES.keys())}")
            continue
        crawl_type(stype, base_dir)

    print("\nAll done!")


if __name__ == "__main__":
    main()
