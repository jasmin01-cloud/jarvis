"""Screenshot + vision-ask + OCR hooks (all optional, graceful errors).

- capture_screenshot(): pyautogui (or Pillow ImageGrab) -> PNG file.
- ask_about_image(): send an image + question to Gemini (needs
  GEMINI_API_KEY). OpenRouter vision models vary, so Gemini is used here.
- ocr_pdf(): scanned-PDF text via pdf2image + pytesseract; needs the
  Poppler and Tesseract system binaries too. Bengali OCR needs the
  Tesseract 'ben' language data (lang='ben+eng').
"""
from __future__ import annotations

import base64
import importlib.util
import mimetypes
from pathlib import Path

import requests

from .config import Settings
from .llm import GEMINI_URL, LLMError


class VisionError(Exception):
    pass


def vision_status() -> dict[str, bool]:
    return {
        name: importlib.util.find_spec(name) is not None
        for name in ("pyautogui", "PIL", "pytesseract", "pdf2image")
    }


def capture_screenshot(path: str | Path = "screenshot.png") -> Path:
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        import pyautogui

        pyautogui.screenshot(str(destination))
        return destination
    except ImportError:
        pass
    try:
        from PIL import ImageGrab

        ImageGrab.grab().save(str(destination))
        return destination
    except Exception as exc:
        raise VisionError(
            "Screenshot needs pyautogui or Pillow: "
            "pip install pyautogui Pillow") from exc


def ask_about_image(image_path: str | Path, question: str,
                    settings: Settings | None = None) -> str:
    """Ask Gemini about an image (e.g. a screenshot of a Troyee screen)."""
    cfg = settings or Settings.from_env()
    if not cfg.gemini_api_key:
        raise LLMError(
            "Vision ask needs GEMINI_API_KEY in your environment or .env "
            "(see .env.example).")
    path = Path(image_path).expanduser()
    if not path.is_file():
        raise VisionError(f"Image not found: {path}")
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    response = requests.post(
        GEMINI_URL.format(model=cfg.gemini_model),
        headers={"x-goog-api-key": cfg.gemini_api_key,
                 "Content-Type": "application/json"},
        json={"contents": [{"role": "user", "parts": [
            {"text": question},
            {"inline_data": {"mime_type": mime, "data": encoded}},
        ]}]},
        timeout=cfg.request_timeout,
    )
    response.raise_for_status()
    data = response.json()
    try:
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"Unexpected Gemini response: {str(data)[:300]}") from exc


def ocr_pdf(path: str | Path, lang: str = "ben+eng") -> str:
    """OCR a scanned PDF to text. Raises VisionError with install guidance
    when the optional Python packages or system binaries are missing."""
    missing = [name for name in ("pdf2image", "pytesseract")
               if importlib.util.find_spec(name) is None]
    if missing:
        raise VisionError(
            "OCR is optional and not installed (missing: "
            + ", ".join(missing) + "). Install with:\n"
            "  pip install pdf2image pytesseract Pillow\n"
            "plus system binaries: Tesseract OCR (with Bengali 'ben' data) "
            "and Poppler. Windows: install Tesseract + Poppler and add them "
            "to PATH. Linux: sudo apt install tesseract-ocr tesseract-ocr-ben "
            "poppler-utils")
    from pdf2image import convert_from_path
    import pytesseract

    pdf = Path(path).expanduser()
    if not pdf.is_file():
        raise VisionError(f"PDF not found: {pdf}")
    try:
        pages = convert_from_path(str(pdf))
        return "\n\n".join(
            pytesseract.image_to_string(page, lang=lang) for page in pages)
    except Exception as exc:
        raise VisionError(
            f"OCR failed ({exc}). Check that Tesseract (lang={lang}) and "
            "Poppler are installed and on PATH.") from exc
