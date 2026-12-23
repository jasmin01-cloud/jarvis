"""Sample data generator for first-time checking and training."""
from __future__ import annotations

import csv
from pathlib import Path

SAMPLE_RECORDS = [
    {"Customer Name": "Rahim Uddin", "Mobile": "01712345678",
     "Email": "rahim@example.com", "Address": "Dhaka", "Amount": "১,২৫০", "Date": "23/12/2026"},
    {"Customer Name": "Fatema Begum", "Mobile": "01898765432",
     "Email": "fatema@example.com", "Address": "Chattogram", "Amount": "2,500", "Date": "24/12/2026"},
    {"Customer Name": "Karim Hossain", "Mobile": "01911223344",
     "Email": "karim@example.com", "Address": "Khulna", "Amount": "750", "Date": "25/12/2026"},
]

SAMPLE_MAPPING = {
    "Customer Name": "name",
    "Mobile": "phone",
    "Email": "email",
    "Address": "address",
    "Amount": "amount",
    "Date": "date",
}


def make_samples(out_dir: str | Path) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = list(SAMPLE_RECORDS[0].keys())

    csv_path = out_dir / "sample.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(SAMPLE_RECORDS)

    xlsx_path = out_dir / "sample.xlsx"
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Customers"
    sheet.append(fields)
    for record in SAMPLE_RECORDS:
        sheet.append([record[f] for f in fields])
    workbook.save(xlsx_path)
    return {"csv": csv_path, "xlsx": xlsx_path}
