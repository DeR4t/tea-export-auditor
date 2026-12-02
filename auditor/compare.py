"""Cross-document comparison logic for extracted tea export paperwork."""

from __future__ import annotations

import difflib
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

DOC_TYPE_INVOICE = "commercial_invoice"
DOC_TYPE_PACKING_LIST = "packing_list"
DOC_TYPE_BILL_OF_LADING = "bill_of_lading"

_DOC_TYPE_LABELS = {
    DOC_TYPE_INVOICE: "invoice",
    DOC_TYPE_PACKING_LIST: "packing list",
    DOC_TYPE_BILL_OF_LADING: "bill of lading",
}

_UNIT_CURRENCY_RE = re.compile(
    r"(?:us\$|\$|€|£|¥|₹|"
    r"\b(?:usd|eur|gbp|lkr|inr|rs|kgs?|grams?|g|packs?|cartons?|ctns?|pcs|pieces?|units?|bags?|boxes?)\b\.?)",
    re.IGNORECASE,
)
_COMPANY_REPLACEMENTS = {
    "limited": "ltd",
    "private": "pvt",
    "incorporated": "inc",
    "corporation": "corp",
    "company": "co",
}
_DATE_FORMATS = (
    "%d %B %Y",
    "%d %b %Y",
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%B %d, %Y",
    "%b %d, %Y",
)

# Fields compared at packet level and which doc types are expected to contain them.
EXPECTED_DOC_TYPES: dict[str, tuple[str, ...]] = {
    "consignee_name": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "port_of_loading": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "port_of_discharge": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "vessel_and_voyage": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "total_quantity": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "total_packages": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "total_net_weight": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST),
    "total_gross_weight": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
    "total_value": (DOC_TYPE_INVOICE,),
    "document_date": (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING),
}

_PACKAGE_UNITS = {"carton", "cartons", "ctn", "ctns", "box", "boxes", "package", "packages", "pkg", "pkgs", "bag", "bags"}


def _infer_doc_type(doc_key: str, doc: dict[str, Any]) -> str:
    doc_type = doc.get("doc_type")
    if doc_type in (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST, DOC_TYPE_BILL_OF_LADING):
        return str(doc_type)
    lowered = doc_key.lower()
    if "invoice" in lowered:
        return DOC_TYPE_INVOICE
    if "packing" in lowered:
        return DOC_TYPE_PACKING_LIST
    if "lading" in lowered or "b_l" in lowered or lowered.endswith("bl"):
        return DOC_TYPE_BILL_OF_LADING
    return str(doc_type or "other")


