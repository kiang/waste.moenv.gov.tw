#!/usr/bin/env python3
"""
Crawler for https://waste1.moenv.gov.tw/Grant/GS-UC60/QryGrantData.aspx
Fetches all permit data for 3 institution types (R1, R2, R3) including detail pages.
Outputs JSON files per type.
"""

import requests
import re
import json
import time
import os
import sys
from bs4 import BeautifulSoup
from urllib.parse import urljoin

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


def get_search_page(session):
    resp = session.get(BASE_URL, timeout=30)
    resp.encoding = resp.apparent_encoding or "big5"
    return BeautifulSoup(resp.text, "html.parser")


def submit_search(session, soup, stype):
    fields = extract_asp_fields(soup)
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
    resp = session.post(BASE_URL, data=data, timeout=60)
    resp.encoding = resp.apparent_encoding or "big5"
    return BeautifulSoup(resp.text, "html.parser")


def parse_list_page(soup):
    table = soup.find("table", id="dtgQryLevel1")
    if not table:
        return [], None

    rows = table.find_all("tr")
    if len(rows) < 2:
        return [], None

    header_cells = [td.get_text(strip=True) for td in rows[0].find_all("td")]

    records = []
    for row in rows[1:]:
        cells = row.find_all("td")
        if not cells or len(cells) < 3:
            continue

        if cells[0].get("colspan"):
            continue

        first_link = cells[0].find("a")
        if not first_link:
            continue

        href = first_link.get("href", "")
        postback_match = re.search(r"__doPostBack\('([^']+)','([^']*)'\)", href)
        if not postback_match:
            continue

        cell_texts = [td.get_text(strip=True) for td in cells]
        record = {
            "postback_target": postback_match.group(1),
            "postback_arg": postback_match.group(2),
        }

        col_map_r1r2 = {
            1: "縣市別",
            2: "管制編號",
            3: "機構名稱",
            4: "級別",
            5: "電話",
            6: "總量_公噸_月",
            7: "流程狀態",
            8: "版本",
        }
        col_map_r3 = {
            1: "縣市別",
            2: "管制編號",
            3: "機構名稱",
            4: "級別",
            5: "電話",
            6: "總量_公噸_月",
            7: "處理費用",
            8: "允收標準",
            9: "流程狀態",
            10: "許可證下載",
        }

        col_map = col_map_r3 if len(cell_texts) > 10 else col_map_r1r2
        for idx, key in col_map.items():
            if idx < len(cell_texts):
                val = cell_texts[idx]
                if key in ("處理費用", "允收標準"):
                    link = cells[idx].find("a")
                    if link and link.get("href"):
                        val = link["href"]
                        if val.startswith("//"):
                            val = "https:" + val
                record[key] = val

        records.append(record)

    total_text = soup.get_text()
    total_match = re.search(r"總筆數：(\d+)", total_text)
    total_count = int(total_match.group(1)) if total_match else None

    return records, total_count


def get_page_links(soup):
    table = soup.find("table", id="dtgQryLevel1")
    if not table:
        return []

    rows = table.find_all("tr")
    pages = []
    for row in rows:
        links = row.find_all("a")
        for link in links:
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


def navigate_page(session, soup, target, arg=""):
    fields = extract_asp_fields(soup)
    data = {
        **fields,
        "__EVENTTARGET": target,
        "__EVENTARGUMENT": arg,
        "Hid_PType": "Low",
        "Area": "0",
        "txbIsUserView": "",
        "SortCmd": "",
    }
    resp = session.post(BASE_URL, data=data, timeout=60)
    resp.encoding = resp.apparent_encoding or "big5"
    return BeautifulSoup(resp.text, "html.parser")


def _get_span_text(soup, span_id):
    tag = soup.find("span", id=span_id)
    return tag.get_text(strip=True) if tag else ""


def _parse_checked_items(soup, span_ids):
    for sid in span_ids:
        span = soup.find("span", id=sid)
        if not span:
            continue
        text = span.get_text()
        items = []
        for i, ch in enumerate(text):
            if ch == "■":
                remaining = text[i+1:]
                m = re.match(r"([^■□]+)", remaining)
                if m:
                    items.append(m.group(1).strip())
        return items
    return []


