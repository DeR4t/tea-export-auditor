"""CLI and packet-level orchestration for tea export document auditing."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from auditor.compare import compare_packet
from auditor.extract import CACHE_DIR, PROJECT_ROOT, extract_document

SAMPLES_DIR = PROJECT_ROOT / "samples"

SUMMARY_FIELDS: list[tuple[str, str]] = [
    ("document_number", "Document Number"),
    ("consignee_name", "Consignee Name"),
    ("port_of_discharge", "Port of Discharge"),
    ("total_quantity", "Total Quantity"),
    ("total_packages", "Total Packages"),
    ("total_net_weight", "Total Net Weight"),
    ("total_gross_weight", "Total Gross Weight"),
    ("total_value", "Total Value"),
]

_DOC_ORDER = {
    "invoice": 0,
    "packing_list": 1,
    "bill_of_lading": 2,
}


def _doc_sort_key(path: Path) -> tuple[int, str]:
    stem = path.stem.lower()
    for suffix, rank in _DOC_ORDER.items():
        if suffix in stem:
            return (rank, path.name)
    return (len(_DOC_ORDER), path.name)


def _field_display(doc: dict[str, Any], field_name: str) -> str:
    value = doc.get(field_name)
    if not isinstance(value, dict):
        return "-"
    raw_text = value.get("raw_text")
    if raw_text is None:
        return "-"
    cleaned = " ".join(str(raw_text).split())
    return cleaned if cleaned else "-"


def _resolve_prefix(folder_prefix: str) -> tuple[Path, str]:
    prefix_path = Path(folder_prefix)
    if prefix_path.parent != Path("."):
        search_dir = (
            prefix_path.parent
            if prefix_path.parent.is_absolute()
            else (Path.cwd() / prefix_path.parent).resolve()
        )
        prefix = prefix_path.name
    else:
        search_dir = SAMPLES_DIR
        prefix = folder_prefix
    return search_dir, prefix


def extract_packet(folder_prefix: str) -> dict[str, dict[str, Any]]:
    """Extract all PDFs in samples/ whose names start with folder_prefix."""
    search_dir, prefix = _resolve_prefix(folder_prefix)

    if not search_dir.is_dir():
        raise FileNotFoundError(f"Samples directory not found: {search_dir}")

    pdfs = sorted(
        (
            path
            for path in search_dir.iterdir()
            if path.is_file()
            and path.suffix.lower() == ".pdf"
            and path.name.startswith(prefix)
        ),
        key=_doc_sort_key,
    )
    if not pdfs:
        raise FileNotFoundError(
            f"No PDFs found in {search_dir} starting with '{prefix}'"
        )

    results: dict[str, dict[str, Any]] = {}
    for pdf_path in pdfs:
        results[pdf_path.stem] = extract_document(pdf_path)
    return results


def load_packet_extractions(folder_prefix: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """Load packet extractions via samples/ (cached) or directly from cache/."""
    search_dir, prefix = _resolve_prefix(folder_prefix)
    if search_dir.is_dir():
        pdfs = [
            path
            for path in search_dir.iterdir()
            if path.is_file()
            and path.suffix.lower() == ".pdf"
            and path.name.startswith(prefix)
        ]
        if pdfs:
            return prefix, extract_packet(folder_prefix)

    if CACHE_DIR.is_dir():
        cached_files = sorted(
            (
                path
                for path in CACHE_DIR.iterdir()
                if path.is_file()
                and path.suffix.lower() == ".json"
                and path.name.startswith(f"{prefix}_")
                and path.name != f"{prefix}_findings.json"
            ),
            key=_doc_sort_key,
        )
        if cached_files:
            results = {
                path.stem: json.loads(path.read_text(encoding="utf-8"))
                for path in cached_files
            }
            return prefix, results

    raise FileNotFoundError(
        f"No packet PDFs in {search_dir} or cached extractions in {CACHE_DIR} for '{prefix}'"
    )


def compare_and_save(folder_prefix: str) -> tuple[str, list[dict[str, Any]], Path]:
    """Compare a packet's extractions and save findings to cache/<prefix>_findings.json."""
    prefix, extractions = load_packet_extractions(folder_prefix)
    findings = compare_packet(extractions)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = CACHE_DIR / f"{prefix}_findings.json"
    out_path.write_text(
        json.dumps(findings, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return prefix, findings, out_path


def format_findings_report(packet_name: str, findings: list[dict[str, Any]]) -> str:
    """Format comparison findings with mismatches first, then needs_review, then ok count."""
    mismatches = [f for f in findings if f.get("status") == "mismatch"]
    needs_review = [f for f in findings if f.get("status") == "needs_review"]
    ok_count = sum(1 for f in findings if f.get("status") == "ok")

    lines = [f"Packet: {packet_name}"]

    def append_group(title: str, group: list[dict[str, Any]]) -> None:
        lines.append(f"{title} ({len(group)}):")
        if not group:
            lines.append("  none")
            return
        for item in group:
            lines.append(f"  - [{item['status'].upper()}] {item['field']}: {item['reason']}")
            for doc_key, ref in item.get("values", {}).items():
                if ref is None:
                    lines.append(f"      {doc_key}: -")
                else:
                    loc = ref.get("location_hint") or "-"
                    page = ref.get("page")
                    lines.append(
                        f"      {doc_key}: {ref.get('raw_text')} (page {page}, {loc})"
                    )

    append_group("Mismatches", mismatches)
    append_group("Needs review", needs_review)
    lines.append(f"OK fields: {ok_count}")
    return "\n".join(lines)


def format_summary_table(
    packet_name: str, results: dict[str, dict[str, Any]]
) -> str:
    """Format a side-by-side summary table for extracted packet documents."""
    doc_names = list(results.keys())
    headers = ["Field", *doc_names]
    rows = [
        [label, *(_field_display(results[doc], field) for doc in doc_names)]
        for field, label in SUMMARY_FIELDS
    ]

    widths = [
        max(len(headers[col]), *(len(row[col]) for row in rows))
        for col in range(len(headers))
    ]

    def format_row(cells: list[str]) -> str:
        return "| " + " | ".join(
            cell.ljust(widths[idx]) for idx, cell in enumerate(cells)
        ) + " |"

    separator = "|-" + "-|-".join("-" * width for width in widths) + "-|"
    lines = [
        f"Packet: {packet_name}",
        format_row(headers),
        separator,
        *(format_row(row) for row in rows),
    ]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for auditor.run."""
    parser = argparse.ArgumentParser(
        prog="python -m auditor.run",
        description="Run extraction and audit workflows on tea export packets.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract_parser = subparsers.add_parser(
        "extract",
        help="Extract all PDFs for one or more packet prefixes.",
    )
    extract_parser.add_argument(
        "folder_prefix",
        nargs="+",
        help="Filename prefix of the packet PDFs in samples/ (e.g. p01).",
    )

    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare extracted fields across documents in one or more packets.",
    )
    compare_parser.add_argument(
        "folder_prefix",
        nargs="+",
        help="Filename prefix of the packet (e.g. p01).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "extract":
        for idx, prefix in enumerate(args.folder_prefix):
            if idx > 0:
                print()
            results = extract_packet(prefix)
            print(format_summary_table(prefix, results))
        return 0

    if args.command == "compare":
        for idx, prefix in enumerate(args.folder_prefix):
            if idx > 0:
                print()
            packet_name, findings, out_path = compare_and_save(prefix)
            print(format_findings_report(packet_name, findings))
            print(f"Saved findings to {out_path}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
