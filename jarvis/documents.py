"""Document engine: Excel / CSV / PDF -> list of normalized records.

Supports .xlsx/.xlsm (openpyxl), legacy .xls (xlrd), .csv and .pdf.
Troyee Purchase/Sales Register and Payment/Receipt/Journal Voucher List
report exports (.xls/.xlsx/.csv) are detected and parsed by
jarvis.troyee_register; read_document_with_meta reports that source
format so callers can warn/guard against re-entering already-entered
data.

Scanned (image-only) PDFs have no text layer; those need OCR, which is a
future/optional feature. Unstructured PDF text can optionally be turned into
records with an LLM (see llm.extract_records_from_text); a deterministic
parser handles simple key-value blocks and pipe/space tables offline.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from .normalize import normalize_record


class DocumentError(Exception):
    pass


def _records_from_rows(rows: list[list[Any]]) -> list[dict[str, str]]:
    rows = [r for r in rows if any(str(c).strip() for c in r if c is not None)]
    if not rows:
        return []
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    headers = [h or f"column_{i + 1}" for i, h in enumerate(headers)]
    records = []
    for row in rows[1:]:
        padded = list(row) + [None] * (len(headers) - len(row))
        records.append(normalize_record(dict(zip(headers, padded))))
    return records


def read_excel(path: str | Path, all_sheets: bool = False) -> list[dict[str, str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise DocumentError("openpyxl is not installed: pip install openpyxl") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    sheets = workbook.worksheets if all_sheets else workbook.worksheets[:1]
    records: list[dict[str, str]] = []
    for sheet in sheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        sheet_records = _records_from_rows(rows)
        if all_sheets and len(workbook.worksheets) > 1:
            for record in sheet_records:
                record["_sheet"] = sheet.title
        records.extend(sheet_records)
    workbook.close()
    return records


def read_csv(path: str | Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return []
        return [normalize_record(dict(row)) for row in reader if any(row.values())]


def extract_pdf_text(path: str | Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise DocumentError("pypdf is not installed: pip install pypdf") from exc

    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "") for page in reader.pages]
    return "\n".join(pages).strip()


_KV_RE = re.compile(r"^([^:：]{1,60})[:：]\s*(.+)$")


def parse_text_records(text: str) -> list[dict[str, str]]:
    """Deterministic parser for simple PDF text.

    Handles, in order:
    1. Pipe tables:  ``Name | Phone`` header + ``Rahim | 017...`` rows
    2. Key-value blocks separated by blank lines, or a repeated key
       starting a new record: ``Name: Rahim`` / ``Phone: 017...``
    Returns [] if neither structure is found (caller may try LLM extraction).
    """
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    # 1) Pipe table
    if "|" in lines[0] and len(lines) > 1:
        headers = [h.strip() for h in lines[0].split("|")]
        records = []
        for line in lines[1:]:
            if "|" not in line:
                continue
            cells = [c.strip() for c in line.split("|")]
            cells += [""] * (len(headers) - len(cells))
            records.append(normalize_record(dict(zip(headers, cells))))
        if records:
            return records

    # 2) Key-value blocks
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                records.append(normalize_record(current))
                current = {}
            continue
        match = _KV_RE.match(line)
        if not match:
            continue
        key, value = match.group(1).strip(), match.group(2).strip()
        if key in current:  # repeated key => new record begins
            records.append(normalize_record(current))
            current = {}
        current[key] = value
    if current:
        records.append(normalize_record(current))
    return records


def read_pdf(path: str | Path) -> list[dict[str, str]]:
    text = extract_pdf_text(path)
    if not text:
        raise DocumentError(
            "No text found in this PDF. It is probably a scanned/image PDF; "
            "OCR support is a future optional feature."
        )
    records = parse_text_records(text)
    if records:
        return records
    # Unstructured text: return it as a single record so the user can see it
    # in preview and re-run with --ai-extract for LLM structuring.
    return [{"text": text}]


def read_xls(path: str | Path) -> list[dict[str, str]]:
    """Legacy .xls (first sheet) as header-row records via xlrd."""
    from .troyee_register import RegisterError, read_xls_rows

    try:
        rows = read_xls_rows(path)
    except RegisterError as exc:
        raise DocumentError(str(exc)) from exc
    return _records_from_rows(rows)


def read_document_with_meta(
    path: str | Path, all_sheets: bool = False
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Records + source metadata.

    Troyee Purchase/Sales Register and Payment/Receipt/Journal Voucher List
    exports are auto-detected (any spreadsheet format, title/header
    decides): records are the normalized lines and meta carries
    source_format, register_kind ('purchase'/'sales'/'payment'/
    'receipt'), the re-entry warning, and a summary (counts,
    computed vs report grand total).
    """
    path = Path(path)
    if not path.exists():
        raise DocumentError(f"File not found: {path}")
    suffix = path.suffix.lower()
    if suffix in {".xls", ".xlsx", ".xlsm", ".csv"} and not all_sheets:
        from .troyee_register import RegisterError, detect_register

        try:
            register = detect_register(path)
        except RegisterError as exc:
            raise DocumentError(str(exc)) from exc
        if register is not None:
            meta = {
                "source_format": register["format"],
                "register_kind": register.get("register_kind", "purchase"),
                "is_register": True,
                "warning": register["warning"],
                "register_summary": {
                    "total_invoices": register["total_invoices"],
                    "total_vouchers": register.get("total_vouchers"),
                    "total_lines": register["total_lines"],
                    "grand_total_computed":
                        register["grand_total_computed"],
                    "report_grand_total": register["report_grand_total"],
                    "warnings": register["warnings"],
                },
            }
            return register["records"], meta
    if suffix in {".xlsx", ".xlsm"}:
        return read_excel(path, all_sheets=all_sheets), {}
    if suffix == ".xls":
        return read_xls(path), {}
    if suffix == ".csv":
        return read_csv(path), {}
    if suffix == ".pdf":
        return read_pdf(path), {}
    raise DocumentError(
        f"Unsupported file type '{suffix}'. "
        "Supported: .xlsx, .xls, .csv, .pdf"
    )


def read_document(
    path: str | Path, all_sheets: bool = False
) -> list[dict[str, str]]:
    records, _meta = read_document_with_meta(path, all_sheets=all_sheets)
    return records
