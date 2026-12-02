"""Tests for the dated draft checklist check (no API calls, no cache needed)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
import unittest

from auditor.checklist import (
    STATUS_CONFIRM_MANUALLY,
    STATUS_FOUND,
    STATUS_NOT_REFERENCED,
    check_checklist,
    format_checklist_report,
    load_checklist,
)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from packet_fixtures import clean_packet, error_packet, fld


def _by_id(findings):
    return {f["field"]: f for f in findings}


class TestChecklist(unittest.TestCase):
    def test_checklist_is_dated_and_marked_draft(self) -> None:
        checklist = load_checklist()
        self.assertEqual(checklist["as_of"], "2026-12-01")
        self.assertIn("DRAFT", checklist["status"])

    def test_clean_and_error_packets_give_expected_statuses(self) -> None:
        for packet in (clean_packet(), error_packet()):
            by_id = _by_id(check_checklist(packet))
            self.assertEqual(by_id["certificate_of_origin"]["status"], STATUS_FOUND)
            self.assertEqual(by_id["tea_export_permit"]["status"], STATUS_FOUND)
            self.assertEqual(by_id["export_declaration"]["status"], STATUS_NOT_REFERENCED)
            self.assertEqual(by_id["quality_certificate"]["status"], STATUS_NOT_REFERENCED)
            self.assertEqual(by_id["exporter_registration"]["status"], STATUS_CONFIRM_MANUALLY)
            self.assertEqual(by_id["packer_registration"]["status"], STATUS_CONFIRM_MANUALLY)

    def test_found_item_keeps_page_and_text(self) -> None:
        by_id = _by_id(check_checklist(clean_packet()))
        ref = by_id["tea_export_permit"]["values"]["x_invoice"]
        self.assertIn("TB/EX/2026/3391", ref["raw_text"])
        self.assertEqual(ref["page"], 1)

    def test_matching_ignores_capitalisation_and_punctuation(self) -> None:
        packet = copy.deepcopy(clean_packet())
        packet["x_packing_list"]["referenced_certificates"] = [
            fld("QUALITY  CERTIFICATE no. QC-17", loc="Footer"),
            fld("cusdec ref. 12345", loc="Footer"),
        ]
        by_id = _by_id(check_checklist(packet))
        self.assertEqual(by_id["quality_certificate"]["status"], STATUS_FOUND)
        self.assertEqual(by_id["export_declaration"]["status"], STATUS_FOUND)

    def test_certificate_of_origin_not_referenced_is_confirm_manually(self) -> None:
        packet = copy.deepcopy(clean_packet())
        packet["x_invoice"]["referenced_certificates"] = []
        by_id = _by_id(check_checklist(packet))
        self.assertEqual(by_id["certificate_of_origin"]["status"], STATUS_CONFIRM_MANUALLY)
        self.assertEqual(by_id["tea_export_permit"]["status"], STATUS_NOT_REFERENCED)

    def test_report_starts_with_date_and_draft_status(self) -> None:
        text = format_checklist_report("x", check_checklist(clean_packet()))
        lines = text.splitlines()
        self.assertIn("2026-12-01", lines[1])
        self.assertIn("DRAFT", lines[2])


if __name__ == "__main__":
    unittest.main()
