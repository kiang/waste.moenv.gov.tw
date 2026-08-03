#!/usr/bin/env python3
"""
Parse cached raw HTML pages into JSON.
Reads from raw/{stype}/ and outputs {stype}.json
"""

import re
import json
import os
import sys
from bs4 import BeautifulSoup

INSTITUTION_TYPES = {
    "R1": "清除機構",
    "R2": "處理同意設置",
    "R3": "處理機構",
}


def load_html(path):
    with open(path, "r", encoding="utf-8") as f:
        return BeautifulSoup(f.read(), "html.parser")


def _get_span_text(soup, span_id):
    tag = soup.find("span", id=span_id)
    return tag.get_text(strip=True) if tag else ""


def _extract_checked(text):
    """Extract checked items from text containing ■ and □ markers."""
    items = []
    for i, ch in enumerate(text):
        if ch == "■":
            remaining = text[i+1:]
            m = re.match(r"([^■□]+)", remaining)
            if m:
                items.append(m.group(1).strip())
    return items


def _parse_checked_items(soup, span_ids):
    for sid in span_ids:
        span = soup.find("span", id=sid)
        if not span:
            continue
        return _extract_checked(span.get_text())
    return []


def _parse_checked_by_label(soup, label):
    """Find checked items by looking for a label like '許可清除項目' in the page."""
    for td in soup.find_all("td"):
        td_text = td.get_text(strip=True)
        if label in td_text and "■" not in td_text and "□" not in td_text:
            next_td = td.find_next_sibling("td")
            while next_td:
                sibling_text = next_td.get_text()
                if "■" in sibling_text or "□" in sibling_text:
                    return _extract_checked(sibling_text)
                next_td = next_td.find_next_sibling("td")
            parent_tr = td.find_parent("tr")
            if parent_tr:
                for sibling_td in parent_tr.find_all("td"):
                    sibling_text = sibling_td.get_text()
                    if "■" in sibling_text or "□" in sibling_text:
                        return _extract_checked(sibling_text)
    return []


def parse_list_page(soup, stype):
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

        cell_texts = [td.get_text(strip=True) for td in cells]

        if stype == "R3" and len(cell_texts) >= 10:
            record = {
                "縣市別": cell_texts[1],
                "管制編號": cell_texts[2],
                "機構名稱": cell_texts[3],
                "級別": cell_texts[4],
                "電話": cell_texts[5],
                "總量_公噸_月": cell_texts[6],
            }
            cost_link = cells[7].find("a") if len(cells) > 7 else None
            if cost_link and cost_link.get("href"):
                href = cost_link["href"]
                record["處理費用"] = ("https:" + href) if href.startswith("//") else href
            accept_link = cells[8].find("a") if len(cells) > 8 else None
            if accept_link and accept_link.get("href"):
                href = accept_link["href"]
                record["允收標準"] = ("https:" + href) if href.startswith("//") else href
        else:
            record = {
                "縣市別": cell_texts[1] if len(cell_texts) > 1 else "",
                "管制編號": cell_texts[2] if len(cell_texts) > 2 else "",
                "機構名稱": cell_texts[3] if len(cell_texts) > 3 else "",
                "級別": cell_texts[4] if len(cell_texts) > 4 else "",
                "電話": cell_texts[5] if len(cell_texts) > 5 else "",
                "總量_公噸_月": cell_texts[6] if len(cell_texts) > 6 else "",
                "流程狀態": cell_texts[7] if len(cell_texts) > 7 else "",
                "版本": cell_texts[8] if len(cell_texts) > 8 else "",
            }

        records.append(record)

    return records


def parse_detail_r1r3(soup, stype):
    text = soup.get_text("\n", strip=True)
    detail = {}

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
    items = _parse_checked_items(soup, ["NewlabTradeItem", "labTradeItem"])
    if not items:
        items = _parse_checked_by_label(soup, items_label)
    detail[items_label] = items

    tech = _parse_checked_items(soup, ["labTechInfo"])
    if not tech:
        tech = _parse_checked_by_label(soup, "應設置技術人員等級")
    detail["應設置技術人員等級"] = tech

    detail["廢棄物明細"] = parse_waste_tables(soup, stype)

    total_m = re.search(r"許可總量：([\d,.]+)\(公噸/每月\)", text)
    if total_m:
        detail["許可總量_公噸_每月"] = total_m.group(1)

    storage_m = re.search(r"貯存場或轉運站(□有|■有)", text)
    detail["貯存場或轉運站"] = "有" if storage_m else "無"

    return detail


