"""A changed number inside a name-like field (voyage, vessel) is a mismatch, not 'wording'."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

from auditor.compare import compare_packet

sys.path.insert(0, str(Path(__file__).resolve().parent))
from packet_fixtures import clean_packet, fld  # noqa: E402


def _finding(packet, field):
    return next(f for f in compare_packet(packet) if f["field"] == field)


class TestNumbersInNames(unittest.TestCase):
    def test_transposed_voyage_digits_is_a_mismatch(self) -> None:
        packet = copy.deepcopy(clean_packet())
        packet["x_bill_of_lading"]["vessel_and_voyage"] = fld("MV Ocean Star / 062E", loc="Vessel")
        self.assertEqual(_finding(packet, "vessel_and_voyage")["status"], "mismatch")

    def test_tiny_name_typo_is_still_needs_review(self) -> None:
        packet = copy.deepcopy(clean_packet())
        packet["x_bill_of_lading"]["consignee_name"] = fld("Thames Tea Trader Ltd", loc="Consignee")
        self.assertEqual(_finding(packet, "consignee_name")["status"], "needs_review")

    def test_ltd_vs_limited_is_still_ok(self) -> None:
        packet = copy.deepcopy(clean_packet())
        packet["x_bill_of_lading"]["consignee_name"] = fld("Thames Tea Traders Limited", loc="Consignee")
        self.assertEqual(_finding(packet, "consignee_name")["status"], "ok")


if __name__ == "__main__":
    unittest.main()
