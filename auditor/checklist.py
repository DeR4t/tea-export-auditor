"""Dated draft checklist of expected documents, checked against a packet's references."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHECKLIST_PATH = PROJECT_ROOT / "data" / "checklist_tea_gb.json"

STATUS_FOUND = "found"
STATUS_NOT_REFERENCED = "not_referenced"
STATUS_CONFIRM_MANUALLY = "confirm_manually"


def load_checklist(path: str | Path | None = None) -> dict[str, Any]:
    """Load the checklist data file."""
    return json.loads(Path(path or CHECKLIST_PATH).read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _referenced_certificates(doc: dict[str, Any]) -> list[dict[str, Any]]:
    refs = doc.get("referenced_certificates")
    return [r for r in refs if isinstance(r, dict)] if isinstance(refs, list) else []


def _find_item(
    aliases: list[str], extractions: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Return {doc_key: reference} for the first matching reference in each document."""
    wanted = [_norm(a) for a in aliases if _norm(a)]
    hits: dict[str, dict[str, Any]] = {}
    for doc_key, doc in extractions.items():
        for ref in _referenced_certificates(doc):
            raw = ref.get("raw_text")
            if raw is None:
                continue
            text = _norm(str(raw))
            if any(alias in text for alias in wanted):
                hits[doc_key] = {
                    "raw_text": str(raw),
                    "page": ref.get("page"),
                    "location_hint": ref.get("location_hint"),
                }
                break
    return hits


def check_checklist(
    extractions: dict[str, dict[str, Any]], checklist: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Return one finding per checklist item for the packet."""
    checklist = checklist or load_checklist()
    findings: list[dict[str, Any]] = []
    for item in checklist["items"]:
        base = {
            "field": item["id"],
            "name": item["name"],
            "kind": item["kind"],
            "source": item.get("source", ""),
            "note": item.get("note", ""),
        }
        if item["kind"] == "company_level":
            findings.append({
                **base,
                "status": STATUS_CONFIRM_MANUALLY,
                "values": {},
                "reason": "Company-level registration: confirm manually, it is not checked from the documents.",
            })
            continue

        hits = _find_item(item.get("aliases", []), extractions)
        if hits:
            findings.append({
                **base,
                "status": STATUS_FOUND,
                "values": hits,
                "reason": "Referenced in: " + ", ".join(hits) + ".",
            })
        elif item.get("required") == "to_confirm":
            findings.append({
                **base,
                "status": STATUS_CONFIRM_MANUALLY,
                "values": {},
                "reason": "Not referenced in any document in this packet, and the requirement is not confirmed. Check whether it applies.",
            })
        else:
            findings.append({
                **base,
                "status": STATUS_NOT_REFERENCED,
                "values": {},
                "reason": "Not mentioned in any document in this packet - it may exist separately, confirm.",
            })
    return findings


def format_checklist_report(
    packet_name: str, findings: list[dict[str, Any]], checklist: dict[str, Any] | None = None
) -> str:
    """Format checklist findings, with the checklist date and DRAFT status first."""
    checklist = checklist or load_checklist()
    lines = [
        f"Checklist for packet: {packet_name}",
        f"Checklist as of {checklist['as_of']}",
        f"Status: {checklist['status']}",
    ]
    order = {STATUS_NOT_REFERENCED: 0, STATUS_CONFIRM_MANUALLY: 1, STATUS_FOUND: 2}
    for f in sorted(findings, key=lambda x: order.get(x["status"], 3)):
        lines.append(f"  - [{f['status'].upper()}] {f['name']}: {f['reason']}")
        for doc_key, ref in f.get("values", {}).items():
            loc = ref.get("location_hint") or "-"
            lines.append(f"      {doc_key}: {ref['raw_text']} (page {ref.get('page')}, {loc})")
    return "\n".join(lines)