def parse_detail_r2(soup):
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

    # Waste table
    waste_entries = []
    for table in soup.find_all("table"):
        header_text = table.get_text()
        if "廢棄物中碼" not in header_text and "廢棄物名稱" not in header_text:
            continue

        headers = []
        for row in table.find_all("tr"):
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

    # Category table
    category_entries = []
    for table in soup.find_all("table"):
        header_text = table.get_text()
        if "歸屬類別" not in header_text or "廢棄物中碼" in header_text:
            continue
        if "核可量" not in header_text:
            continue

        headers = []
        for row in table.find_all("tr"):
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
    waste_entries = []

    waste_tables = []
    for table in soup.find_all("table"):
        table_text = table.get_text()
        if "廢棄物" not in table_text:
            continue
        if "總類" not in table_text and "種類" not in table_text:
            continue
        if not table.find("table"):
            waste_tables.append(table)

    if not waste_tables:
        for table in soup.find_all("table"):
            table_text = table.get_text()
            if ("廢棄物" in table_text and
                ("總類" in table_text or "種類" in table_text)):
                waste_tables.append(table)
                break

    for table in waste_tables:
        for row in table.find_all("tr"):
            cells = row.find_all("td")
            if len(cells) < 4:
                continue

            cell_texts = [td.get_text(strip=True) for td in cells]
            if not cell_texts[0].isdigit():
                continue

            entry = {"項目": cell_texts[0]}

            if stype == "R1":
                for ci, ct in enumerate(cell_texts[1:], 1):
                    if re.match(r"[A-Z]-\d{4}", ct):
                        entry["代碼"] = ct
                        if ci + 1 < len(cell_texts) and not re.match(r"[A-Z]-\d{4}", cell_texts[ci + 1]):
                            entry["名稱"] = cell_texts[ci + 1]
                        break

                for ct in cell_texts:
                    if "總量" in ct:
                        qty_m = re.search(r"([\d,.]+)", ct)
                        if qty_m:
                            entry["許可量_公噸_每月"] = qty_m.group(1)
                        break

                vehicles = []
                for ct in cell_texts[1:]:
                    if re.match(r"[A-Z0-9]{2,4}-[A-Z0-9]{2,6}$", ct):
                        vehicles.append(ct)
                if vehicles:
                    entry["清除車輛"] = ",".join(set(vehicles))

            elif stype == "R3":
                for ci, ct in enumerate(cell_texts[1:], 1):
                    if re.match(r"[A-Z]-\d{4}", ct):
                        entry["代碼"] = ct
                        if ci + 1 < len(cell_texts):
                            next_text = cell_texts[ci + 1]
                            if not re.match(r"[A-Z]-\d{4}", next_text) and "總量" not in next_text:
                                entry["名稱"] = next_text
                        break

                for ct in cell_texts:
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


def parse_type(stype, base_dir):
    label = INSTITUTION_TYPES[stype]
    raw_dir = os.path.join(base_dir, "raw", stype)

    if not os.path.isdir(raw_dir):
        print(f"No raw data for {stype} at {raw_dir}")
        return

    print(f"\n{'='*60}")
    print(f"Parsing {stype} ({label})")
    print(f"{'='*60}")

    # Parse all list pages to get record order
    all_records = []
    page_num = 1
    while True:
        list_file = os.path.join(raw_dir, f"list_p{page_num}.html")
        if not os.path.exists(list_file):
            break

        soup = load_html(list_file)
        records = parse_list_page(soup, stype)
        print(f"  List page {page_num}: {len(records)} records")
        all_records.extend(records)
        page_num += 1

    print(f"  Total list records: {len(all_records)}")

    # Parse detail pages
    parsed = 0
    missing = 0
    for rec in all_records:
        control_no = rec.get("管制編號", "")
        detail_file = os.path.join(raw_dir, f"detail_{control_no}.html")

        if not os.path.exists(detail_file):
            missing += 1
            continue

        soup = load_html(detail_file)
        if stype == "R2":
            rec["detail"] = parse_detail_r2(soup)
        else:
            rec["detail"] = parse_detail_r1r3(soup, stype)
        parsed += 1

    print(f"  Parsed: {parsed}, Missing: {missing}")

    output_file = os.path.join(base_dir, f"{stype}.json")
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump({
            "type": stype,
            "label": label,
            "crawled_count": len(all_records),
            "parsed_count": parsed,
            "records": all_records,
        }, f, ensure_ascii=False, indent=2)

    print(f"  Saved to {output_file}")


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    types_to_parse = sys.argv[1:] if len(sys.argv) > 1 else ["R1", "R2", "R3"]

    for stype in types_to_parse:
        if stype not in INSTITUTION_TYPES:
            print(f"Unknown type: {stype}. Valid: {list(INSTITUTION_TYPES.keys())}")
            continue
        parse_type(stype, base_dir)

    print("\nDone!")


if __name__ == "__main__":
    main()