def parse_detail_page(soup, stype):
    text = soup.get_text("\n", strip=True)
    detail = {}

    if stype == "R2":
        return parse_detail_page_r2(soup, text)

    patterns = {
        "許可證號": r"(\d{3}[^\n]{2,30}字第\d+號)",
        "機構名稱": r"機\s*構\s*名\s*稱\s*[：:]\s*(.+)",
        "機構地址": r"機\s*構\s*地\s*址\s*[：:]\s*(.+?)(?:\s*管制編號|\n)",
        "管制編號": r"管制編號\s*[：:]\s*(\S+)",
        "負責人姓名": r"負\s*責\s*人\s*姓\s*名\s*[：:]\s*(.+)",
        "發證日期": r"發\s*證\s*日\s*期\s*[：:]\s*(.+)",
        "營運紀錄存放地址": r"營\s*運\s*紀\s*錄\s*存\s*放\s*地\s*址\s*[：:]\s*(.+)",
    }

    if stype == "R1":
        patterns["清除機構級別"] = r"清除機構級別\s*[：:]\s*(\S+)"
    elif stype == "R3":
        patterns["處理機構級別"] = r"處理機構級別\s*[：:]\s*(\S+)"
        patterns["場廠地點"] = r"場\s*[（(]\s*廠\s*[）)]\s*地\s*點\s*[：:]\s*(.+)"

    for key, pattern in patterns.items():
        m = re.search(pattern, text)
        if m:
            detail[key] = m.group(1).strip()

    validity_m = re.search(
        r"自中華民國(\d+)年(\d+)月(\d+)日起\s*至中華民國(\d+)年(\d+)月(\d+)日止",
        text,
    )
    if validity_m:
        g = validity_m.groups()
        detail["有效期限_起"] = f"民國{g[0]}年{g[1]}月{g[2]}日"
        detail["有效期限_迄"] = f"民國{g[3]}年{g[4]}月{g[5]}日"

    items_label = "許可清除項目" if stype == "R1" else "許可處理項目"
    detail[items_label] = _parse_checked_items(
        soup, ["NewlabTradeItem", "labTradeItem"]
    )

    detail["應設置技術人員等級"] = _parse_checked_items(
        soup, ["labTechInfo"]
    )

    waste_tables = parse_waste_tables(soup, stype)
    detail["廢棄物明細"] = waste_tables

    total_m = re.search(r"許可總量：([\d,.]+)\(公噸/每月\)", text)
    if total_m:
        detail["許可總量_公噸_每月"] = total_m.group(1)

    storage_m = re.search(r"貯存場或轉運站(□有|■有)", text)
    detail["貯存場或轉運站"] = "有" if storage_m else "無"

    return detail


def parse_detail_page_r2(soup, text):
    detail = {}

    span_map = {
        "管制編號": "labSNo",
        "級別": "labGrade",
        "機構名稱": "labSName",
        "場廠名稱": "labFName",
        "機構負責人": "labBossName",
        "機構電話": "labTel",
        "機構地址": "labAddr",
        "廠場地址": "labFacAddr",
        "核可總量_公噸_月": "labTotalQty",
        "許可證號": "labGrantNo",
        "營運紀錄存放地址": "labOperatingAddr",
    }

    for key, sid in span_map.items():
        val = _get_span_text(soup, sid)
        if val:
            detail[key] = val

    validity = _get_span_text(soup, "labGrantDeadline")
    if validity:
        detail["有效期限"] = validity

    issue_date = _get_span_text(soup, "labAssignDT")
    if issue_date:
        detail["發文日期"] = issue_date

    waste_entries = []
    tables = soup.find_all("table")
    for table in tables:
        header_text = table.get_text()
        if "廢棄物中碼" not in header_text and "廢棄物名稱" not in header_text:
            continue

        rows = table.find_all("tr")
        headers = []
        for row in rows:
            ths = row.find_all("th")
            tds = row.find_all("td")
            cells = ths if ths else tds
            cell_texts = [c.get_text(strip=True) for c in cells]

            if any(h in cell_texts for h in ["廢棄物中碼", "廢棄物名稱", "歸屬類別"]):
                headers = cell_texts
                continue

            if headers and len(cell_texts) >= 3:
                entry = {}
                for hi, hv in enumerate(headers):
                    if hi < len(cell_texts):
                        entry[hv] = cell_texts[hi]
                if entry.get("廢棄物中碼") or entry.get("廢棄物名稱"):
                    waste_entries.append(entry)

    detail["廢棄物明細"] = waste_entries

    category_entries = []
    for table in tables:
        header_text = table.get_text()
        if "歸屬類別" not in header_text or "廢棄物中碼" in header_text:
            continue
        if "核可量" not in header_text:
            continue

        rows = table.find_all("tr")
        headers = []
        for row in rows:
            ths = row.find_all("th")
            tds = row.find_all("td")
            cells = ths if ths else tds
            cell_texts = [c.get_text(strip=True) for c in cells]

            if "核可量" in " ".join(cell_texts):
                headers = cell_texts
                continue

            if headers and len(cell_texts) >= 2:
                entry = {}
                for hi, hv in enumerate(headers):
                    if hi < len(cell_texts):
                        entry[hv] = cell_texts[hi]
                category_entries.append(entry)

    if category_entries:
        detail["許可類別"] = category_entries

    return detail


