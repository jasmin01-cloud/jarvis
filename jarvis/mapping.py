"""Field mapping: source column -> target field, with fuzzy auto-suggest."""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

# Common synonyms (English + romanized Bengali office terms)
_SYNONYMS: dict[str, set[str]] = {
    "name": {"name", "customer name", "client name", "full name", "nam"},
    "phone": {"phone", "mobile", "mobile number", "phone number", "contact", "cell"},
    "email": {"email", "e-mail", "mail"},
    "address": {"address", "thikana", "location"},
    "amount": {"amount", "total", "price", "taka", "payment", "bill"},
    "date": {"date", "tarikh", "entry date"},
    "quantity": {"quantity", "qty", "poriman", "count"},
    "note": {"note", "notes", "remarks", "comment"},
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def load_mapping(path: str | Path) -> dict[str, str]:
    """Load a mapping JSON file.

    Accepted shapes:
      {"Customer Name": "name", "Mobile": "phone"}
      {"fields": {"Customer Name": "name", ...}}
    Keys are source columns, values are target fields.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    fields = data.get("fields", data) if isinstance(data, dict) else {}
    if not isinstance(fields, dict) or not fields:
        raise ValueError(f"No field mapping found in {path}")
    return {str(k): str(v) for k, v in fields.items()}


def suggest_mapping(
    source_fields: list[str], target_fields: list[str]
) -> dict[str, str]:
    """Suggest source -> target mapping using synonyms + fuzzy matching."""
    mapping: dict[str, str] = {}
    used_targets: set[str] = set()
    for source in source_fields:
        source_norm = _norm(source)
        best_target, best_score = "", 0.0
        for target in target_fields:
            if target in used_targets:
                continue
            target_norm = _norm(target)
            score = difflib.SequenceMatcher(None, source_norm, target_norm).ratio()
            for canonical, aliases in _SYNONYMS.items():
                if source_norm in aliases and (
                    target_norm in aliases or target_norm == canonical
                ):
                    score = max(score, 0.95)
            if score > best_score:
                best_target, best_score = target, score
        if best_target and best_score >= 0.55:
            mapping[source] = best_target
            used_targets.add(best_target)
    return mapping


def apply_mapping(
    records: list[dict[str, str]], mapping: dict[str, str]
) -> list[dict[str, str]]:
    """Rename source columns to target fields. Unmapped columns are dropped
    when a mapping is given; missing sources become empty strings so the
    preview/validation step can flag them."""
    if not mapping:
        return [dict(r) for r in records]
    out: list[dict[str, str]] = []
    for record in records:
        mapped: dict[str, str] = {}
        for source, target in mapping.items():
            value = record.get(source, "")
            # Several source spellings may map to one target (e.g.
            # "Supplier" and "Party Name"); first non-blank wins so an
            # absent alias column cannot blank out a present one.
            if target not in mapped or (not mapped[target] and value):
                mapped[target] = value
        out.append(mapped)
    return out
