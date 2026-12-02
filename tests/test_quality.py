"""Tests for the scan-quality gate. Builds small PDFs on the fly; skipped if pymupdf/pillow are missing."""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path

from auditor.checklist import check_checklist
from auditor.compare import compare_packet
from auditor.quality import annotate_findings, assess_pdf, poor_documents
from auditor.review import build_review_queue

sys.path.insert(0, str(Path(__file__).resolve().parent))
from packet_fixtures import clean_packet, fld  # noqa: E402

try:
    import fitz
    from PIL import Image, ImageFilter
    HAVE_LIBS = True
except ImportError:  # pragma: no cover
    HAVE_LIBS = False


def _digital_pdf(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in ["COMMERCIAL INVOICE", "Consignee: Thames Tea Traders Ltd", "Port of Discharge: Felixstowe",
                 "Total gross weight 2,175.00 kg", "Total value USD 33,000.00"] * 4:
        page.insert_text((72, y), line, fontsize=12)
        y += 22
    doc.save(str(path))
    doc.close()


def _scan_pdf(src: Path, dst: Path, blur: float = 0.0) -> None:
    d = fitz.open(str(src))
    pix = d[0].get_pixmap(dpi=150)
    d.close()
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    img.save(str(dst), "PDF", resolution=150)


@unittest.skipUnless(HAVE_LIBS, "pymupdf and pillow not installed")
class TestScanQuality(unittest.TestCase):
    def test_digital_clean_scan_and_blurred_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            _digital_pdf(tmp / "digital.pdf")
            _scan_pdf(tmp / "digital.pdf", tmp / "clean_scan.pdf")
            _scan_pdf(tmp / "digital.pdf", tmp / "blurred_scan.pdf", blur=5.5)
            self.assertEqual(assess_pdf(tmp / "digital.pdf")["status"], "digital")
            self.assertEqual(assess_pdf(tmp / "clean_scan.pdf")["status"], "scan_ok")
            self.assertEqual(assess_pdf(tmp / "blurred_scan.pdf")["status"], "poor_scan")


class TestQualityNotes(unittest.TestCase):
    def _packet_with_bad_gross(self):
        packet = copy.deepcopy(clean_packet())
        packet["x_bill_of_lading"]["total_gross_weight"] = fld("3,175.00 kg", loc="Gross weight", basis="gross")
        return packet

    def test_findings_on_a_poor_scan_get_a_misread_note(self) -> None:
        packet = self._packet_with_bad_gross()
        quality = {"x_bill_of_lading": {"status": "poor_scan", "detail": "blurry"},
                   "x_invoice": {"status": "digital", "detail": ""}}
        findings = annotate_findings(compare_packet(packet), quality)
        gross = next(f for f in findings if f["field"] == "total_gross_weight")
        self.assertEqual(gross["status"], "mismatch")
        self.assertIn("may be misread", gross["reason"])
        self.assertEqual(gross["scan_quality_note"], ["x_bill_of_lading"])
        ok = next(f for f in findings if f["field"] == "port_of_discharge")
        self.assertNotIn("scan_quality_note", ok)

    def test_poor_scan_goes_to_the_review_queue_even_if_nothing_else_is_flagged(self) -> None:
        packet = copy.deepcopy(clean_packet())
        quality = {"x_bill_of_lading": {"status": "poor_scan", "detail": "blurry"}}
        queue = build_review_queue(packet, compare_packet(packet), check_checklist(packet), None, quality)
        self.assertIn(("poor_scan_quality", "x_bill_of_lading"), [(i["reason"], i["document"]) for i in queue])
        self.assertEqual(poor_documents(quality), ["x_bill_of_lading"])

    def test_no_quality_info_changes_nothing(self) -> None:
        packet = copy.deepcopy(clean_packet())
        queue = build_review_queue(packet, compare_packet(packet), check_checklist(packet))
        self.assertNotIn("poor_scan_quality", [i["reason"] for i in queue])


if __name__ == "__main__":
    unittest.main()
