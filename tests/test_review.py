"""Tests for the human review queue (no API calls, no cache needed)."""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import auditor.review as review
from auditor.checklist import check_checklist
from auditor.compare import compare_packet
sys.path.insert(0, str(Path(__file__).resolve().parent))
from packet_fixtures import clean_packet, error_packet, fld


def _queue(packet, existing=None):
    return review.build_review_queue(
        packet, compare_packet(packet), check_checklist(packet), existing
    )


def _reasons(queue):
    return [(i["reason"], i["field"]) for i in queue]


class TestReviewQueue(unittest.TestCase):
    def test_error_packet_queues_the_three_mismatches(self) -> None:
        queue = _queue(error_packet())
        mismatches = {f for r, f in _reasons(queue) if r == "mismatch"}
        self.assertEqual(
            mismatches, {"total_quantity", "total_gross_weight", "port_of_discharge"}
        )

    def test_consignee_wording_variant_is_not_queued(self) -> None:
        queue = _queue(error_packet())
        self.assertNotIn("consignee_name", {f for _, f in _reasons(queue)})

    def test_clean_packet_only_queues_unreferenced_certificates(self) -> None:
        queue = _queue(clean_packet())
        self.assertEqual(
            {r for r, _ in _reasons(queue)}, {"certificate_not_referenced"}
        )

    def test_illegible_and_low_confidence_fields_are_queued(self) -> None:
        packet = copy.deepcopy(clean_packet())
        packet["x_packing_list"]["consignee_address"] = fld(
            "12 Wharf L...", loc="Consignee", conf=0.3, legible=False
        )
        packet["x_invoice"]["document_number"] = fld("LLE/2026/0142", conf=0.4)
        reasons = _reasons(_queue(packet))
        self.assertIn(("illegible", "consignee_address"), reasons)
        self.assertIn(("low_confidence", "document_number"), reasons)

    def test_every_item_starts_pending_with_an_action(self) -> None:
        for item in _queue(error_packet()):
            self.assertEqual(item["status"], "pending")
            self.assertTrue(item["suggested_action"])

    def test_item_ids_are_stable_between_builds(self) -> None:
        first = [i["id"] for i in _queue(error_packet())]
        second = [i["id"] for i in _queue(error_packet())]
        self.assertEqual(first, second)
        self.assertEqual(len(first), len(set(first)))

    def test_resolved_decision_survives_a_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(review, "CACHE_DIR", Path(tmp)):
            queue = _queue(error_packet())
            review.save_review("x", queue)
            target = next(i for i in queue if i["reason"] == "mismatch")
            review.resolve_item("x", target["id"], "corrected", "Fixed B/L port")

            rebuilt = _queue(error_packet(), existing=review.load_review("x"))
            again = next(i for i in rebuilt if i["id"] == target["id"])
            self.assertEqual(again["status"], "corrected")
            self.assertEqual(again["reviewer_note"], "Fixed B/L port")
            others = [i for i in rebuilt if i["id"] != target["id"]]
            self.assertTrue(all(i["status"] == "pending" for i in others))

    def test_resolved_item_is_dropped_when_issue_goes_away(self) -> None:
        old = _queue(error_packet())
        for item in old:
            item["status"] = "accepted"
        rebuilt = _queue(clean_packet(), existing=old)
        self.assertTrue(all(i["reason"] == "certificate_not_referenced" for i in rebuilt))

    def test_bad_decision_and_unknown_id_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(review, "CACHE_DIR", Path(tmp)):
            review.save_review("x", _queue(error_packet()))
            with self.assertRaises(ValueError):
                review.resolve_item("x", "abc123", "maybe")
            with self.assertRaises(KeyError):
                review.resolve_item("x", "zzzzzz", "accepted")


if __name__ == "__main__":
    unittest.main()
