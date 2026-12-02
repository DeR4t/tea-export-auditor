"""Hand-made extraction dicts (same shape as cached Gemini output) for tests that need no API or cache."""

from __future__ import annotations

import copy
from typing import Any


def fld(raw: str | None, page: int = 1, loc: str = "", conf: float = 1.0,
        legible: bool = True, basis: str | None = None) -> dict[str, Any] | None:
    if raw is None:
        return None
    return {"raw_text": raw, "page": page, "location_hint": loc, "basis": basis,
            "confidence": conf, "legible": legible}


def _doc(doc_type: str, number: str, consignee: str, pod: str, qty: str | None,
         packages: str, net: str | None, gross: str, value: str | None,
         certs: list[str]) -> dict[str, Any]:
    return {
        "doc_type": doc_type,
        "document_number": fld(number, loc="Number"),
        "document_date": fld("20 November 2026", loc="Date"),
        "exporter_name": fld("Lanka Leaf Exports (Pvt) Ltd", loc="Exporter"),
        "buyer_name": None,
        "consignee_name": fld(consignee, loc="Consignee"),
        "consignee_address": fld("12 Wharf Lane, London E14 9XX", loc="Consignee"),
        "notify_party": fld("Same as consignee", loc="Notify Party"),
        "incoterm": None,
        "port_of_loading": fld("Colombo, Sri Lanka", loc="Port of Loading"),
        "port_of_discharge": fld(pod, loc="Port of Discharge"),
        "vessel_and_voyage": fld("MV Ocean Star / 026E", loc="Vessel / Voyage"),
        "total_quantity": fld(qty, loc="TOTAL"),
        "total_packages": fld(packages, loc="Total packages"),
        "total_net_weight": fld(net, loc="TOTAL", basis="net"),
        "total_gross_weight": fld(gross, loc="TOTAL", basis="gross"),
        "total_value": fld(value, loc="Total value"),
        "referenced_certificates": [fld(c, loc="Documents referenced") for c in certs],
        "line_items": [],
    }


def _lines(doc_type: str, lot2_qty: str = "6,000") -> list[dict[str, Any]]:
    """Two line items, as on the sample invoice and packing list."""
    rows = [
        ("Ceylon Black Tea, plain, 100 g retail packs, HS 0902.30", "12,000", "1,200.00", "1,450.00", "1.80", "21,600.00"),
        ("Ceylon Black Tea, plain, 100 g retail packs (second lot, BOP grade)", lot2_qty, "600.00", "725.00", "1.90", "11,400.00"),
    ]
    items = []
    for desc, qty, net, gross, price, total in rows:
        item = {
            "description": fld(desc, loc="Description of goods"),
            "quantity": fld(qty, loc="Qty"),
            "unit": fld("packs", loc="Qty"),
            "net_weight": fld(net, loc="Net wt (kg)", basis="net"),
            "gross_weight": fld(gross, loc="Gross wt (kg)", basis="gross"),
            "unit_price": fld(price, loc="Unit price") if doc_type == "commercial_invoice" else None,
            "line_total": fld(total, loc="Amount") if doc_type == "commercial_invoice" else None,
        }
        items.append(item)
    return items


CERTS = ["Certificate of Origin No. CO-2026-55120", "Tea Board Export Permit No. TB/EX/2026/3391"]


def clean_packet() -> dict[str, dict[str, Any]]:
    """A packet where all three documents agree (like p01)."""
    packet = {
        "x_invoice": _doc("commercial_invoice", "LLE/2026/0142", "Thames Tea Traders Ltd",
                          "Felixstowe, United Kingdom", "18,000", "750 cartons", "1,800.00",
                          "2,175.00", "USD 33,000.00", CERTS),
        "x_packing_list": _doc("packing_list", "PL/2026/0142", "Thames Tea Traders Ltd",
                               "Felixstowe, United Kingdom", "18,000", "750 cartons",
                               "1,800.00", "2,175.00", None, []),
        "x_bill_of_lading": _doc("bill_of_lading", "OSL-CMB-260412", "Thames Tea Traders Ltd",
                                 "Felixstowe, United Kingdom", "18,000", "750", None,
                                 "2,175.00 kg", None, []),
    }
    packet["x_invoice"]["line_items"] = _lines("commercial_invoice")
    packet["x_packing_list"]["line_items"] = _lines("packing_list")
    return packet


def error_packet() -> dict[str, dict[str, Any]]:
    """A packet with the three seeded errors from the answer key (like p02)."""
    packet = copy.deepcopy(clean_packet())
    packet["x_packing_list"]["total_quantity"] = fld("17,800", loc="TOTAL")
    packet["x_packing_list"]["line_items"] = _lines("packing_list", lot2_qty="5,800")
    bl = packet["x_bill_of_lading"]
    bl["consignee_name"] = fld("Thames Tea Traders Limited", loc="Consignee")
    bl["port_of_discharge"] = fld("Southampton, United Kingdom", loc="Port of Discharge")
    bl["total_gross_weight"] = fld("1,800.00 kg", loc="Gross weight", basis="gross")
    return packet
