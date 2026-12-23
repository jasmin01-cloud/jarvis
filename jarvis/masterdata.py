"""Master-data lists: party / item / ledger / bank names.

Import names from txt/csv/xlsx/xls/pdf-text files, deduplicate
(exact spelling preserved), save canonical one-name-per-line
files, check source records for unknown names, and append new
names later (add-later) without restructuring. Names are matched
EXACTLY (case/space-insensitive comparison only for duplicate
detection); JARVIS never guesses a similar name.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Iterable

MASTER_KINDS = ("party", "customer", "supplier", "item", "ledger",
                "bank", "sales_ledger", "stock")

_NAME_HEADERS = {
    "name", "party", "party name", "customer", "customer name",
    "supplier", "supplier name", "item", "item name", "ledger",
    "ledger name", "bank", "bank name", "particulars", "account",
    "account name",
}


class MasterDataError(Exception):
    pass


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", str(name).strip()).casefold()


def dedupe_names(names: Iterable[str]) -> list[str]:
    """Exact-spelling dedupe, first occurrence wins, order kept."""
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        cleaned = re.sub(r"\s+", " ", str(name).strip())
        if not cleaned or cleaned.startswith("#"):
            continue
        key = _norm(cleaned)
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out


def names_from_records(records: list[dict[str, Any]],
                       column: str | None = None) -> list[str]:
    """Pick the name column from parsed records (header-aware)."""
    if not records:
        return []
    headers = list(records[0].keys())
    chosen = None
    if column:
        chosen = next((h for h in headers
                       if _norm(h) == _norm(column)), None)
        if chosen is None:
            raise MasterDataError(
                f"কলাম '{column}' ফাইলে নেই / column '{column}' not "
                f"found; headers: {', '.join(headers)}")
    else:
        chosen = next((h for h in headers
                       if _norm(h) in _NAME_HEADERS), None) \
            or (headers[0] if headers else None)
    if chosen is None:
        return []
    return dedupe_names(str(r.get(chosen, "")) for r in records)


def import_master_list(path: str | Path,
                       column: str | None = None) -> list[str]:
    """Import names from txt/csv/xlsx/xls (one name per line/row)."""
    target = Path(path)
    if not target.exists():
        raise MasterDataError(
            f"ফাইল পাওয়া যাচ্ছে না / file not found: {target}")
    suffix = target.suffix.lower()
    if suffix in (".txt", ".list", ""):
        lines = target.read_text(encoding="utf-8-sig",
                                 errors="replace").splitlines()
        names = []
        for line in lines:
            # ledger-types style "Name = bank" -> keep the name part
            names.append(line.split("=")[0] if "=" in line else line)
        return dedupe_names(names)
    if suffix == ".csv":
        with open(target, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        if column:
            from .documents import read_document

            return names_from_records(read_document(target), column)
        if rows and _norm(rows[0][0]) in _NAME_HEADERS:
            return dedupe_names(row[0] for row in rows[1:] if row)
        return dedupe_names(row[0] for row in rows if row)
    from .documents import read_document

    return names_from_records(read_document(target), column)


def save_master_list(names: Iterable[str],
                     path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    cleaned = dedupe_names(names)
    target.write_text("\n".join(cleaned) + ("\n" if cleaned else ""),
                      encoding="utf-8")
    return target


def load_master_list(path: str | Path | None) -> list[str]:
    if not path or not Path(path).exists():
        return []
    return import_master_list(path)


def append_master_names(path: str | Path,
                        names: Iterable[str]) -> dict[str, Any]:
    """Add-later: append new names, report added vs already known."""
    existing = load_master_list(path)
    known = {_norm(n) for n in existing}
    added, skipped = [], []
    for name in dedupe_names(names):
        if _norm(name) in known:
            skipped.append(name)
        else:
            added.append(name)
            known.add(_norm(name))
    save_master_list(existing + added, path)
    return {"path": str(path), "added": added, "skipped": skipped,
            "total": len(existing) + len(added)}


def unknown_names(records: list[dict[str, Any]], field: str,
                  known: Iterable[str]) -> list[str]:
    """Values in records[field] not in the known master list."""
    known_norm = {_norm(n) for n in known}
    unknown: list[str] = []
    seen: set[str] = set()
    for record in records:
        value = str(record.get(field, "")).strip()
        if not value:
            continue
        key = _norm(value)
        if key not in known_norm and key not in seen:
            seen.add(key)
            unknown.append(value)
    return unknown


def master_dir() -> Path:
    import os

    home = os.getenv("JARVIS_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".jarvis"
    return base / "master"


def master_path(kind: str) -> Path:
    if kind not in MASTER_KINDS:
        raise MasterDataError(
            f"অজানা master ধরন '{kind}' / unknown master kind; "
            f"use one of: {', '.join(MASTER_KINDS)}")
    return master_dir() / f"{kind}s.txt"
