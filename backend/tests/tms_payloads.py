"""Synthetic TMS response bodies, shaped exactly like the OBS shapes in docs/03-tms-api.md.

Every value is made up. Never paste a real TMS response in here: they carry
customer names, phones and addresses.
"""

from typing import Any

SYNTHETIC_AWB = "TST0A00000001"
OTHER_AWB = "TST0A00000002"
SYNTHETIC_NDR_ID = "TSN0A0000001"
SYNTHETIC_NAME = "Synthetic Customer"
SYNTHETIC_PHONE = "9800000001"
SYNTHETIC_LINE1 = "Flat 1, Test Street"
SYNTHETIC_PINCODE = "560001"


def address(**overrides: Any) -> dict[str, Any]:
    return {"line1": SYNTHETIC_LINE1, "city": "Bengaluru", "pincode": SYNTHETIC_PINCODE} | overrides


def ndr(**overrides: Any) -> dict[str, Any]:
    return {
        "ndr_id": SYNTHETIC_NDR_ID,
        "awb": SYNTHETIC_AWB,
        "brand": "Test Brand",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "Phone switched off, no answer at door",
        "attempt_no": 2,
        "attempted_at": "2026-12-19T19:31:55.574Z",
        "payment_mode": "COD",
        "cod_amount": 399,
        "customer": {"name": SYNTHETIC_NAME, "phone": SYNTHETIC_PHONE, "preferred_language": None},
        "address": address(),
        "items": [{"sku": "SKU0001", "name": "Test Item", "qty": 1}],
    } | overrides


def ndr_page(
    items: list[dict[str, Any]],
    *,
    page: int = 1,
    total: int | None = None,
    next_page: int | None = None,
) -> dict[str, Any]:
    return {
        "data": items,
        "page": page,
        "per_page": 50,
        "total": len(items) if total is None else total,
        "next_page": next_page,
    }


def shipment_state(**overrides: Any) -> dict[str, Any]:
    """The body every write endpoint returns."""
    return {
        "awb": SYNTHETIC_AWB,
        "status": "NDR",
        "next_attempt": None,
        "address": address(),
        "payment_mode": "COD",
        "payment_link": None,
        "opted_out": False,
    } | overrides


def scheduled(date: str, slot: str, **overrides: Any) -> dict[str, Any]:
    return shipment_state(
        status="REATTEMPT_SCHEDULED", next_attempt={"date": date, "slot": slot}, **overrides
    )


def shipment(**overrides: Any) -> dict[str, Any]:
    """GET /v1/shipments/{awb}: no payment_link key until a prepaid switch (OBS)."""
    body = shipment_state() | {
        "brand": "Test Brand",
        "cod_amount": 399,
        "timeline": [
            {
                "at": "2026-12-19T19:31:55.574Z",
                "event": "DELIVERY_FAILED",
                "detail": "CUSTOMER_NOT_REACHABLE",
            }
        ],
    }
    del body["payment_link"]
    return body | overrides


def error(code: str, message: str = "synthetic message") -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}