def parse_waste_tables(soup, stype):
    tables = soup.find_all("table")
    waste_entries = []

    waste_tables = []
    for table in tables:
        table_text = table.get_text()
        if "廢棄物" not in table_text:
            continue
        if "總類" not in table_text and "種類" not in table_text:
            continue
        if not table.find("table"):
            waste_tables.append(table)

    if not waste_tables:
        for table in tables:
            table_text = table.get_text()
            if ("廢棄物" in table_text and
                ("總類" in table_text or "種類" in table_text)):
                waste_tables.append(table)
                break

    for table in waste_tables:
        rows = table.find_all("tr")
        for row in rows:
            cells = row.find_all("td")
            if len(cells) < 4:
                continue

            cell_texts = [td.get_text(strip=True) for td in cells]

            if not cell_texts[0].isdigit():
                continue

            entry = {"項目": cell_texts[0]}

            if stype == "R1":
                code_idx, name_idx, qty_idx, vehicle_idx = None, None, None, None
                for ci, ct in enumerate(cell_texts[1:], 1):
                    if re.match(r"[A-Z]-\d{4}", ct):
                        code_idx = ci
                    elif "總量" in ct or re.match(r"[\d,.]+$", ct):
                        qty_idx = ci
                    elif re.match(r"[A-Z0-9]+-[A-Z0-9]+", ct) and code_idx is not None:
                        vehicle_idx = ci

                if code_idx is not None:
                    entry["代碼"] = cell_texts[code_idx]
                    if code_idx + 1 < len(cell_texts) and not re.match(r"[A-Z]-\d{4}", cell_texts[code_idx + 1]):
                        entry["名稱"] = cell_texts[code_idx + 1]

                if qty_idx is not None:
                    qty_m = re.search(r"([\d,.]+)", cell_texts[qty_idx])
                    if qty_m:
                        entry["許可量_公噸_每月"] = qty_m.group(1)

                vehicles = []
                for ci, ct in enumerate(cell_texts):
                    if ci > 0 and re.match(r"[A-Z0-9]{2,4}-[A-Z0-9]{2,6}$", ct):
                        vehicles.append(ct)
                if vehicles:
                    entry["清除車輛"] = ",".join(set(vehicles))

            elif stype in ("R2", "R3"):
                for ci, ct in enumerate(cell_texts[1:], 1):
                    if re.match(r"[A-Z]-\d{4}", ct):
                        entry["代碼"] = ct
                        if ci + 1 < len(cell_texts):
                            next_text = cell_texts[ci + 1]
                            if not re.match(r"[A-Z]-\d{4}", next_text) and "總量" not in next_text:
                                entry["名稱"] = next_text
                        break

                for ci, ct in enumerate(cell_texts):
                    if "總量" in ct:
                        qty_m = re.search(r"([\d,.]+)", ct)
                        if qty_m:
                            entry["許可量_公噸_每月"] = qty_m.group(1)
                        break

                treatment_keywords = ["處理", "掩埋", "焚化", "回收", "滅菌"]
                for ct in cell_texts:
                    if any(k in ct for k in treatment_keywords) and "許可" not in ct and len(ct) < 20:
                        entry["處理方式"] = ct
                        break

            waste_entries.append(entry)

    return waste_entries


