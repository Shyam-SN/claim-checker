import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from checker.core import check

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "examples" / "refund_policy.txt"


class CheckerTests(unittest.TestCase):
    def assert_verdict(self, result, expected, anchor=...):
        diagnostic = (
            f"claim={result['claim']!r}; expected={expected}; actual={result['verdict']}; "
            f"coverage={result['coverage']}; anchor=s{result['ref_index']}: "
            f"{result['reference_sentence']!r}; rules={result['reasons']}"
        )
        self.assertEqual(expected, result["verdict"], diagnostic)
        if anchor is not ...:
            self.assertEqual(anchor, result["ref_index"], diagnostic)

    def test_handwritten_cases(self):
        for path in sorted((ROOT / "examples").glob("*.json")):
            case = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(case=case["name"]):
                if case.get("known_failure"):
                    self.skipTest(case["note"])
                reference = (path.parent / case["reference_file"]).read_text(encoding="utf-8")
                actual = check(reference, case["answer"])
                self.assertEqual(len(case["expected"]), len(actual))
                for expected, result in zip(case["expected"], actual):
                    self.assertEqual(expected["claim"], result["claim"])
                    self.assert_verdict(result, expected["verdict"], expected.get("ref_index", ...))
                    if case["name"] == "mixed" and "bonus" in result["claim"]:
                        self.assertIn("unmatched risk token: bonus", result["reasons"])

    def test_quantity_and_negation_guards(self):
        reference = POLICY.read_text(encoding="utf-8")
        cases = [
            ("60-day promise", "You have 60 days to request a refund.", "CONTRADICTED", 0),
            ("narrowed range", "Refunds are issued within 7 business days.", "CONTRADICTED", 1),
            ("reversed negation", "Shipping fees are refundable.", "CONTRADICTED", 3),
            # Relabelled by reviewer: an invented timeframe ("7 hours" vs "5-7 business days")
            # is not partial support. Expected values = human judgment, not code behaviour.
            ("unknown unit", "Refunds are issued within 7 hours.", "UNSUPPORTED", 1),
            ("qualified unit", "Refunds are issued within 30 days.", "PARTIAL", 1),
        ]
        for name, answer, verdict, anchor in cases:
            with self.subTest(case=name):
                result = check(reference, answer)[0]
                self.assert_verdict(result, verdict, anchor)
                if verdict == "PARTIAL":
                    self.assertTrue(result["unmatched_quantities"])
                    self.assertFalse(result["guard_mismatches"])

    def test_currency_percentage_and_decimal_claims(self):
        for name, reference, answer in [
            ("currency", "Refunds cost $50.", "Refunds cost $60."),
            ("percentage", "Refunds include a 10% fee.", "Refunds include a 20% fee."),
        ]:
            with self.subTest(case=name):
                self.assert_verdict(check(reference, answer)[0], "CONTRADICTED", 0)
        results = check("The fee is $5.50.", "The fee is $5.50; The fee is $5.50.")
        self.assertEqual(len(results), 2)
        for result in results:
            self.assert_verdict(result, "SUPPORTED", 0)

    def test_anchor_ties(self):
        cases = [
            ("numbers", "Refunds take 30 days. Refunds take 60 days.", "Refunds take 60 days.", 1),
            ("negation", "Shipping fees are not refundable. Shipping fees are refundable.",
             "Shipping fees are refundable.", 1),
            ("document order", "Refunds take 30 days. Refunds take 30 days.", "Refunds take 30 days.", 0),
        ]
        for name, reference, answer, anchor in cases:
            with self.subTest(case=name):
                self.assert_verdict(check(reference, answer)[0], "SUPPORTED", anchor)

    def test_scoped_negation(self):
        cases = [
            ("not", "Refunds are not refundable.", "Refunds are refundable."),
            ("no", "No refunds are available.", "Refunds are available."),
            ("never", "Refunds are never issued.", "Refunds are issued."),
            ("cannot", "Customers cannot request refunds.", "Customers request refunds."),
            ("non prefix", "Shipping fees are non-refundable.", "Shipping fees are refundable."),
            ("claim direction", "Refunds are refundable.", "Refunds are not refundable."),
        ]
        for name, reference, answer in cases:
            with self.subTest(case=name):
                result = check(reference, answer)[0]
                self.assert_verdict(result, "CONTRADICTED", 0)
                self.assertTrue(all(reason.startswith("negation mismatch") for reason in result["reasons"]))

    def test_only_decisive_reasons(self):
        reference = POLICY.read_text(encoding="utf-8")
        invented = check(reference, "Shipping is free.")[0]
        self.assert_verdict(invented, "UNSUPPORTED", 3)
        self.assertEqual(invented["guard_mismatches"], [])
        self.assertEqual(invented["reasons"], ["unmatched risk token: free"])
        contradicted = check(reference, "You have 60 days to request a refund.")[0]
        self.assertEqual(contradicted["reasons"], ["quantity mismatch: 60 day vs 30 day"])
        self.assertEqual(contradicted["dropped_conditions"], [])
        mixed = json.loads((ROOT / "examples" / "mixed.json").read_text())
        partial = check(reference, mixed["expected"][1]["claim"])[0]
        self.assertEqual(partial["reasons"], ["drops condition: within"])

    def test_no_anchor_output(self):
        arguments = ("--reference", str(POLICY), "--answer-text", "How do I reset my password?")
        result = self.cli(*arguments, "--format", "json")
        self.assertEqual(result.returncode, 1, result.stderr)
        record = json.loads(result.stdout)[0]
        self.assert_verdict(record, "UNSUPPORTED", None)
        self.assertIsNone(record["reference_sentence"])
        self.assertEqual(record["reasons"], ["no overlapping reference sentence"])
        result = self.cli(*arguments)
        self.assertIn("no overlapping reference sentence", result.stdout)
        self.assertNotIn("s0", result.stdout)
        self.assertNotIn("drops condition", result.stdout)

    def cli(self, *arguments):
        return subprocess.run(
            [sys.executable, "-m", "checker", "check", *arguments],
            cwd=ROOT, text=True, capture_output=True, check=False,
        )

    def test_cli_json_and_text(self):
        supported = json.loads((ROOT / "examples" / "supported.json").read_text())
        result = self.cli("--reference", str(POLICY), "--answer-text", supported["answer"], "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)[0]
        self.assert_verdict(record, "SUPPORTED", 0)
        self.assertTrue(record["matched_tokens"])
        self.assertEqual(record["unmatched_tokens"], [])
        mixed = json.loads((ROOT / "examples" / "mixed.json").read_text())
        result = self.cli("--reference", str(POLICY), "--answer-text", mixed["answer"])
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("unmatched risk token: bonus", result.stdout)
        self.assertIn("unmatched tokens: bonus", result.stdout)
        self.assertNotIn("\n  matched tokens:", result.stdout)

    def test_cli_file_input_and_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            answer = Path(directory) / "answer.txt"
            answer.write_text("You can get a full refund within 30 days.", encoding="utf-8")
            result = self.cli("--reference", str(POLICY), "--answer", str(answer))
            self.assertEqual(result.returncode, 0, result.stderr)
            cases = [
                ("mutually exclusive", ["--answer", str(answer), "--answer-text", "Refunds."]),
                ("empty answer", ["--answer-text", " "]),
                ("unreadable file", ["--answer", str(Path(directory) / "missing.txt")]),
                ("missing answer", []),
            ]
            for name, arguments in cases:
                with self.subTest(case=name):
                    result = self.cli("--reference", str(POLICY), *arguments)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertTrue(result.stderr)

    def test_empty_inputs(self):
        for reference, answer in [("", "Refunds."), ("Refunds.", "\n ")]:
            with self.subTest(reference=reference, answer=answer):
                with self.assertRaisesRegex(ValueError, "non-empty"):
                    check(reference, answer)
