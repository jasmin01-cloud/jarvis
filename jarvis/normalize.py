"""Safe normalization + validation helpers (Bengali digits, dates, numbers)."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Any, Iterable

_BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y", "%Y-%m-%d")
_NUMBER_RE = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$|^-?\d+\.\d+$|^-?\d+$")


def normalize_value(value: Any) -> str:
    """Return a clean string. Only transformations that are safe/unambiguous."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))

    text = str(value).translate(_BENGALI_DIGITS)
    text = re.sub(r"\s+", " ", text).strip()

    # Dates: dd/mm/yyyy etc. -> ISO yyyy-mm-dd (only if it really parses)
    for fmt in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.date().isoformat()

    # Numbers with thousand separators: 1,250.50 -> 1250.50 ; 1250.0 -> 1250
    if _NUMBER_RE.match(text):
        cleaned = text.replace(",", "")
        if "." in cleaned:
            number = float(cleaned)
            return str(int(number)) if number.is_integer() else str(number)
        return cleaned
    return text


def normalize_record(record: dict[str, Any]) -> dict[str, str]:
    return {
        re.sub(r"\s+", " ", str(k)).strip(): normalize_value(v)
        for k, v in record.items()
        if str(k).strip()
    }


def record_hash(record: dict[str, Any]) -> str:
    """Stable hash used for duplicate detection and checkpoint/resume."""
    payload = json.dumps(
        normalize_record(record), ensure_ascii=False, sort_keys=True
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_records(
    records: list[dict[str, str]],
    required_fields: Iterable[str] = (),
) -> dict[str, Any]:
    """Report missing required fields and exact duplicate records."""
    required = [f.strip() for f in required_fields if f.strip()]
    missing: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    seen: dict[str, int] = {}

    for index, record in enumerate(records):
        absent = [f for f in required if not str(record.get(f, "")).strip()]
        if absent:
            missing.append({"index": index, "missing_fields": absent})
        digest = record_hash(record)
        if digest in seen:
            duplicates.append({"index": index, "duplicate_of": seen[digest]})
        else:
            seen[digest] = index

    return {
        "total": len(records),
        "missing": missing,
        "duplicates": duplicates,
        "ok": not missing and not duplicates,
    }
