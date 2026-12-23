"""File manager tools: search, recent files, organize-by-type.

Organize is dry-run by default: it returns a move plan. Applying requires
explicit confirmation at the CLI layer, never overwrites an existing file
(it picks a 'name (1).ext' variant), and every move is audit-logged with
undo information when a Store is supplied.
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

CATEGORIES: dict[str, set[str]] = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt"},
    "Spreadsheets": {".xls", ".xlsx", ".csv", ".ods"},
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"},
    "Audio": {".mp3", ".wav", ".ogg", ".m4a", ".flac"},
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".java", ".c",
             ".cpp"},
    "Installers": {".exe", ".msi", ".dmg", ".deb", ".apk"},
}
_EXT_TO_CATEGORY = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}


def _info(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "path": str(path), "name": path.name, "size": stat.st_size,
        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(
            timespec="seconds"),
        "category": _EXT_TO_CATEGORY.get(path.suffix.lower(), "Other"),
    }


def search_files(root: str | Path, pattern: str = "*",
                 recursive: bool = True, limit: int = 100) -> list[dict[str, Any]]:
    """Find files by glob pattern, e.g. '*.xlsx' or '*invoice*'."""
    base = Path(root).expanduser()
    if not base.is_dir():
        raise ValueError(f"Not a folder: {base}")
    matches = base.rglob(pattern) if recursive else base.glob(pattern)
    results = [_info(p) for p in matches if p.is_file()]
    results.sort(key=lambda r: r["modified"], reverse=True)
    return results[:limit]


def recent_files(root: str | Path, limit: int = 20,
                 recursive: bool = True) -> list[dict[str, Any]]:
    return search_files(root, "*", recursive=recursive, limit=limit)


def organize_plan(root: str | Path) -> list[dict[str, str]]:
    """Plan moves: files directly in `root` -> root/<Category>/<file>.
    Already-organized files (inside subfolders) are left alone."""
    base = Path(root).expanduser()
    if not base.is_dir():
        raise ValueError(f"Not a folder: {base}")
    plan = []
    for path in sorted(base.iterdir()):
        if not path.is_file():
            continue
        category = _EXT_TO_CATEGORY.get(path.suffix.lower(), "Other")
        destination = base / category / path.name
        if destination.resolve() != path.resolve():
            plan.append({"source": str(path), "destination": str(destination),
                         "category": category})
    return plan


def _free_destination(destination: Path) -> Path:
    if not destination.exists():
        return destination
    stem, suffix, counter = destination.stem, destination.suffix, 1
    while True:
        candidate = destination.with_name(f"{stem} ({counter}){suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def apply_organize(plan: Iterable[dict[str, str]], store=None) -> list[dict[str, str]]:
    """Execute a plan from organize_plan(). Never overwrites."""
    done = []
    for move in plan:
        source, destination = Path(move["source"]), Path(move["destination"])
        if not source.is_file():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination = _free_destination(destination)
        shutil.move(str(source), str(destination))
        record = {"source": str(source), "destination": str(destination)}
        done.append(record)
        if store is not None:
            store.audit("file_move", f"{source} -> {destination}",
                        undo={"move_back": {"from": str(destination),
                                            "to": str(source)}})
    return done


def undo_moves(moves: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """Move files back (from destination to source). Never overwrites."""
    undone = []
    for move in moves:
        current, original = Path(move["destination"]), Path(move["source"])
        if not current.is_file():
            continue
        original.parent.mkdir(parents=True, exist_ok=True)
        original = _free_destination(original)
        shutil.move(str(current), str(original))
        undone.append({"source": str(current), "destination": str(original)})
    return undone
