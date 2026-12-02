"""Human review queue: uncertain, illegible and flagged items for a person to decide."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = PROJECT_ROOT / "cache"

LOW_CONFIDENCE = 0.6
DECISIONS = ("accepted", "corrected", "dismissed")

ACTIONS = {
    "illegible": "Open the original document at the page shown and enter the correct value.",
    "low_confidence": "Check the extracted value against the original document at the page shown.",
    "mismatch": "Compare the values across the listed documents and correct the wrong one before submitting.",
    "needs_review": "Decide whether the values refer to the same thing; the reason explains what was unclear.",
    "poor_scan_quality": "Look at the original scan yourself; values read from it may be wrong even if nothing was flagged.",
    "certificate_not_referenced": "Confirm the certificate exists and is attached separately; add its number to the documents if needed.",
}


def _item_id(reason: str, document: str, field: str) -> str:
    return hashlib.sha1(f"{reason}|{document}|{field}".encode()).hexdigest()[:6]


def _make_item(reason: str, document: str, field: str, values: dict[str, Any],
               page: Any = None, location_hint: Any = None, detail: str = "") -> dict[str, Any]:
    return {
        "id": _item_id(reason, document, field),
        "reason": reason,
        "document": document,
        "field": field,
        "page": page,
        "location_hint": location_hint,
        "extracted_values": values,
        "detail": detail,
        "suggested_action": ACTIONS[reason],
        "status": "pending",
        "reviewer_note": "",
    }


def _walk_fields(node: Any, path: str):
    """Yield (path, field_dict) for every extracted-field object inside a document."""
    if isinstance(node, dict):
        if "raw_text" in node:
            yield path, node
            return
        for key, value in node.items():
            yield from _walk_fields(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            yield from _walk_fields(value, f"{path}[{idx}]")


def build_review_queue(
    extractions: dict[str, dict[str, Any]],
    findings: list[dict[str, Any]],
    checklist_findings: list[dict[str, Any]],
    existing: list[dict[str, Any]] | None = None,
    quality: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build the queue; keep earlier reviewer decisions for items that still apply."""
    items: dict[str, dict[str, Any]] = {}

    def add(item: dict[str, Any]) -> None:
        items.setdefault(item["id"], item)

    for doc_key, q in (quality or {}).items():
        if q.get("status") == "poor_scan":
            add(_make_item("poor_scan_quality", doc_key, "(whole document)", {}, detail=q.get("detail", "")))

    for doc_key, doc in extractions.items():
        for path, fld in _walk_fields(doc, ""):
            raw = fld.get("raw_text")
            value = {doc_key: {"raw_text": raw, "page": fld.get("page"),
                               "location_hint": fld.get("location_hint")}}
            if fld.get("legible") is False:
                add(_make_item("illegible", doc_key, path, value, fld.get("page"),
                               fld.get("location_hint"), "Marked illegible by the reader."))
            else:
                conf = fld.get("confidence")
                if conf is not None and float(conf) < LOW_CONFIDENCE:
                    add(_make_item("low_confidence", doc_key, path, value, fld.get("page"),
                                   fld.get("location_hint"), f"Confidence {conf}."))

    for f in findings:
        if f.get("status") in ("mismatch", "needs_review"):
            add(_make_item(f["status"], "all documents", f["field"], f.get("values", {}),
                           detail=f.get("reason", "")))

    for f in checklist_findings:
        if f.get("status") == "not_referenced":
            add(_make_item("certificate_not_referenced", "packet", f["field"], {},
                           detail=f"{f.get('name', f['field'])}: {f.get('reason', '')}"))

    for old in existing or []:
        new = items.get(old.get("id"))
        if new is not None and old.get("status") != "pending":
            new["status"] = old["status"]
            new["reviewer_note"] = old.get("reviewer_note", "")
            if old.get("resolved_at"):
                new["resolved_at"] = old["resolved_at"]

    return list(items.values())


def review_path(prefix: str) -> Path:
    return CACHE_DIR / f"{prefix}_review.json"


def load_review(prefix: str) -> list[dict[str, Any]]:
    path = review_path(prefix)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save_review(prefix: str, queue: list[dict[str, Any]]) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = review_path(prefix)
    path.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def resolve_item(prefix: str, item_id: str, decision: str, note: str = "") -> dict[str, Any]:
    """Record a reviewer decision on one queue item and save it."""
    if decision not in DECISIONS:
        raise ValueError(f"Decision must be one of: {', '.join(DECISIONS)}")
    queue = load_review(prefix)
    for item in queue:
        if item["id"] == item_id:
            item["status"] = decision
            item["reviewer_note"] = note
            item["resolved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            save_review(prefix, queue)
            return item
    raise KeyError(f"No review item with id {item_id} for packet {prefix}")


def format_review_queue(packet_name: str, queue: list[dict[str, Any]], pending_only: bool = False) -> str:
    shown = [i for i in queue if i["status"] == "pending"] if pending_only else queue
    pending = sum(1 for i in queue if i["status"] == "pending")
    lines = [f"Review queue for packet: {packet_name} ({pending} pending, {len(queue) - pending} resolved)"]
    if not shown:
        lines.append("  nothing to show")
    for i in shown:
        lines.append(f"  [{i['id']}] {i['status'].upper()} - {i['reason']}: {i['document']} / {i['field']}")
        if i.get("detail"):
            lines.append(f"      {i['detail']}")
        lines.append(f"      Action: {i['suggested_action']}")
        if i.get("reviewer_note"):
            lines.append(f"      Note: {i['reviewer_note']}")
    return "\n".join(lines)
