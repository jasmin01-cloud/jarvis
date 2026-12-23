"""Desktop-entry calibration helper (Windows/Troyee desktop focus).

Records the Tab order and mouse coordinates of fields on the user's actual
entry screen and saves a desktop-entry config JSON. Two modes:

- Interactive: for each field, the user hovers the mouse over the field in
  Troyee and presses Enter in the terminal; JARVIS records the position
  (needs pyautogui).
- Manual/offline: coordinates passed as "field=x,y;field2=x,y" — no GUI
  needed, fully testable.

Nothing here guesses a Troyee layout: every coordinate comes from the user.

Production build: per-module calibration *profiles* (purchase / sales /
payment / receipt / journal / contra) stored as JSON in the profiles
directory (``JARVIS_PROFILES_DIR`` or ``~/.jarvis/profiles``). A profile
records the Troyee window rectangle, the Save / Yes / Apply / next-cell
click points, the screen resolution at calibration time and the
verification modes (``user_confirm`` by default). :func:`apply_profile`
layers a profile onto the module's default desktop config and produces
the ready-to-enter config the plan builders consume. All profile logic
is pure/injectable (fake ``gui`` objects in tests); pyautogui is only
imported lazily for interactive capture on the user's PC.
"""
from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable


class CalibrateError(Exception):
    pass


