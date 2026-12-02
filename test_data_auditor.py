"""Unit tests for data_auditor. Run with: python -m unittest -v"""

import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import data_auditor as da

SAMPLE = Path(__file__).resolve().parent / "sample_customers.csv"


class ValidatorTests(unittest.TestCase):
    def test_email_validation(self):
        for good in ("a@example.com", "first.last+tag@mail.example.co.in"):
            self.assertTrue(da.is_valid_email(good), good)
        for bad in ("plain", "a@b", "a@@example.com", "a..b@example.com",
                    ".a@example.com", "a b@example.com", "a@-example.com"):
            self.assertFalse(da.is_valid_email(bad), bad)

    def test_date_validation(self):
        self.assertTrue(da.is_valid_date("2024-02-29"))
        for bad in ("2023-02-29", "2024-13-01", "15/05/2024", "2024-5-1", "20240501"):
            self.assertFalse(da.is_valid_date(bad), bad)

    def test_missing_tokens(self):
        for value in ("", "   ", "NA", "n/a", "NULL"):
            self.assertTrue(da.is_missing(value), repr(value))
        self.assertFalse(da.is_missing("0"))

    def test_column_detection_uses_whole_words(self):
        header = ["Email", "signup_date", "updated_by", "DOB"]
        self.assertEqual(da.select_columns(header, None, ("date", "dob")),
                         ["signup_date", "DOB"])


class FileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def make(self, content, name="in.csv"):
        path = self.dir / name
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = da.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_sample_dataset_counts(self):
        summary = da.audit(da.read_csv(SAMPLE), SAMPLE.name)["summary"]
        expected = {"rows": 14, "columns": 7, "missing_values": 6,
                    "duplicate_rows": 2, "rows_after_deduplication": 12,
                    "invalid_emails": 4, "invalid_dates": 3}
        for key, value in expected.items():
            self.assertEqual(summary[key], value, key)

    def test_cli_writes_outputs_and_preserves_input(self):
        source = self.make(SAMPLE.read_bytes())
        report, cleaned = self.dir / "r.json", self.dir / "c.csv"
        code, out, _ = self.run_cli(source, "--report", report, "--cleaned", cleaned)
        self.assertEqual(code, 0)
        self.assertIn("CSV DATA QUALITY SUMMARY", out)
        self.assertEqual(json.loads(report.read_text("utf-8"))["summary"]["rows"], 14)
        with cleaned.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(len(rows), 13)  # header + 12 unique records
        self.assertIn("Fernandes, Priya", rows[-1])
        self.assertEqual(source.read_bytes(), SAMPLE.read_bytes())

    def test_invalid_path(self):
        code, _, err = self.run_cli(self.dir / "nope.csv")
        self.assertEqual(code, 1)
        self.assertIn("File not found", err)
        with self.assertRaises(da.AuditError):
            da.read_csv(self.dir)

    def test_malformed_files(self):
        cases = {
            "empty": "",
            "extra field": "a,b\n1,2,3\n",
            "short row": "a,b\n1\n",
            "open quote": 'a,b\n1,"2\n',
            "duplicate header": "a,A\n1,2\n",
            "blank header": "a,\n1,2\n",
            "bad encoding": b"a,b\n\xff\xfe,2\n",
            "nul byte": b"a,b\n1,\x00\n",
        }
        for label, content in cases.items():
            with self.subTest(label), self.assertRaises(da.AuditError):
                da.read_csv(self.make(content))

    def test_line_numbers_with_multiline_field(self):
        data = da.read_csv(self.make('email,note\nbad,"x\ny"\n\nworse,z\n'))
        self.assertEqual(data.line_numbers, [2, 5])

    def test_header_only_file(self):
        summary = da.audit(da.read_csv(self.make("a,b\n")), "x")["summary"]
        self.assertEqual(summary["rows"], 0)
        self.assertIsNone(summary["completeness_percent"])

    def test_no_overwrite_without_force(self):
        source = self.make("a\n1\n")
        report = self.make("keep me", "r.json")
        args = (source, "--report", report, "--cleaned", self.dir / "c.csv")
        self.assertEqual(self.run_cli(*args)[0], 1)
        self.assertEqual(report.read_text(), "keep me")
        self.assertFalse((self.dir / "c.csv").exists())
        self.assertEqual(self.run_cli(*args, "--force")[0], 0)

    def test_input_is_never_an_output(self):
        source = self.make("a\n1\n1\n")
        code, _, _ = self.run_cli(source, "--cleaned", source,
                                  "--report", self.dir / "r.json", "--force")
        self.assertEqual(code, 1)
        self.assertEqual(source.read_text(), "a\n1\n1\n")

    def test_unknown_column(self):
        with self.assertRaises(da.AuditError):
            da.audit(da.read_csv(SAMPLE), "x", email_columns=["nope"])


if __name__ == "__main__":
    unittest.main()
