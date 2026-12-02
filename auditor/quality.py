"""Scan-quality gate: flag blurry scans for a person, because the model does not reliably say when it misread."""

from __future__ import annotations

from pathlib import Path
from typing import Any

SHARPNESS_MIN = 400.0   # heuristic, tuned on synthetic samples: clean scans ~700-830, blurred ~180-200
MAX_PAGES = 3
TEXT_LAYER_MIN_CHARS = 20


def _sharpness(img: Any) -> float:
    from PIL import ImageFilter, ImageStat

    grey = img.convert("L")
    grey = grey.resize((1240, max(1, int(1240 * grey.height / grey.width)))).filter(ImageFilter.MedianFilter(5))
    return float(ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES)).var[0])


def assess_pdf(path: str | Path) -> dict[str, Any]:
    """Return {'status': 'digital' | 'scan_ok' | 'poor_scan' | 'unchecked', 'sharpness': float | None, 'detail': str}."""
    try:
        import fitz  # PyMuPDF
        from PIL import Image
    except ImportError:
        return {"status": "unchecked", "sharpness": None,
                "detail": "Scan quality not checked: install pymupdf and pillow (pip install -r requirements.txt)."}

    doc = fitz.open(str(path))
    try:
        pages = list(doc)[:MAX_PAGES]
        if any(len(p.get_text().strip()) >= TEXT_LAYER_MIN_CHARS for p in pages):
            return {"status": "digital", "sharpness": None,
                    "detail": "Digital PDF with a text layer; no scan-quality problem expected."}
        scores = []
        for page in pages:
            pix = page.get_pixmap(dpi=150)
            scores.append(_sharpness(Image.frombytes("RGB", (pix.width, pix.height), pix.samples)))
    finally:
        doc.close()
    worst = min(scores) if scores else 0.0
    if worst < SHARPNESS_MIN:
        return {"status": "poor_scan", "sharpness": round(worst, 1),
                "detail": f"Scan looks blurry or low quality (sharpness {worst:.0f}, minimum {SHARPNESS_MIN:.0f}). "
                          "Values read from it may be misread."}
    return {"status": "scan_ok", "sharpness": round(worst, 1), "detail": "Scan quality looks acceptable."}


def poor_documents(quality: dict[str, dict[str, Any]]) -> list[str]:
    return [k for k, q in quality.items() if q.get("status") == "poor_scan"]


def annotate_findings(findings: list[dict[str, Any]], quality: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Add a note to mismatch / needs_review findings that involve a poor scan: the value may be misread, not wrong."""
    poor = set(poor_documents(quality))
    if not poor:
        return findings
    for f in findings:
        if f.get("status") not in ("mismatch", "needs_review"):
            continue
        involved = sorted(k for k, v in (f.get("values") or {}).items() if v is not None and k in poor)
        if involved:
            f["reason"] = (f["reason"] + f" Note: {', '.join(involved)} is a poor-quality scan, "
                           "so this value may be misread rather than wrong.")
            f["scan_quality_note"] = involved
    return findings