def _field_ref(field_obj: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(field_obj, dict):
        return None
    raw_text = field_obj.get("raw_text")
    if raw_text is None or not str(raw_text).strip():
        return None
    return {
        "raw_text": str(raw_text),
        "page": field_obj.get("page"),
        "location_hint": field_obj.get("location_hint"),
    }


def _is_unreliable(field_obj: dict[str, Any] | None) -> bool:
    if not isinstance(field_obj, dict):
        return False
    if field_obj.get("legible") is False:
        return True
    confidence = field_obj.get("confidence")
    return confidence is not None and float(confidence) < 0.6


def _unreliable_reason(doc_keys: list[str], field_name: str) -> str:
    joined = ", ".join(doc_keys)
    return f"{field_name} has low confidence or illegible text in {joined}."


def normalize_number(raw_text: str) -> Decimal | None:
    """Strip commas, currency symbols, and units, then parse as Decimal."""
    cleaned = raw_text.replace(",", " ")
    cleaned = _UNIT_CURRENCY_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", "", cleaned)
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def normalize_company_name(raw_text: str) -> str:
    """Lowercase, strip punctuation, and canonicalize Ltd/Limited and Pvt/Private."""
    text = raw_text.lower().replace("'", "").replace("\u2019", "")
    text = re.sub(r"[^\w\s]", " ", text)
    tokens = [_COMPANY_REPLACEMENTS.get(tok, tok) for tok in text.split()]
    return " ".join(tokens)


def normalize_port_name(raw_text: str) -> str:
    """Lowercase port name and ignore any trailing country suffix after a comma."""
    port_part = raw_text.split(",", 1)[0].lower()
    port_part = re.sub(r"\bport\s+of\b", " ", port_part)
    port_part = re.sub(r"\bport\b", " ", port_part)
    port_part = re.sub(r"[^\w\s]", " ", port_part)
    return " ".join(port_part.split())


def normalize_vessel(raw_text: str) -> str:
    """Normalize vessel and voyage formatting."""
    text = raw_text.lower()
    text = re.sub(r"\bm\s*\.?\s*v\.?\b", "mv", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def normalize_description(raw_text: str) -> str:
    """Normalize a line-item description for matching."""
    text = raw_text.lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def parse_date(raw_text: str) -> date | None:
    """Parse common export document date strings into a date object."""
    cleaned = " ".join(raw_text.strip().split())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _format_decimal(value: Decimal) -> str:
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _make_finding(
    field: str,
    status: str,
    values: dict[str, dict[str, Any] | None],
    reason: str,
) -> dict[str, Any]:
    return {
        "field": field,
        "status": status,
        "values": values,
        "reason": " ".join(reason.split()),
    }


def _digit_signature(text: str) -> tuple[str, ...]:
    """Digit groups in a value, e.g. voyage numbers. Different digits are never 'wording'."""
    return tuple(re.findall(r"\d+", text))


def _check_name_field(
    field: str,
    docs_by_key: dict[str, dict[str, Any]],
    doc_types: dict[str, str],
    normalizer: Any,
) -> dict[str, Any]:
    expected_types = EXPECTED_DOC_TYPES[field]
    values = {key: _field_ref(doc.get(field)) for key, doc in docs_by_key.items()}

    unreliable = [
        key
        for key, doc in docs_by_key.items()
        if values[key] is not None and _is_unreliable(doc.get(field))
    ]
    if unreliable:
        return _make_finding(field, "needs_review", values, _unreliable_reason(unreliable, field))

    missing_expected = [
        key
        for key in docs_by_key
        if doc_types[key] in expected_types and values[key] is None
    ]
    if missing_expected:
        return _make_finding(
            field,
            "needs_review",
            values,
            f"{field} is missing in {', '.join(missing_expected)}.",
        )

    present_keys = [key for key in docs_by_key if values[key] is not None]
    norm_values = {key: normalizer(values[key]["raw_text"]) for key in present_keys}
    unique_norms = list(dict.fromkeys(norm_values.values()))

    if len(unique_norms) <= 1:
        sample = values[present_keys[0]]["raw_text"] if present_keys else "-"
        return _make_finding(
            field,
            "ok",
            values,
            f"{field} matches across documents ({sample}).",
        )

    min_ratio = min(
        difflib.SequenceMatcher(None, unique_norms[i], unique_norms[j]).ratio()
        for i in range(len(unique_norms))
        for j in range(i + 1, len(unique_norms))
    )
    summary = "; ".join(f"{k}: '{values[k]['raw_text']}'" for k in present_keys)
    if len({_digit_signature(n) for n in unique_norms}) > 1:
        return _make_finding(
            field,
            "mismatch",
            values,
            f"{field} differs in its numbers, not just wording ({summary}).",
        )
    if min_ratio > 0.85:
        return _make_finding(
            field,
            "needs_review",
            values,
            f"{field} has minor wording differences ({summary}).",
        )
    return _make_finding(
        field,
        "mismatch",
        values,
        f"{field} does not match across documents ({summary}).",
    )


def _check_numeric_field(
    field: str,
    docs_by_key: dict[str, dict[str, Any]],
    doc_types: dict[str, str],
    other_weight_values: dict[str, Decimal] | None = None,
    other_weight_label: str = "",
) -> dict[str, Any]:
    expected_types = EXPECTED_DOC_TYPES[field]
    values = {key: _field_ref(doc.get(field)) for key, doc in docs_by_key.items()}

    unreliable = [
        key
        for key, doc in docs_by_key.items()
        if values[key] is not None and _is_unreliable(doc.get(field))
    ]
    if unreliable:
        return _make_finding(field, "needs_review", values, _unreliable_reason(unreliable, field))

    missing_expected = [
        key
        for key in docs_by_key
        if doc_types[key] in expected_types and values[key] is None
    ]
    if missing_expected:
        return _make_finding(
            field,
            "needs_review",
            values,
            f"{field} is missing in {', '.join(missing_expected)}.",
        )

    present_keys = [key for key in docs_by_key if values[key] is not None]
    parsed: dict[str, Decimal] = {}
    unparseable: list[str] = []
    for key in present_keys:
        num = normalize_number(values[key]["raw_text"])
        if num is None:
            unparseable.append(key)
        else:
            parsed[key] = num

    if unparseable:
        return _make_finding(
            field,
            "needs_review",
            values,
            f"{field} could not be parsed as a number in {', '.join(unparseable)}.",
        )

    unique_nums = list(dict.fromkeys(parsed.values()))
    if len(unique_nums) <= 1:
        display = _format_decimal(unique_nums[0]) if unique_nums else "-"
        return _make_finding(
            field,
            "ok",
            values,
            f"{field} matches across documents ({display}).",
        )

    if other_weight_values:
        for key, num in parsed.items():
            other_same = [ok_k for ok_k, ok_v in other_weight_values.items() if ok_v == num]
            other_own = [pk for pk, pv in parsed.items() if pk != key and pv != num]
            if other_same and other_own:
                return _make_finding(
                    field,
                    "mismatch",
                    values,
                    (
                        f"possible net/gross confusion: {key} {field} ({values[key]['raw_text']}) "
                        f"equals {other_weight_label} on {', '.join(other_same)} instead of "
                        f"{values[other_own[0]]['raw_text']}."
                    ),
                )

    summary = ", ".join(f"{k}={values[k]['raw_text']}" for k in present_keys)
    return _make_finding(
        field,
        "mismatch",
        values,
        f"{field} differs across documents ({summary}).",
    )


def _check_document_dates(
    docs_by_key: dict[str, dict[str, Any]],
    doc_types: dict[str, str],
) -> dict[str, Any]:
    field = "document_date"
    expected_types = EXPECTED_DOC_TYPES[field]
    values = {key: _field_ref(doc.get(field)) for key, doc in docs_by_key.items()}

    unreliable = [
        key
        for key, doc in docs_by_key.items()
        if values[key] is not None and _is_unreliable(doc.get(field))
    ]
    if unreliable:
        return _make_finding(field, "needs_review", values, _unreliable_reason(unreliable, field))

    missing_expected = [
        key
        for key in docs_by_key
        if doc_types[key] in expected_types and values[key] is None
    ]
    if missing_expected:
        return _make_finding(
            field,
            "needs_review",
            values,
            f"{field} is missing in {', '.join(missing_expected)}.",
        )

    parsed_dates: dict[str, date] = {}
    unparseable: list[str] = []
    for key in docs_by_key:
        if values[key] is None:
            continue
        dt = parse_date(values[key]["raw_text"])
        if dt is None:
            unparseable.append(key)
        else:
            parsed_dates[key] = dt

    if unparseable:
        return _make_finding(
            field,
            "needs_review",
            values,
            f"{field} could not be parsed in {', '.join(unparseable)}.",
        )

    non_bl_keys = [k for k in parsed_dates if doc_types[k] != DOC_TYPE_BILL_OF_LADING]
    bl_keys = [k for k in parsed_dates if doc_types[k] == DOC_TYPE_BILL_OF_LADING]

    non_bl_dates = {parsed_dates[k] for k in non_bl_keys}
    if len(non_bl_dates) > 1:
        summary = ", ".join(f"{k}={values[k]['raw_text']}" for k in non_bl_keys)
        return _make_finding(
            field,
            "mismatch",
            values,
            f"Invoice and packing list dates do not match ({summary}).",
        )

    if non_bl_keys and bl_keys:
        ref_date = next(iter(non_bl_dates))
        for bl_k in bl_keys:
            bl_date = parsed_dates[bl_k]
            if bl_date < ref_date:
                return _make_finding(
                    field,
                    "mismatch",
                    values,
                    (
                        f"Bill of lading date ({values[bl_k]['raw_text']}) is earlier than "
                        f"invoice/packing list date ({values[non_bl_keys[0]]['raw_text']})."
                    ),
                )
            if (bl_date - ref_date).days > 30:
                return _make_finding(
                    field,
                    "needs_review",
                    values,
                    (
                        f"Bill of lading date ({values[bl_k]['raw_text']}) is more than 30 days "
                        f"after invoice/packing list date ({values[non_bl_keys[0]]['raw_text']})."
                    ),
                )

    summary = ", ".join(f"{k}={values[k]['raw_text']}" for k in parsed_dates)
    return _make_finding(
        field,
        "ok",
        values,
        f"Document dates are consistent ({summary}).",
    )


def _line_item_ref(item: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    desc = item.get("description")
    desc_ref = _field_ref(desc)
    parts: list[str] = []
    page = desc_ref["page"] if desc_ref else None
    hint = desc_ref["location_hint"] if desc_ref else None
    if desc_ref:
        parts.append(" ".join(desc_ref["raw_text"].split()))
    for sub in ("quantity", "net_weight", "gross_weight"):
        ref = _field_ref(item.get(sub))
        if ref:
            parts.append(f"{sub}={ref['raw_text']}")
            if page is None:
                page = ref["page"]
            if hint is None:
                hint = ref["location_hint"]
    if not parts:
        return None
    return {"raw_text": "; ".join(parts), "page": page, "location_hint": hint}


def _match_line_items(
    left_items: list[dict[str, Any]],
    right_items: list[dict[str, Any]],
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Match line items greedily by description similarity."""
    candidates: list[tuple[float, int, int]] = []
    for li, l_item in enumerate(left_items):
        l_desc = _field_ref(l_item.get("description"))
        l_norm = normalize_description(l_desc["raw_text"]) if l_desc else ""
        for ri, r_item in enumerate(right_items):
            r_desc = _field_ref(r_item.get("description"))
            r_norm = normalize_description(r_desc["raw_text"]) if r_desc else ""
            if l_norm and r_norm:
                score = difflib.SequenceMatcher(None, l_norm, r_norm).ratio()
            else:
                score = 0.0
            if score >= 0.65:
                candidates.append((score, li, ri))

    candidates.sort(key=lambda entry: (-entry[0], entry[1], entry[2]))
    used_left: set[int] = set()
    used_right: set[int] = set()
    matches: list[tuple[int, int]] = []
    for _, li, ri in candidates:
        if li not in used_left and ri not in used_right:
            used_left.add(li)
            used_right.add(ri)
            matches.append((li, ri))

    matches.sort(key=lambda pair: pair[0])
    unmatched_left = [idx for idx in range(len(left_items)) if idx not in used_left]
    unmatched_right = [idx for idx in range(len(right_items)) if idx not in used_right]
    return matches, unmatched_left, unmatched_right


def _is_explained_by_total_mismatch(
    metric: str,
    doc_items: dict[str, list[dict[str, Any]]],
    docs_by_key: dict[str, dict[str, Any]],
    findings_by_field: dict[str, dict[str, Any]],
    pair_values: dict[str, Decimal],
) -> str | None:
    """Return total_field name if this line-item delta directly accounts for a total mismatch."""
    total_field_map = {
        "quantity": "total_quantity",
        "net_weight": "total_net_weight",
        "gross_weight": "total_gross_weight",
    }
    total_field = total_field_map.get(metric)
    if not total_field:
        return None
    total_finding = findings_by_field.get(total_field)
    if not total_finding or total_finding["status"] != "mismatch":
        return None

    # Verify each compared doc's line items sum to its total_* and deltas match.
    totals: dict[str, Decimal] = {}
    for key, items in doc_items.items():
        total_ref = _field_ref(docs_by_key[key].get(total_field))
        if not total_ref:
            return None
        total_num = normalize_number(total_ref["raw_text"])
        if total_num is None:
            return None
        item_nums: list[Decimal] = []
        for item in items:
            ref = _field_ref(item.get(metric))
            if not ref:
                return None
            num = normalize_number(ref["raw_text"])
            if num is None:
                return None
            item_nums.append(num)
        if sum(item_nums, Decimal("0")) != total_num:
            return None
        totals[key] = total_num

    keys = list(pair_values.keys())
    if len(keys) < 2:
        return None
    base = keys[0]
    for other in keys[1:]:
        if (pair_values[other] - pair_values[base]) != (totals[other] - totals[base]):
            return None
    return total_field


def _check_line_items(
    docs_by_key: dict[str, dict[str, Any]],
    doc_types: dict[str, str],
    findings_by_field: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare line items across documents that itemize them."""
    findings: list[dict[str, Any]] = []
    itemized_keys = [
        key
        for key in docs_by_key
        if doc_types[key] in (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST)
    ]
    if not itemized_keys:
        return findings

    doc_items = {
        key: docs_by_key[key].get("line_items") or []
        for key in itemized_keys
    }
    empty_docs = [key for key, items in doc_items.items() if not items]
    if empty_docs:
        values = {key: None for key in docs_by_key}
        return [
            _make_finding(
                "line_items",
                "needs_review",
                values,
                f"line_items is empty in {', '.join(empty_docs)}.",
            )
        ]

    # Also validate B/L line item legibility and optionally include it when 1-to-1 itemized.
    bl_keys = [k for k in docs_by_key if doc_types[k] == DOC_TYPE_BILL_OF_LADING]
    for bl_k in bl_keys:
        for bl_item in docs_by_key[bl_k].get("line_items") or []:
            for sub in ("description", "quantity", "net_weight", "gross_weight"):
                if _is_unreliable(bl_item.get(sub)):
                    values = {k: _line_item_ref(bl_item) if k == bl_k else None for k in docs_by_key}
                    findings.append(
                        _make_finding(
                            "line_items",
                            "needs_review",
                            values,
                            _unreliable_reason([bl_k], f"line_items.{sub}"),
                        )
                    )
                    return findings

    if len(itemized_keys) == 1:
        single_key = itemized_keys[0]
        for idx, item in enumerate(doc_items[single_key], start=1):
            values = {k: _line_item_ref(item) if k == single_key else None for k in docs_by_key}
            findings.append(
                _make_finding(
                    f"line_items[{idx}]",
                    "ok",
                    values,
                    f"Line item {idx} extracted cleanly from {single_key}.",
                )
            )
        return findings

    anchor_key = itemized_keys[0]
    other_key = itemized_keys[1]
    matches, unmatched_a, unmatched_b = _match_line_items(
        doc_items[anchor_key], doc_items[other_key]
    )

    # Check if B/L has matching itemized lines (same count as anchor and not consolidated).
    bl_matches: dict[int, tuple[str, dict[str, Any]]] = {}
    if len(bl_keys) == 1:
        bl_k = bl_keys[0]
        bl_items = docs_by_key[bl_k].get("line_items") or []
        if len(bl_items) == len(doc_items[anchor_key]):
            m_bl, ua_bl, ub_bl = _match_line_items(doc_items[anchor_key], bl_items)
            if not ua_bl and not ub_bl:
                for ai, bi in m_bl:
                    bl_matches[ai] = (bl_k, bl_items[bi])

    for num_idx, (ai, oi) in enumerate(matches, start=1):
        a_item = doc_items[anchor_key][ai]
        o_item = doc_items[other_key][oi]
        pair_docs: dict[str, dict[str, Any]] = {anchor_key: a_item, other_key: o_item}
        if ai in bl_matches:
            bl_k, bl_item = bl_matches[ai]
            pair_docs[bl_k] = bl_item

        item_values = {
            k: _line_item_ref(pair_docs[k]) if k in pair_docs else None
            for k in docs_by_key
        }

        unreliable_keys = [
            k
            for k, item in pair_docs.items()
            if any(_is_unreliable(item.get(sub)) for sub in ("description", "quantity", "net_weight", "gross_weight"))
        ]
        if unreliable_keys:
            findings.append(
                _make_finding(
                    f"line_items[{num_idx}]",
                    "needs_review",
                    item_values,
                    _unreliable_reason(unreliable_keys, f"line_items[{num_idx}]"),
                )
            )
            continue

        item_ok = True
        rolled_into_total = False

        # Compare quantity, net_weight, gross_weight.
        for metric in ("quantity", "net_weight", "gross_weight"):
            # Skip B/L for net_weight, and skip B/L quantity if B/L uses package units (e.g. cartons vs packs).
            metric_docs: list[str] = []
            for k in pair_docs:
                if doc_types[k] == DOC_TYPE_BILL_OF_LADING:
                    if metric == "net_weight":
                        continue
                    if metric == "quantity":
                        bl_unit = _field_ref(pair_docs[k].get("unit"))
                        anchor_unit = _field_ref(a_item.get("unit"))
                        if (
                            bl_unit
                            and anchor_unit
                            and bl_unit["raw_text"].strip().lower() in _PACKAGE_UNITS
                            and anchor_unit["raw_text"].strip().lower() not in _PACKAGE_UNITS
                        ):
                            continue
                metric_docs.append(k)

            metric_values = {
                k: _field_ref(pair_docs[k].get(metric)) if k in metric_docs else None
                for k in docs_by_key
            }
            missing_metric = [
                k
                for k in metric_docs
                if doc_types[k] in (DOC_TYPE_INVOICE, DOC_TYPE_PACKING_LIST)
                and metric_values[k] is None
            ]
            if missing_metric:
                item_ok = False
                findings.append(
                    _make_finding(
                        f"line_items[{num_idx}].{metric}",
                        "needs_review",
                        metric_values,
                        f"line_items[{num_idx}].{metric} is missing in {', '.join(missing_metric)}.",
                    )
                )
                continue

            parsed_metric: dict[str, Decimal] = {}
            bad_parse: list[str] = []
            for k in metric_docs:
                if metric_values[k] is None:
                    continue
                val = normalize_number(metric_values[k]["raw_text"])
                if val is None:
                    bad_parse.append(k)
                else:
                    parsed_metric[k] = val

            if bad_parse:
                item_ok = False
                findings.append(
                    _make_finding(
                        f"line_items[{num_idx}].{metric}",
                        "needs_review",
                        metric_values,
                        f"line_items[{num_idx}].{metric} could not be parsed in {', '.join(bad_parse)}.",
                    )
                )
                continue

            unique_vals = list(dict.fromkeys(parsed_metric.values()))
            if len(unique_vals) <= 1:
                continue

            item_ok = False
            # Check if this mismatch is already captured by the packet total mismatch.
            itemized_metric_vals = {
                k: v for k, v in parsed_metric.items() if k in itemized_keys
            }
            total_field = _is_explained_by_total_mismatch(
                metric,
                doc_items,
                docs_by_key,
                findings_by_field,
                itemized_metric_vals,
            )
            if total_field and len(list(dict.fromkeys(itemized_metric_vals.values()))) > 1:
                rolled_into_total = True
                desc_text = _field_ref(a_item.get("description"))
                label = desc_text["raw_text"] if desc_text else f"item {num_idx}"
                detail = ", ".join(
                    f"{k}={metric_values[k]['raw_text']}" for k in itemized_metric_vals
                )
                findings_by_field[total_field]["reason"] += (
                    f" Line item {num_idx} ('{' '.join(label.split())}') shows {detail}."
                )
                continue

            # Weight-basis check on line items.
            reason = (
                f"line_items[{num_idx}].{metric} differs ("
                + ", ".join(f"{k}={metric_values[k]['raw_text']}" for k in parsed_metric)
                + ")."
            )
            if metric in ("gross_weight", "net_weight"):
                other_m = "net_weight" if metric == "gross_weight" else "gross_weight"
                other_vals: dict[str, Decimal] = {}
                for k in pair_docs:
                    o_ref = _field_ref(pair_docs[k].get(other_m))
                    if o_ref:
                        o_num = normalize_number(o_ref["raw_text"])
                        if o_num is not None:
                            other_vals[k] = o_num
                for k, num in parsed_metric.items():
                    same_other = [ok for ok, ov in other_vals.items() if ov == num]
                    diff_same = [sk for sk, sv in parsed_metric.items() if sk != k and sv != num]
                    if same_other and diff_same:
                        reason = (
                            f"possible net/gross confusion on line_items[{num_idx}]: {k} {metric} "
                            f"({metric_values[k]['raw_text']}) equals {other_m} on {', '.join(same_other)}."
                        )
                        break

            findings.append(
                _make_finding(
                    f"line_items[{num_idx}].{metric}",
                    "mismatch",
                    metric_values,
                    reason,
                )
            )

        if item_ok and not rolled_into_total:
            desc_ref = _field_ref(a_item.get("description"))
            label = " ".join(desc_ref["raw_text"].split()) if desc_ref else f"item {num_idx}"
            findings.append(
                _make_finding(
                    f"line_items[{num_idx}]",
                    "ok",
                    item_values,
                    f"Line item {num_idx} ('{label}') matches on quantity and weights.",
                )
            )

    for idx in unmatched_a:
        item = doc_items[anchor_key][idx]
        values = {k: _line_item_ref(item) if k == anchor_key else None for k in docs_by_key}
        findings.append(
            _make_finding(
                "line_items",
                "needs_review",
                values,
                f"Line item in {anchor_key} could not be matched in {other_key}.",
            )
        )
    for idx in unmatched_b:
        item = doc_items[other_key][idx]
        values = {k: _line_item_ref(item) if k == other_key else None for k in docs_by_key}
        findings.append(
            _make_finding(
                "line_items",
                "needs_review",
                values,
                f"Line item in {other_key} could not be matched in {anchor_key}.",
            )
        )

    return findings


def compare_packet(extractions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare cached extraction JSON dicts for an export packet and return findings."""
    if not extractions:
        return []

    doc_types = {key: _infer_doc_type(key, doc) for key, doc in extractions.items()}

    # Pre-parse net and gross weights for net/gross confusion checks.
    net_weights: dict[str, Decimal] = {}
    gross_weights: dict[str, Decimal] = {}
    for key, doc in extractions.items():
        net_ref = _field_ref(doc.get("total_net_weight"))
        if net_ref and not _is_unreliable(doc.get("total_net_weight")):
            net_num = normalize_number(net_ref["raw_text"])
            if net_num is not None:
                net_weights[key] = net_num
        gross_ref = _field_ref(doc.get("total_gross_weight"))
        if gross_ref and not _is_unreliable(doc.get("total_gross_weight")):
            gross_num = normalize_number(gross_ref["raw_text"])
            if gross_num is not None:
                gross_weights[key] = gross_num

    findings: list[dict[str, Any]] = [
        _check_name_field("consignee_name", extractions, doc_types, normalize_company_name),
        _check_name_field("port_of_loading", extractions, doc_types, normalize_port_name),
        _check_name_field("port_of_discharge", extractions, doc_types, normalize_port_name),
        _check_name_field("vessel_and_voyage", extractions, doc_types, normalize_vessel),
        _check_numeric_field("total_quantity", extractions, doc_types),
        _check_numeric_field("total_packages", extractions, doc_types),
        _check_numeric_field(
            "total_net_weight",
            extractions,
            doc_types,
            other_weight_values=gross_weights,
            other_weight_label="gross weight",
        ),
        _check_numeric_field(
            "total_gross_weight",
            extractions,
            doc_types,
            other_weight_values=net_weights,
            other_weight_label="net weight",
        ),
        _check_numeric_field("total_value", extractions, doc_types),
        _check_document_dates(extractions, doc_types),
    ]

    findings_by_field = {f["field"]: f for f in findings}
    findings.extend(_check_line_items(extractions, doc_types, findings_by_field))
    return findings
