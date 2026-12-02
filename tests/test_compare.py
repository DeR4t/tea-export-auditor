"""Tests for cross-document packet comparison and CLI."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

from auditor.compare import (
    compare_packet,
    normalize_company_name,
    normalize_number,
    normalize_port_name,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = PROJECT_ROOT / "cache"
# Saved extraction outputs committed with the repo, so tests also pass on a fresh clone.
DATA_DIR = PROJECT_ROOT / "tests" / "data"


def _load_cached_packet(prefix: str) -> dict[str, dict]:
    return {
        f"{prefix}_invoice": json.loads(
            (DATA_DIR / f"{prefix}_invoice.json").read_text(encoding="utf-8")
        ),
        f"{prefix}_packing_list": json.loads(
            (DATA_DIR / f"{prefix}_packing_list.json").read_text(encoding="utf-8")
        ),
        f"{prefix}_bill_of_lading": json.loads(
            (DATA_DIR / f"{prefix}_bill_of_lading.json").read_text(encoding="utf-8")
        ),
    }


class TestPacketComparison(unittest.TestCase):
    def test_p01_has_zero_mismatches_and_zero_needs_review(self) -> None:
        packet = _load_cached_packet("p01")
        findings = compare_packet(packet)

        mismatches = [f for f in findings if f["status"] == "mismatch"]
        needs_review = [f for f in findings if f["status"] == "needs_review"]
        ok_fields = [f for f in findings if f["status"] == "ok"]

        self.assertEqual(mismatches, [])
        self.assertEqual(needs_review, [])
        self.assertGreater(len(ok_fields), 0)

    def test_p02_has_exact_three_mismatches_and_consignee_ok(self) -> None:
        packet = _load_cached_packet("p02")
        findings = compare_packet(packet)

        mismatches = [f for f in findings if f["status"] == "mismatch"]
        needs_review = [f for f in findings if f["status"] == "needs_review"]
        by_field = {f["field"]: f for f in findings}

        self.assertEqual(needs_review, [])
        self.assertEqual(
            {f["field"] for f in mismatches},
            {"total_quantity", "total_gross_weight", "port_of_discharge"},
        )
        self.assertEqual(len(mismatches), 3)

        # Consignee "Thames Tea Traders Ltd" vs "Thames Tea Traders Limited" must be ok.
        self.assertEqual(by_field["consignee_name"]["status"], "ok")

        # Net/gross confusion reason on B/L gross weight.
        self.assertIn(
            "possible net/gross confusion",
            by_field["total_gross_weight"]["reason"].lower(),
        )
        self.assertEqual(
            by_field["total_quantity"]["values"]["p02_packing_list"]["raw_text"],
            "17,800",
        )
        self.assertEqual(
            by_field["port_of_discharge"]["values"]["p02_bill_of_lading"]["raw_text"],
            "Southampton, United Kingdom",
        )

    def test_normalizers(self) -> None:
        self.assertEqual(normalize_number("USD 33,000.00"), Decimal("33000.00"))
        self.assertEqual(normalize_number("2,175.00 kg"), Decimal("2175.00"))
        self.assertEqual(normalize_number("750 cartons"), Decimal("750"))
        self.assertEqual(normalize_number("18,000 packs"), Decimal("18000"))

        self.assertEqual(
            normalize_company_name("Thames Tea Traders Ltd"),
            normalize_company_name("Thames Tea Traders Limited"),
        )
        self.assertEqual(
            normalize_company_name("Lanka Leaf Exports (Pvt) Ltd."),
            normalize_company_name("Lanka Leaf Exports Private Limited"),
        )

        self.assertEqual(
            normalize_port_name("Felixstowe, United Kingdom"),
            normalize_port_name("FELIXSTOWE"),
        )

    def test_low_confidence_and_illegible_trigger_needs_review(self) -> None:
        packet = copy.deepcopy(_load_cached_packet("p01"))
        packet["p01_packing_list"]["port_of_loading"]["confidence"] = 0.55
        packet["p01_invoice"]["vessel_and_voyage"]["legible"] = False

        by_field = {f["field"]: f for f in compare_packet(packet)}
        self.assertEqual(by_field["port_of_loading"]["status"], "needs_review")
        self.assertEqual(by_field["vessel_and_voyage"]["status"], "needs_review")

    def test_missing_expected_field_triggers_needs_review(self) -> None:
        packet = copy.deepcopy(_load_cached_packet("p01"))
        packet["p01_bill_of_lading"]["total_packages"] = None

        by_field = {f["field"]: f for f in compare_packet(packet)}
        self.assertEqual(by_field["total_packages"]["status"], "needs_review")

    def test_similar_names_trigger_needs_review_not_mismatch(self) -> None:
        packet = copy.deepcopy(_load_cached_packet("p01"))
        packet["p01_bill_of_lading"]["consignee_name"]["raw_text"] = (
            "Thames Tea Trader Ltd"
        )

        by_field = {f["field"]: f for f in compare_packet(packet)}
        self.assertEqual(by_field["consignee_name"]["status"], "needs_review")

    def test_date_order_mismatch(self) -> None:
        packet = copy.deepcopy(_load_cached_packet("p01"))
        packet["p01_bill_of_lading"]["document_date"]["raw_text"] = "18 November 2026"

        by_field = {f["field"]: f for f in compare_packet(packet)}
        self.assertEqual(by_field["document_date"]["status"], "mismatch")

    def test_offsetting_line_item_quantities_caught_even_when_totals_match(self) -> None:
        packet = copy.deepcopy(_load_cached_packet("p01"))
        packet["p01_packing_list"]["line_items"][0]["quantity"]["raw_text"] = "12,200"
        packet["p01_packing_list"]["line_items"][1]["quantity"]["raw_text"] = "5,800"

        findings = compare_packet(packet)
        mismatches = [f for f in findings if f["status"] == "mismatch"]
        self.assertEqual(
            {f["field"] for f in mismatches},
            {"line_items[1].quantity", "line_items[2].quantity"},
        )

    @unittest.skipUnless(
        (CACHE_DIR / "p01_invoice.json").exists(),
        "needs local cache/ extractions (not committed); skipped on a fresh clone",
    )
    def test_cli_compare_p01_saves_findings(self) -> None:
        findings_path = CACHE_DIR / "p01_findings.json"
        proc = subprocess.run(
            [sys.executable, "-m", "auditor.run", "compare", "p01"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("Mismatches (0):", proc.stdout)
        self.assertIn("Needs review (0):", proc.stdout)
        self.assertIn("OK fields:", proc.stdout)
        self.assertTrue(findings_path.exists())
        saved = json.loads(findings_path.read_text(encoding="utf-8"))
        self.assertEqual([f for f in saved if f["status"] != "ok"], [])


if __name__ == "__main__":
    unittest.main()
