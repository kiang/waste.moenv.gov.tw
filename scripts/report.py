#!/usr/bin/env python3
"""
Generate a report for a specific waste code.
Usage: python3 scripts/report.py D-1801 [D-0104 ...]

Output: reports/{code}.json with city-based totals of permitted capacities.
"""

import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
REPORTS_DIR = os.path.join(BASE_DIR, "reports")

TYPES = {
    "R1": "清除機構",
    "R2": "處理同意設置",
    "R3": "處理機構",
}


def load_all_records():
    all_data = {}
    for stype in TYPES:
        type_dir = os.path.join(DATA_DIR, stype)
        if not os.path.isdir(type_dir):
            continue
        for fname in os.listdir(type_dir):
            if not fname.endswith(".json"):
                continue
            with open(os.path.join(type_dir, fname), "r", encoding="utf-8") as f:
                records = json.load(f)
            for r in records:
                r["_type"] = stype
            all_data.setdefault(stype, []).extend(records)
    return all_data


def find_matching_facilities(all_data, code):
    results = []

    for stype, records in all_data.items():
        for r in records:
            detail = r.get("detail", {})
            waste_list = detail.get("廢棄物明細", [])
            county = r.get("縣市別", "其他")

            if stype == "R2":
                for w in waste_list:
                    waste_code = w.get("廢棄物中碼", "")
                    if waste_code == code or code.startswith(waste_code):
                        results.append({
                            "type": stype,
                            "county": county,
                            "control_no": r.get("管制編號", ""),
                            "name": detail.get("機構名稱", r.get("機構名稱", "")),
                            "capacity": None,
                        })
                        break
            else:
                for item in waste_list:
                    codes = item.get("廢棄物", [])
                    matched = any(c.get("代碼") == code for c in codes)
                    if matched:
                        qty = item.get("許可量_公噸_每月", "")
                        try:
                            capacity = float(qty.replace(",", "")) if qty else None
                        except ValueError:
                            capacity = None
                        results.append({
                            "type": stype,
                            "county": county,
                            "control_no": r.get("管制編號", ""),
                            "name": detail.get("機構名稱", r.get("機構名稱", "")),
                            "capacity": capacity,
                        })
                        break

    return results


def generate_report(code, all_data):
    matches = find_matching_facilities(all_data, code)

    by_city = {}
    for m in matches:
        county = m["county"]
        if county not in by_city:
            by_city[county] = {
                "county": county,
                "facilities": [],
                "total_capacity": 0,
                "count": 0,
            }
        by_city[county]["facilities"].append({
            "type": m["type"],
            "type_label": TYPES[m["type"]],
            "control_no": m["control_no"],
            "name": m["name"],
            "capacity": m["capacity"],
        })
        by_city[county]["count"] += 1
        if m["capacity"] is not None:
            by_city[county]["total_capacity"] += m["capacity"]

    cities = sorted(by_city.values(), key=lambda c: -c["total_capacity"])

    total_capacity = sum(c["total_capacity"] for c in cities)
    total_count = sum(c["count"] for c in cities)

    waste_name = ""
    for m in matches:
        for stype, records in all_data.items():
            for r in records:
                if r.get("管制編號") != m["control_no"]:
                    continue
                for item in r.get("detail", {}).get("廢棄物明細", []):
                    for c in item.get("廢棄物", []):
                        if c.get("代碼") == code:
                            waste_name = c.get("名稱", "")
                            break
                    if waste_name:
                        break
                if waste_name:
                    break
            if waste_name:
                break
        if waste_name:
            break

    report = {
        "code": code,
        "name": waste_name,
        "total_facilities": total_count,
        "total_capacity": total_capacity,
        "cities": cities,
    }

    return report


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/report.py D-1801 [D-0104 ...]")
        sys.exit(1)

    codes = sys.argv[1:]
    os.makedirs(REPORTS_DIR, exist_ok=True)

    print("Loading data...")
    all_data = load_all_records()
    for stype, records in all_data.items():
        print(f"  {stype}: {len(records)} records")

    for code in codes:
        print(f"\nGenerating report for {code}...")
        report = generate_report(code, all_data)

        output_file = os.path.join(REPORTS_DIR, f"{code}.json")
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

        print(f"  {report['name']} ({code})")
        print(f"  Total: {report['total_facilities']} facilities, {report['total_capacity']:.3f} tonnes/month")
        for city in report["cities"][:5]:
            print(f"    {city['county']}: {city['count']} facilities, {city['total_capacity']:.3f} t/m")
        if len(report["cities"]) > 5:
            print(f"    ... +{len(report['cities']) - 5} more cities")
        print(f"  Saved to {output_file}")

    print("\nDone!")


if __name__ == "__main__":
    main()