def parse_coordinates(text: str) -> dict[str, list[int]]:
    """Parse 'date=120,240; ledger=300,240' -> {'date': [120, 240], ...}."""
    coords: dict[str, list[int]] = {}
    for part in text.replace("\n", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part or "," not in part:
            raise CalibrateError(
                f"Bad coordinate {part!r}. Use field=x,y;field2=x,y")
        name, _, xy = part.partition("=")
        x_text, _, y_text = xy.partition(",")
        try:
            coords[name.strip()] = [int(x_text), int(y_text)]
        except ValueError as exc:
            raise CalibrateError(
                f"Coordinates must be whole numbers: {part!r}") from exc
    if not coords:
        raise CalibrateError("No coordinates given. Use field=x,y;field2=x,y")
    return coords


def build_desktop_config(
    fields: list[str],
    coordinates: dict[str, list[int]] | None = None,
    entry_type: str | None = None,
    submit_key: str | None = None,
    new_record_key: str | None = None,
    header_fields: list[str] | None = None,
    line_fields: list[str] | None = None,
    add_line_key: str | None = None,
    save_key: str | None = None,
    next_key: str = "tab",
    start_delay_seconds: float = 10,
    wait_seconds: float = 1.0,
    screenshot_dir: str | None = "entry_screenshots",
) -> dict[str, Any]:
    """Assemble a desktop-entry config understood by jarvis.entry.

    `fields` is the Tab order on the real screen. `coordinates` (optional)
    maps field -> [x, y]; the first field's coordinate becomes
    first_field_xy, the rest are kept for reference/verification.
    Screenshot before/after hooks are enabled when screenshot_dir is set.
    """
    clean_fields = [f.strip() for f in fields if f.strip()]
    if not clean_fields:
        raise CalibrateError("At least one field is required (Tab order).")
    coords = coordinates or {}
    unknown = [name for name in coords if name not in clean_fields]
    if unknown:
        raise CalibrateError(
            f"Coordinates for unknown field(s) {unknown}; fields are "
            f"{clean_fields}")
    config: dict[str, Any] = {
        "_comment": "Desktop entry config calibrated from the user's actual "
                    "screen. Re-calibrate if the window moves/resizes or the "
                    "screen layout changes. Test with 2-3 records first.",
        "_entry_type": entry_type,
        "fields": clean_fields,
        "first_field_xy": coords.get(clean_fields[0]),
        "field_coordinates": coords,
        # Clicking each calibrated field is more reliable than Tab alone;
        # only enabled when every field has a coordinate.
        "click_each_field": bool(coords) and all(
            f in coords for f in clean_fields),
        "next_key": next_key,
        "submit_key": submit_key,
        "new_record_key": new_record_key,
        "start_delay_seconds": start_delay_seconds,
        "wait_seconds": wait_seconds,
        "type_interval": 0.01,
        "stop_on_error": True,
    }
    if screenshot_dir:
        prefix = "purchase-" if entry_type == "purchase" else ""
        config["screenshot_before"] = (
            f"{screenshot_dir}/{prefix}before-{{index}}.png")
        config["screenshot_after"] = (
            f"{screenshot_dir}/{prefix}after-{{index}}.png")
    if header_fields or line_fields:
        # Multi-line invoice schema (purchase): header once, lines repeat.
        config["mode"] = "multi_line_invoice"
        config["header_fields"] = [f.strip() for f in (header_fields or [])
                                   if f.strip()]
        config["line_fields"] = [f.strip() for f in (line_fields or [])
                                 if f.strip()]
        config["add_line_key"] = add_line_key
        config["add_line_xy"] = None
        config["save_key"] = save_key or submit_key
        config["save_xy"] = None
        config["new_record_xy"] = None
        config["date_format"] = None
    return config


def save_config(config: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination


def capture_coordinates_interactive(
    fields: list[str],
    prompt: Callable[[str], str] = input,
    position_fn: Callable[[], Any] | None = None,
) -> dict[str, list[int]]:
    """Hover-and-Enter calibration. `position_fn` is injectable for tests;
    by default it uses pyautogui.position()."""
    if position_fn is None:
        try:
            import pyautogui
        except ImportError as exc:
            raise CalibrateError(
                "Interactive calibration needs pyautogui: "
                "pip install pyautogui\n"
                "Or pass coordinates manually with --coords field=x,y;..."
            ) from exc
        position_fn = pyautogui.position
    coords: dict[str, list[int]] = {}
    for field in fields:
        prompt(
            f"Hover the mouse over the '{field}' field in Troyee, "
            "then press Enter here... ")
        position = position_fn()
        x, y = int(position[0]), int(position[1])
        coords[field] = [x, y]
        print(f"  {field}: [{x}, {y}]")
    return coords


# --------------------------------------------------------------------------
# Calibration profiles (per module)
# --------------------------------------------------------------------------
MODULES = ("purchase", "sales", "payment", "receipt", "journal", "contra")
VOUCHER_MODULES = ("payment", "receipt", "journal", "contra")
# Click points a profile can record. "first_field" is optional but lets
# entry focus the first header field without the user clicking it.
CLICK_POINTS = ("save", "yes", "apply", "next_cell", "first_field")
# Points that must be calibrated before live entry for each module.
# Vouchers have no Add/Less popup, so apply/next_cell are optional there.
REQUIRED_CLICK_POINTS = {
    "purchase": ("save", "yes", "apply", "next_cell"),
    "sales": ("save", "yes", "apply", "next_cell"),
    "payment": ("save", "yes"),
    "receipt": ("save", "yes"),
    "journal": ("save", "yes"),
    "contra": ("save", "yes"),
}
VERIFICATION_MODES = ("user_confirm", "screenshot_ocr", "screenshot_region")
PROFILE_SCHEMA_VERSION = 1

_MODULE_ALIASES = {
    "purchases": "purchase", "purchase_invoice": "purchase",
    "sales_invoice": "sales", "sale": "sales",
    "payment_voucher": "payment", "receipt_voucher": "receipt",
    "journal_voucher": "journal", "contra_voucher": "contra",
}

# Shipped Troyee configs (relative coordinates from screenshots/video).
# A profile is layered onto these when present, else onto the module's
# default_*_desktop_config() skeleton.
_EXAMPLE_CONFIGS = {
    "purchase": "examples/troyee/purchase/troyee-desktop-purchase.config.json",
    "sales": "examples/troyee/sales/troyee-desktop-sales.config.json",
    "payment": "examples/troyee/voucher/troyee-desktop-payment.config.json",
    "receipt": "examples/troyee/voucher/troyee-desktop-receipt.config.json",
    "journal": "examples/troyee/voucher/troyee-desktop-journal.config.json",
    "contra": "examples/troyee/voucher/troyee-desktop-contra.config.json",
}


def normalize_module(module: Any) -> str:
    """'Payment_Voucher' -> 'payment'; raises CalibrateError if unknown."""
    name = re.sub(r"[\s-]+", "_", str(module or "").strip().lower())
    name = _MODULE_ALIASES.get(name, name)
    if name not in MODULES:
        raise CalibrateError(
            f"Unknown module {module!r} / অজানা মডিউল; "
            f"use one of: {', '.join(MODULES)}")
    return name


def default_profiles_dir() -> Path:
    env = os.environ.get("JARVIS_PROFILES_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    home = os.environ.get("JARVIS_HOME", "").strip()
    base = Path(home).expanduser() if home else Path.home() / ".jarvis"
    return base / "profiles"


def profile_path(module: str,
                 profiles_dir: str | Path | None = None) -> Path:
    folder = Path(profiles_dir).expanduser() if profiles_dir \
        else default_profiles_dir()
    return folder / f"{normalize_module(module)}.json"


def _coerce_point(value: Any, label: str) -> list[int] | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return parse_point(value)
    try:
        seq = list(value)
        if len(seq) != 2:
            raise ValueError
        return [int(round(float(seq[0]))), int(round(float(seq[1])))]
    except (TypeError, ValueError) as exc:
        raise CalibrateError(
            f"{label} must be [x, y] whole numbers, got {value!r}") from exc


def _coerce_rect(value: Any) -> list[int] | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return parse_rect(value)
    if isinstance(value, dict):
        value = [value.get("x", value.get("left", 0)),
                 value.get("y", value.get("top", 0)),
                 value.get("width", 0), value.get("height", 0)]
    try:
        seq = list(value)
        if len(seq) != 4:
            raise ValueError
        rect = [int(round(float(v))) for v in seq]
    except (TypeError, ValueError) as exc:
        raise CalibrateError(
            f"window_rect must be [x, y, width, height], got {value!r}"
        ) from exc
    if rect[2] <= 0 or rect[3] <= 0:
        raise CalibrateError(
            f"window_rect width/height must be positive, got {rect}")
    return rect


def _coerce_size(value: Any) -> list[int] | None:
    point = _coerce_point(value, "screen_size")
    if point is not None and (point[0] <= 0 or point[1] <= 0):
        raise CalibrateError(f"screen_size must be positive, got {point}")
    return point


def parse_point(text: str) -> list[int]:
    """Manual entry: '820, 640' (or '820x640' / '820 640') -> [820, 640]."""
    parts = [p for p in re.split(r"[,xX\s]+", str(text).strip()) if p]
    if len(parts) != 2:
        raise CalibrateError(
            f"Bad point {text!r}. Use x,y (e.g. 820,640) / "
            "সঠিকভাবে x,y লিখুন")
    try:
        return [int(float(parts[0])), int(float(parts[1]))]
    except ValueError as exc:
        raise CalibrateError(
            f"Point coordinates must be numbers: {text!r}") from exc


def parse_rect(text: str) -> list[int]:
    """Manual entry: 'x,y,width,height' -> [x, y, width, height]."""
    parts = [p for p in re.split(r"[,xX\s]+", str(text).strip()) if p]
    if len(parts) != 4:
        raise CalibrateError(
            f"Bad window rect {text!r}. Use x,y,width,height "
            "(e.g. 0,0,1600,900)")
    try:
        rect = [int(float(p)) for p in parts]
    except ValueError as exc:
        raise CalibrateError(
            f"Window rect values must be numbers: {text!r}") from exc
    if rect[2] <= 0 or rect[3] <= 0:
        raise CalibrateError(
            f"window_rect width/height must be positive, got {rect}")
    return rect


def format_point(point: Any) -> str:
    coerced = _coerce_point(point, "point")
    return "" if coerced is None else f"{coerced[0]},{coerced[1]}"


def format_rect(rect: Any) -> str:
    coerced = _coerce_rect(rect)
    return "" if coerced is None else ",".join(str(v) for v in coerced)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_profile(module: str,
                screen_size: Any = None,
                window_rect: Any = None,
                click_points: dict[str, Any] | None = None,
                field_coordinates: dict[str, Any] | None = None,
                verification: str | dict[str, Any] | None = None,
                notes: str = "") -> dict[str, Any]:
    """Build a fresh profile dict (schema v1) for one module.

    ``verification`` is one mode applied everywhere (default
    ``"user_confirm"``: JARVIS pauses and asks before trusting an
    exact-name selection, the Add/Less popup and the Net Amount) or a
    dict with any of ``exact_match`` / ``net_amount`` /
    ``add_less_popup`` / ``post_save``.
    """
    name = normalize_module(module)
    points: dict[str, list[int] | None] = {point: None
                                           for point in CLICK_POINTS}
    for key, value in (click_points or {}).items():
        point_name = re.sub(r"[\s-]+", "_", str(key).strip().lower())
        point_name = {"next": "next_cell", "add_less_apply": "apply",
                      "yes_button": "yes", "save_button": "save",
                      "first": "first_field"}.get(point_name, point_name)
        if point_name not in CLICK_POINTS:
            raise CalibrateError(
                f"Unknown click point {key!r}; use one of: "
                f"{', '.join(CLICK_POINTS)}")
        points[point_name] = _coerce_point(value, f"click point {key}")
    fields = {str(k): _coerce_point(v, f"field {k}")
              for k, v in (field_coordinates or {}).items()}
    if isinstance(verification, dict):
        modes = {str(k): (str(v).strip().lower() if v else "user_confirm")
                 for k, v in verification.items()}
    else:
        mode = str(verification or "user_confirm").strip().lower()
        modes = {}
        verification = mode
    verify = {
        "exact_match": modes.get("exact_match", verification
                                 if isinstance(verification, str)
                                 else "user_confirm"),
        "net_amount": modes.get("net_amount", verification
                                if isinstance(verification, str)
                                else "user_confirm"),
        "add_less_popup": modes.get("add_less_popup", verification
                                    if isinstance(verification, str)
                                    else "user_confirm"),
        "post_save": modes.get("post_save", "user_confirm"),
    }
    stamp = _now_iso()
    return {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "module": name,
        "created_at": stamp,
        "updated_at": stamp,
        "screen_size": _coerce_size(screen_size),
        "window_rect": _coerce_rect(window_rect),
        "click_points": points,
        "field_coordinates": {k: v for k, v in fields.items() if v},
        "verification": verify,
        "notes": str(notes or ""),
    }


def validate_profile(profile: dict[str, Any]) -> list[str]:
    """Return a list of problems with a profile dict ([] means valid).

    Completeness (missing window/click points) is *not* an error here;
    see :func:`profile_missing`.
    """
    errors: list[str] = []
    if not isinstance(profile, dict):
        return ["profile is not a JSON object"]
    try:
        normalize_module(profile.get("module"))
    except CalibrateError as exc:
        errors.append(str(exc))
    for label, coercer in (("window_rect", _coerce_rect),
                           ("screen_size", _coerce_size)):
        try:
            coercer(profile.get(label))
        except CalibrateError as exc:
            errors.append(str(exc))
    points = profile.get("click_points") or {}
    if not isinstance(points, dict):
        errors.append("click_points must be an object")
    else:
        for key, value in points.items():
            if key not in CLICK_POINTS:
                errors.append(f"unknown click point {key!r}")
                continue
            try:
                _coerce_point(value, f"click point {key}")
            except CalibrateError as exc:
                errors.append(str(exc))
    verify = profile.get("verification") or {}
    if isinstance(verify, dict):
        for key, value in verify.items():
            if value and str(value).strip().lower() not in \
                    VERIFICATION_MODES:
                errors.append(
                    f"verification.{key}={value!r} is not one of "
                    f"{', '.join(VERIFICATION_MODES)}")
    return errors


def normalize_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Coerce a loaded/hand-edited profile into canonical schema v1."""
    if not isinstance(profile, dict):
        raise CalibrateError("Profile is not a JSON object")
    errors = validate_profile(profile)
    if errors:
        raise CalibrateError("Invalid calibration profile: "
                             + "; ".join(errors))
    normalized = new_profile(
        profile["module"],
        screen_size=profile.get("screen_size"),
        window_rect=profile.get("window_rect"),
        click_points=profile.get("click_points") or {},
        field_coordinates=profile.get("field_coordinates") or {},
        verification=profile.get("verification") or "user_confirm",
        notes=profile.get("notes", ""))
    normalized["created_at"] = profile.get("created_at") \
        or normalized["created_at"]
    normalized["updated_at"] = profile.get("updated_at") \
        or normalized["updated_at"]
    return normalized


def profile_missing(profile: dict[str, Any]) -> list[str]:
    """Calibration still needed before live entry, e.g.
    ``['window_rect', 'click_points.save']`` ([] means complete)."""
    normalized = normalize_profile(profile)
    missing: list[str] = []
    if not normalized["window_rect"]:
        missing.append("window_rect")
    if not normalized["screen_size"]:
        missing.append("screen_size")
    for point in REQUIRED_CLICK_POINTS[normalized["module"]]:
        if not normalized["click_points"].get(point):
            missing.append(f"click_points.{point}")
    return missing


def profile_complete(profile: dict[str, Any]) -> bool:
    return not profile_missing(profile)


def save_profile(profile: dict[str, Any],
                 profiles_dir: str | Path | None = None) -> Path:
    """Validate + atomically save a profile; return its path."""
    normalized = normalize_profile(profile)
    normalized["updated_at"] = _now_iso()
    destination = profile_path(normalized["module"], profiles_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(destination.name + ".tmp")
    tmp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(destination)
    return destination


def load_profile(module: str,
                 profiles_dir: str | Path | None = None) \
        -> dict[str, Any] | None:
    """Load one module's profile, or None if it was never calibrated.

    A corrupt/invalid file raises CalibrateError (never silently
    ignored: live entry must not run on a half-read calibration).
    """
    path = profile_path(module, profiles_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CalibrateError(
            f"Calibration profile {path} is unreadable ({exc}). "
            "Re-calibrate this module / আবার ক্যালিব্রেট করুন") from exc
    profile = normalize_profile(data)
    if profile["module"] != normalize_module(module):
        raise CalibrateError(
            f"Profile {path} is for module {profile['module']!r}, "
            f"not {module!r}")
    return profile


def list_profiles(profiles_dir: str | Path | None = None) \
        -> list[dict[str, Any]]:
    """Summaries of saved profiles (only modules already calibrated)."""
    folder = Path(profiles_dir).expanduser() if profiles_dir \
        else default_profiles_dir()
    summaries: list[dict[str, Any]] = []
    if not folder.is_dir():
        return summaries
    for file in sorted(folder.glob("*.json")):
        try:
            profile = load_profile(file.stem, folder)
        except CalibrateError as exc:
            summaries.append({"module": file.stem, "path": str(file),
                              "complete": False, "missing": ["<invalid>"],
                              "error": str(exc)})
            continue
        if profile is None:
            continue
        missing = profile_missing(profile)
        summaries.append({
            "module": profile["module"], "path": str(file),
            "complete": not missing, "missing": missing,
            "screen_size": profile["screen_size"],
            "window_rect": profile["window_rect"],
            "updated_at": profile["updated_at"],
        })
    return summaries


def profile_status(profiles_dir: str | Path | None = None) \
        -> dict[str, dict[str, Any]]:
    """Status for *every* module (dashboard): calibrated or not."""
    status: dict[str, dict[str, Any]] = {}
    for module in MODULES:
        path = profile_path(module, profiles_dir)
        try:
            profile = load_profile(module, profiles_dir)
        except CalibrateError as exc:
            status[module] = {"module": module, "path": str(path),
                              "exists": True, "complete": False,
                              "missing": ["<invalid>"], "error": str(exc),
                              "profile": None}
            continue
        if profile is None:
            status[module] = {
                "module": module, "path": str(path), "exists": False,
                "complete": False,
                "missing": ["window_rect", "screen_size"] + [
                    f"click_points.{p}"
                    for p in REQUIRED_CLICK_POINTS[module]],
                "profile": None}
        else:
            missing = profile_missing(profile)
            status[module] = {"module": module, "path": str(path),
                              "exists": True,
                              "complete": not missing,
                              "missing": missing, "profile": profile}
    return status


# --------------------------------------------------------------------------
# Screen size / resolution change
# --------------------------------------------------------------------------
def _import_pyautogui() -> Any:
    try:
        import pyautogui
    except ImportError as exc:
        raise CalibrateError(
            "This needs pyautogui on the Troyee PC: pip install pyautogui\n"
            "Or enter coordinates manually (x,y) / "
            "অথবা নিজে x,y লিখে দিন") from exc
    return pyautogui


def screen_size(gui: Any = None) -> list[int] | None:
    """Current screen size [width, height] via gui.size()/pyautogui.

    Returns None when it cannot be determined (headless, no pyautogui)
    instead of raising, so status screens can still render.
    """
    candidate = gui
    if candidate is None:
        try:
            candidate = _import_pyautogui()
        except CalibrateError:
            return None
    size_fn = getattr(candidate, "size", None)
    if not callable(size_fn):
        return None
    try:
        size = size_fn()
        return _coerce_size([size[0], size[1]])
    except Exception:
        return None


def resolution_changed(profile: dict[str, Any],
                       current_size: Any = None,
                       gui: Any = None) -> bool:
    """True when the profile was calibrated at another resolution.

    Unknown saved/current size -> False (cannot prove a change); use
    :func:`check_resolution` for the full picture + warning text.
    """
    saved = _coerce_size((profile or {}).get("screen_size"))
    current = _coerce_size(current_size) if current_size is not None \
        else screen_size(gui)
    return bool(saved and current and saved != current)


def check_resolution(profile: dict[str, Any],
                     current_size: Any = None,
                     gui: Any = None) -> dict[str, Any]:
    """Resolution check with a Bengali/English warning when changed."""
    saved = _coerce_size((profile or {}).get("screen_size"))
    current = _coerce_size(current_size) if current_size is not None \
        else screen_size(gui)
    changed = bool(saved and current and saved != current)
    warning = ""
    if changed:
        warning = (
            f"স্ক্রিন রেজোলিউশন বদলে গেছে: ক্যালিব্রেশনের সময় ছিল "
            f"{saved[0]}x{saved[1]}, এখন {current[0]}x{current[1]}। "
            "ক্লিকের জায়গাগুলো ভুল হতে পারে — আবার ক্যালিব্রেট করুন। / "
            f"Screen resolution changed: calibrated at "
            f"{saved[0]}x{saved[1]}, now {current[0]}x{current[1]}. "
            "Click points may be wrong — re-calibrate before live entry.")
    elif saved and not current:
        warning = ("বর্তমান স্ক্রিন রেজোলিউশন জানা যায়নি; ক্যালিব্রেশন "
                   f"{saved[0]}x{saved[1]}-এ করা হয়েছিল। / Current "
                   "resolution unknown; profile was calibrated at "
                   f"{saved[0]}x{saved[1]}.")
    return {"changed": changed, "saved": saved, "current": current,
            "warning": warning}


def rescale_profile(profile: dict[str, Any],
                    new_size: Any) -> dict[str, Any]:
    """Proportionally rescale a profile to a new screen resolution.

    A convenience only — the result must still be test-clicked before
    live entry, because Troyee windows do not always scale linearly.
    """
    normalized = normalize_profile(profile)
    old = normalized["screen_size"]
    new = _coerce_size(new_size)
    if not old or not new:
        raise CalibrateError(
            "rescale_profile needs the saved screen_size and a new size")
    fx, fy = new[0] / old[0], new[1] / old[1]

    def scale_point(point: list[int] | None) -> list[int] | None:
        return None if not point else [round(point[0] * fx),
                                       round(point[1] * fy)]

    rect = normalized["window_rect"]
    return new_profile(
        normalized["module"], screen_size=new,
        window_rect=None if not rect else [
            round(rect[0] * fx), round(rect[1] * fy),
            round(rect[2] * fx), round(rect[3] * fy)],
        click_points={k: scale_point(v)
                      for k, v in normalized["click_points"].items()},
        field_coordinates={k: scale_point(v) for k, v in
                           normalized["field_coordinates"].items()},
        verification=normalized["verification"],
        notes=(normalized["notes"] + " " if normalized["notes"] else "")
        + f"[rescaled {old[0]}x{old[1]} -> {new[0]}x{new[1]}; "
          "test-click before live entry]")


# --------------------------------------------------------------------------
# Interactive capture (injectable gui / prompt; manual fallback)
# --------------------------------------------------------------------------
def _position(gui: Any) -> list[int]:
    position_fn = getattr(gui, "position", None)
    if not callable(position_fn):
        raise CalibrateError(
            "gui object has no position(); enter coordinates manually")
    position = position_fn()
    return [int(position[0]), int(position[1])]


def capture_click_point(name: str = "save",
                        gui: Any = None,
                        prompt: Callable[[str], str] = input,
                        manual: str | list[int] | None = None) \
        -> list[int]:
    """Capture one click point: manual value, else hover + Enter.

    With no ``gui`` pyautogui is imported; if that fails and ``manual``
    was not given, the user is prompted to type ``x,y`` instead.
    """
    if manual is not None and manual != "":
        return _coerce_point(manual, f"click point {name}") or [0, 0]
    if gui is None:
        try:
            gui = _import_pyautogui()
        except CalibrateError:
            return parse_point(prompt(
                f"'{name}' বোতামের অবস্থান x,y আকারে লিখুন / "
                f"Type the {name} click point as x,y: "))
    prompt(f"মাউস '{name}' বোতামের ওপর রাখুন, তারপর Enter চাপুন / "
           f"Hover the mouse over '{name}' in Troyee, then press Enter... ")
    return _position(gui)


def capture_click_points(names: Iterable[str] = CLICK_POINTS,
                         gui: Any = None,
                         prompt: Callable[[str], str] = input,
                         manual: dict[str, Any] | None = None) \
        -> dict[str, list[int]]:
    """Capture several click points (manual dict wins per point)."""
    manual = manual or {}
    return {name: capture_click_point(name, gui=gui, prompt=prompt,
                                      manual=manual.get(name))
            for name in names}


def capture_window_rect(gui: Any = None,
                        prompt: Callable[[str], str] = input,
                        manual: str | list[int] | None = None) \
        -> list[int]:
    """Capture the Troyee window rectangle [x, y, width, height].

    Order: manual value -> active-window geometry when the gui object
    provides it (pyautogui/pygetwindow ``getActiveWindow()`` on
    Windows) -> hover the top-left corner, Enter, hover the
    bottom-right corner, Enter -> typed ``x,y,width,height`` fallback.
    """
    if manual is not None and manual != "":
        rect = _coerce_rect(manual)
        if rect is None:
            raise CalibrateError("Empty window rect")
        return rect
    if gui is None:
        try:
            gui = _import_pyautogui()
        except CalibrateError:
            return parse_rect(prompt(
                "Troyee উইন্ডোর অবস্থান x,y,width,height আকারে লিখুন / "
                "Type the Troyee window rect as x,y,width,height: "))
    get_active = getattr(gui, "getActiveWindow", None)
    if callable(get_active):
        try:
            window = get_active()
        except Exception:
            window = None
        if window is not None:
            left = getattr(window, "left", None)
            top = getattr(window, "top", None)
            width = getattr(window, "width", None)
            height = getattr(window, "height", None)
            if None not in (left, top, width, height) and width and height:
                return _coerce_rect([left, top, width, height]) or [0, 0, 1, 1]
    prompt("মাউস Troyee উইন্ডোর ওপরের-বাঁ কোণে রাখুন, Enter চাপুন / "
           "Hover the TOP-LEFT corner of the Troyee window, press Enter... ")
    x1, y1 = _position(gui)
    prompt("মাউস Troyee উইন্ডোর নিচের-ডান কোণে রাখুন, Enter চাপুন / "
           "Hover the BOTTOM-RIGHT corner of the Troyee window, "
           "press Enter... ")
    x2, y2 = _position(gui)
    rect = [min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)]
    if rect[2] <= 0 or rect[3] <= 0:
        raise CalibrateError(
            f"Captured window corners give an empty rect {rect}; "
            "hover two opposite corners and try again")
    return rect


def test_click(point: Any,
               gui: Any = None,
               confirm_fn: Callable[[str], Any] | None = None,
               do_click: bool = False,
               name: str = "") -> dict[str, Any]:
    """Verify a click point: move the mouse there, ask for confirmation.

    Moving only is the default — test-clicking Save/Yes for real could
    save a half-filled voucher. Pass ``do_click=True`` only when the
    user explicitly wants the click performed after confirming.
    ``confirm_fn(prompt)`` may return bool or 'y'/'yes'/'হ্যাঁ'.
    """
    target = _coerce_point(point, f"click point {name or ''}".strip())
    if target is None:
        raise CalibrateError("No click point to test (not calibrated yet)")
    if gui is None:
        gui = _import_pyautogui()
    move = getattr(gui, "moveTo", None) or getattr(gui, "move_to", None)
    if not callable(move):
        raise CalibrateError("gui object has no moveTo(); cannot test")
    move(int(target[0]), int(target[1]))
    label = name or "click point"
    if confirm_fn is not None:
        answer = confirm_fn(
            f"মাউস কি ঠিক '{label}' বোতামের ওপর আছে? / "
            f"Is the mouse exactly over '{label}'? (y/n) ")
        confirmed = answer is True or str(answer).strip().lower() in (
            "y", "yes", "হ্যাঁ", "true", "1")
    else:
        confirmed = None
    clicked = False
    if do_click and confirmed:
        click = getattr(gui, "click", None)
        if not callable(click):
            raise CalibrateError("gui object has no click()")
        click(int(target[0]), int(target[1]))
        clicked = True
    return {"name": label, "point": target, "moved": True,
            "clicked": clicked, "confirmed": confirmed}


# --------------------------------------------------------------------------
# Applying a profile onto a module config
# --------------------------------------------------------------------------
def base_config_for_module(module: str) -> dict[str, Any]:
    """The module's shipped Troyee config, else its default skeleton."""
    name = normalize_module(module)
    example = Path(__file__).resolve().parent.parent / _EXAMPLE_CONFIGS[name]
    if example.exists():
        try:
            data = json.loads(example.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                return copy.deepcopy(data)
        except (OSError, ValueError):
            pass
    if name == "purchase":
        from .purchase import default_purchase_desktop_config

        return default_purchase_desktop_config()
    if name == "sales":
        from .sales import default_sales_desktop_config

        return default_sales_desktop_config()
    from .voucher import default_voucher_desktop_config

    return default_voucher_desktop_config(name)


def apply_profile(profile: dict[str, Any] | str,
                  base_config: dict[str, Any] | None = None,
                  profiles_dir: str | Path | None = None,
                  current_screen_size: Any = None,
                  gui: Any = None,
                  strict_resolution: bool = False) -> dict[str, Any]:
    """Layer a calibration profile onto a module config -> ready config.

    ``profile`` is a profile dict or a module name (loaded from
    ``profiles_dir``). Sets ``window_rect``, absolute ``save_xy`` /
    ``yes_xy`` / ``apply_xy`` / ``next_cell_xy`` (plus the nested
    ``save_yes_dialog.yes_xy`` and ``add_less_popup.apply_xy`` the plan
    engine reads), ``first_field_xy`` when calibrated, and the
    verification modes (``user_confirm`` unless the profile says
    otherwise). The base config is never mutated. A resolution change
    is reported under ``config["_calibration"]`` and raises when
    ``strict_resolution`` is true.
    """
    if isinstance(profile, str):
        loaded = load_profile(profile, profiles_dir)
        if loaded is None:
            raise CalibrateError(
                f"No calibration profile for {profile!r} yet / "
                "এই মডিউলের ক্যালিব্রেশন এখনো করা হয়নি")
        profile = loaded
    normalized = normalize_profile(profile)
    module = normalized["module"]
    config = copy.deepcopy(base_config) if base_config is not None \
        else base_config_for_module(module)

    resolution = check_resolution(normalized, current_screen_size, gui)
    if resolution["changed"] and strict_resolution:
        raise CalibrateError(resolution["warning"])

    points = normalized["click_points"]
    verify = normalized["verification"]
    config["entry_type"] = module
    if normalized["window_rect"]:
        config["window_rect"] = list(normalized["window_rect"])
    if points.get("save"):
        config["save_xy"] = list(points["save"])
    if points.get("yes"):
        config["yes_xy"] = list(points["yes"])
        yes_dialog = dict(config.get("save_yes_dialog") or {})
        yes_dialog.update({"enabled": True,
                           "yes_xy": list(points["yes"])})
        config["save_yes_dialog"] = yes_dialog
    if points.get("apply"):
        config["apply_xy"] = list(points["apply"])
        popup = dict(config.get("add_less_popup") or {})
        popup.update({"apply_xy": list(points["apply"]),
                      "detection": popup.get("detection")
                      or verify["add_less_popup"]})
        # Only force-enable the popup where the screen has one
        # (purchase/sales); vouchers keep their shipped setting.
        if module in ("purchase", "sales"):
            popup["enabled"] = True
        config["add_less_popup"] = popup
    if points.get("next_cell"):
        config["next_cell_xy"] = list(points["next_cell"])
        # When nothing else opens a new line, the calibrated next-cell
        # click is how the next grid row is focused. (Fixed point: it
        # targets the first empty row; deeper rows rely on the popup /
        # Enter flow of the shipped config.)
        if not config.get("add_line_xy") and not config.get("add_line_key") \
                and not config.get("add_line_method"):
            config["add_line_xy"] = list(points["next_cell"])
    if points.get("first_field"):
        config["first_field_xy"] = list(points["first_field"])
    if normalized["field_coordinates"]:
        merged = dict(config.get("field_coordinates") or {})
        merged.update({k: list(v) for k, v in
                       normalized["field_coordinates"].items()})
        config["field_coordinates"] = merged

    # Verification: never trust a selection/total silently.
    config["exact_match_verification"] = \
        config.get("exact_match_verification") or verify["exact_match"]
    config["net_amount_verification"] = \
        config.get("net_amount_verification") or verify["net_amount"]
    popup = dict(config.get("add_less_popup") or {})
    if popup.get("enabled") and not popup.get("detection"):
        popup["detection"] = verify["add_less_popup"]
        config["add_less_popup"] = popup
    config["require_post_save_confirmation"] = True
    if not config.get("post_save_behavior"):
        config["post_save_behavior"] = (
            "user_confirm: after Save/Yes, verify the voucher/invoice "
            "saved, handle any print dialog, and open a fresh Add "
            "screen before the next record (GUI pauses and asks)")

    config["_calibration"] = {
        "module": module,
        "screen_size": normalized["screen_size"],
        "window_rect": normalized["window_rect"],
        "missing": profile_missing(normalized),
        "resolution_changed": resolution["changed"],
        "resolution_warning": resolution["warning"],
        "updated_at": normalized["updated_at"],
    }
    return config