def fetch_detail(session, soup, target, arg=""):
    fields = extract_asp_fields(soup)
    data = {
        **fields,
        "__EVENTTARGET": target,
        "__EVENTARGUMENT": arg,
        "Hid_PType": "Low",
        "Area": "0",
        "txbIsUserView": "",
        "SortCmd": "",
    }
    resp = session.post(BASE_URL, data=data, timeout=60)
    resp.encoding = resp.apparent_encoding or "big5"
    return BeautifulSoup(resp.text, "html.parser")


def go_back_to_list(session, soup):
    for link in soup.find_all("a"):
        href = link.get("href", "")
        m = re.search(r"__doPostBack\('(lkbReturnA|lnkGoBack)','([^']*)'\)", href)
        if m:
            return navigate_page(session, soup, m.group(1), m.group(2))

    return navigate_page(session, soup, "lkbReturnA", "")


def crawl_type(stype, output_dir):
    label = INSTITUTION_TYPES[stype]
    print(f"\n{'='*60}")
    print(f"Crawling {stype} ({label})")
    print(f"{'='*60}")

    session = get_session()

    print("Loading search page...")
    search_soup = get_search_page(session)

    print(f"Submitting search for {stype}...")
    list_soup = submit_search(session, search_soup, stype)

    all_records = []
    records, total_count = parse_list_page(list_soup)
    print(f"Total records: {total_count}")

    page_num = 1
    current_soup = list_soup

    while True:
        if page_num == 1:
            page_records = records
        else:
            page_records, _ = parse_list_page(current_soup)

        print(f"  Page {page_num}: {len(page_records)} records")

        for i, rec in enumerate(page_records):
            control_no = rec.get("管制編號", f"unknown_{i}")
            print(f"    [{i+1}/{len(page_records)}] Fetching detail for {control_no}...", end=" ")
            sys.stdout.flush()

            try:
                detail_soup = fetch_detail(
                    session, current_soup,
                    rec["postback_target"], rec["postback_arg"]
                )
                detail = parse_detail_page(detail_soup, stype)
                rec["detail"] = detail

                current_soup = go_back_to_list(session, detail_soup)
                print("OK")
            except Exception as e:
                print(f"ERROR: {e}")
                try:
                    session = get_session()
                    search_soup = get_search_page(session)
                    current_soup = submit_search(session, search_soup, stype)
                    for _ in range(page_num - 1):
                        page_links = get_page_links(current_soup)
                        target_link = None
                        for pl in page_links:
                            if pl["page"] == str(page_num):
                                target_link = pl
                                break
                        if target_link:
                            current_soup = navigate_page(
                                session, current_soup,
                                target_link["target"], target_link["arg"]
                            )
                    print(f"    Recovered session, skipping detail for {control_no}")
                except Exception as e2:
                    print(f"    Recovery failed: {e2}")

            del rec["postback_target"]
            del rec["postback_arg"]
            all_records.append(rec)

            time.sleep(0.5)

        page_links = get_page_links(current_soup)
        next_page = None
        for pl in page_links:
            if pl["page"] == str(page_num + 1):
                next_page = pl
                break
            elif pl["page"] == "..." and page_num < 50:
                next_page = pl
                break

        if not next_page:
            break

        page_num += 1
        print(f"  Navigating to page {page_num}...")
        current_soup = navigate_page(
            session, current_soup,
            next_page["target"], next_page["arg"]
        )
        time.sleep(0.5)

    output_file = os.path.join(output_dir, f"{stype}.json")
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump({
            "type": stype,
            "label": label,
            "total_count": total_count,
            "crawled_count": len(all_records),
            "records": all_records,
        }, f, ensure_ascii=False, indent=2)

    print(f"\nSaved {len(all_records)} records to {output_file}")
    return all_records


def main():
    output_dir = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(output_dir, exist_ok=True)

    types_to_crawl = sys.argv[1:] if len(sys.argv) > 1 else ["R1", "R2", "R3"]

    for stype in types_to_crawl:
        if stype not in INSTITUTION_TYPES:
            print(f"Unknown type: {stype}. Valid: {list(INSTITUTION_TYPES.keys())}")
            continue
        crawl_type(stype, output_dir)

    print("\nDone!")


if __name__ == "__main__":
    main()
