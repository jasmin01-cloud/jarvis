"""Offline tests: no API keys, no browser, no GUI required.

Run:  python -m unittest discover -s tests -v
"""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.computer import ComputerError, safe_shell
from jarvis.config import Settings
from jarvis.demo_data import SAMPLE_MAPPING, make_samples
from jarvis.documents import parse_text_records, read_document, read_pdf
from jarvis.entry import EntryError, enter_records
from jarvis.llm import LLMError, LLMRouter, parse_json_records
from jarvis.mapping import apply_mapping, load_mapping, suggest_mapping
from jarvis.normalize import normalize_value, validate_records


def make_simple_pdf(path: Path, lines: list[str]) -> None:
    """Write a minimal valid PDF with a text layer (no extra deps)."""
    content_lines = ["BT /F1 12 Tf 50 800 Td"]
    for i, line in enumerate(lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if i:
            content_lines.append("0 -16 Td")
        content_lines.append(f"({escaped}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n".encode()
    pdf += b"0000000000 65535 f \n"
    for offset in offsets:
        pdf += f"{offset:010d} 00000 n \n".encode()
    pdf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF"
    ).encode()
    path.write_bytes(bytes(pdf))


class NormalizeTests(unittest.TestCase):
    def test_bengali_digits_and_number(self):
        self.assertEqual(normalize_value("১,২৫০"), "1250")

    def test_date_to_iso(self):
        self.assertEqual(normalize_value("23/12/2026"), "2026-12-23")

    def test_whitespace(self):
        self.assertEqual(normalize_value("  Rahim   Uddin "), "Rahim Uddin")

    def test_missing_and_duplicates(self):
        records = [
            {"name": "A", "phone": "01"},
            {"name": "A", "phone": "01"},
            {"name": "", "phone": "02"},
        ]
        report = validate_records(records, required_fields=["name"])
        self.assertEqual(report["duplicates"], [{"index": 1, "duplicate_of": 0}])
        self.assertEqual(report["missing"], [{"index": 2, "missing_fields": ["name"]}])
        self.assertFalse(report["ok"])


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.samples = make_samples(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_excel_reading_and_normalization(self):
        records = read_document(self.samples["xlsx"])
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["Customer Name"], "Rahim Uddin")
        self.assertEqual(records[0]["Amount"], "1250")  # Bengali digits normalized
        self.assertEqual(records[0]["Date"], "2026-12-23")

    def test_csv_reading(self):
        records = read_document(self.samples["csv"])
        self.assertEqual(len(records), 3)
        self.assertEqual(records[1]["Mobile"], "01898765432")

    def test_pdf_key_value_extraction(self):
        pdf = self.dir / "data.pdf"
        make_simple_pdf(pdf, [
            "Name: Rahim Uddin", "Phone: 01712345678", "",
            "Name: Fatema Begum", "Phone: 01898765432",
        ])
        records = read_pdf(pdf)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["Name"], "Rahim Uddin")
        self.assertEqual(records[1]["Phone"], "01898765432")

    def test_parse_pipe_table(self):
        records = parse_text_records("Name | Phone\nRahim | 0171\nFatema | 0189")
        self.assertEqual(records[1], {"Name": "Fatema", "Phone": "0189"})


class MappingTests(unittest.TestCase):
    def test_apply_mapping(self):
        records = [{"Customer Name": "Rahim", "Mobile": "0171", "Extra": "x"}]
        mapped = apply_mapping(records, SAMPLE_MAPPING)
        self.assertEqual(mapped[0]["name"], "Rahim")
        self.assertEqual(mapped[0]["phone"], "0171")
        self.assertNotIn("Extra", mapped[0])

    def test_suggest_mapping_synonyms(self):
        suggestion = suggest_mapping(
            ["Customer Name", "Mobile", "Email"],
            ["name", "phone", "email", "address"],
        )
        self.assertEqual(suggestion["Customer Name"], "name")
        self.assertEqual(suggestion["Mobile"], "phone")
        self.assertEqual(suggestion["Email"], "email")

    def test_load_mapping_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps({"fields": {"Mobile": "phone"}}))
            self.assertEqual(load_mapping(path), {"Mobile": "phone"})


class EntryTests(unittest.TestCase):
    def test_dry_run_checkpoint_resume_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            records = [
                {"name": "Rahim", "phone": "0171"},
                {"name": "Fatema", "phone": "0189"},
            ]
            kwargs = dict(
                target="dry-run",
                output=tmp / "entered.csv",
                checkpoint_path=tmp / "checkpoint.json",
                report_path=tmp / "report.csv",
                yes=True,
            )
            first = enter_records(records, **kwargs)
            self.assertEqual((first["success"], first["failed"]), (2, 0))

            # Resume: same records must be skipped, no duplicate rows.
            second = enter_records(records, **kwargs)
            self.assertEqual((second["success"], second["skipped"]), (0, 2))

            with open(tmp / "entered.csv", encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 2)

            with open(tmp / "report.csv", encoding="utf-8-sig") as handle:
                report_rows = list(csv.DictReader(handle))
            self.assertEqual([r["status"] for r in report_rows],
                             ["skipped", "skipped"])

    def test_real_entry_requires_confirmation(self):
        with self.assertRaises(EntryError):
            enter_records([{"name": "A"}], target="web", yes=False)
        with self.assertRaises(EntryError):
            enter_records([{"name": "A"}], target="desktop", yes=False)


class LLMTests(unittest.TestCase):
    def test_no_keys_clear_error(self):
        router = LLMRouter(Settings(gemini_api_key="", openrouter_api_key=""))
        with self.assertRaises(LLMError) as ctx:
            router.ask("hello")
        self.assertIn("GEMINI_API_KEY", str(ctx.exception))

    def test_gemini_mocked_http(self):
        router = LLMRouter(Settings(gemini_api_key="test-key"))
        response = MagicMock()
        response.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Hello Jasmin"}]}}]
        }
        with patch("jarvis.llm.requests.post", return_value=response) as post:
            self.assertEqual(router.ask("hi", provider="gemini"), "Hello Jasmin")
        self.assertIn("generateContent", post.call_args[0][0])

    def test_fallback_to_openrouter(self):
        router = LLMRouter(Settings(gemini_api_key="k1", openrouter_api_key="k2"))
        ok = MagicMock()
        ok.json.return_value = {
            "choices": [{"message": {"content": "fallback answer"}}]
        }
        with patch("jarvis.llm.requests.post",
                   side_effect=[RuntimeError("gemini down"), ok]):
            self.assertEqual(router.ask("hi"), "fallback answer")

    def test_parse_json_records(self):
        records = parse_json_records('```json\n[{"name": "Rahim", "amount": "১০০"}]\n```')
        self.assertEqual(records, [{"name": "Rahim", "amount": "100"}])


class ComputerTests(unittest.TestCase):
    def test_shell_requires_confirmation(self):
        with self.assertRaises(ComputerError):
            safe_shell("echo hi", confirmed=False)

    def test_shell_denylist(self):
        with self.assertRaises(ComputerError):
            safe_shell("rm -rf /important", confirmed=True)


if __name__ == "__main__":
    unittest.main()
