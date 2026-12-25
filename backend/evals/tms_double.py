"""An in-process TMS for the eval harness, served through httpx2.MockTransport.

It keeps the sandbox's documented and observed behaviour (docs/03-tms-api.md) in
memory, so a replay runs the real TmsClient, write guards and outbox unchanged.
Only what our client reaches: the shipment read, the pincode check, the five writes.

Like the sandbox, it double-books, reverses an RTO and sends a second payment link if
asked: only our guards stop that. Where the sandbox's behaviour is unknown it is
simple and said so: every 6-digit pincode is valid and served, a reused key replays
only a successful answer, and there are no random 5xx (the client's retries are
tested on their own).
"""

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx2

from app.integrations.tms.client import TmsClient
from app.integrations.tms.rate_limiter import Priority

BASE_URL = "https://tms-double.eval.invalid"
# The link's shape as observed (docs/03): the TMS "sends" it to the customer.
PAYMENT_LINK_BASE = "https://pay.dellivery.example/"
INITIAL_LINE1 = "Address on file"
INITIAL_PINCODE = "560001"

_SHIPMENT = re.compile(r"/v1/shipments/(?P<awb>[A-Za-z0-9]+)")
_WRITE = re.compile(r"/v1/shipments/(?P<awb>[A-Za-z0-9]+)/(?P<endpoint>[a-z-]+)")
_PINCODE = re.compile(r"/v1/pincodes/(?P<pincode>[0-9]+)")
_SIX_DIGITS = re.compile(r"[0-9]{6}")
_STATE_KEYS = (
    "awb",
    "status",
    "next_attempt",
    "address",
    "payment_mode",
    "payment_link",
    "opted_out",
)


@dataclass(frozen=True)
class Write:
    awb: str
    endpoint: str
    payload: dict[str, Any]


class NoLimit:
    """The double has no rate limit, so the replay never waits for one."""

    async def acquire(self, priority: Priority) -> None:
        return None

    async def pause(self, seconds: float) -> None:
        return None


class TmsDouble:
    def __init__(self) -> None:
        self._shipments: dict[str, dict[str, Any]] = {}
        self._answers: dict[str, dict[str, Any]] = {}
        self.writes: list[Write] = []

    def add_shipment(
        self, awb: str, *, city: str, payment_mode: str, cod_amount: int, brand: str = "Eval Brand"
    ) -> None:
        self._shipments[awb] = {
            "awb": awb,
            "status": "NDR",
            "next_attempt": None,
            "address": {"line1": INITIAL_LINE1, "city": city, "pincode": INITIAL_PINCODE},
            "payment_mode": payment_mode,
            "payment_link": None,
            "opted_out": False,
            "brand": brand,
            "cod_amount": cod_amount,
        }

    def client(self) -> TmsClient:
        http = httpx2.AsyncClient(base_url=BASE_URL, transport=httpx2.MockTransport(self))
        return TmsClient(http, NoLimit(), max_attempts=1)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if request.method == "GET":
            if found := _PINCODE.fullmatch(path):
                return _ok(self._pincode(found["pincode"]))
            if found := _SHIPMENT.fullmatch(path):
                return self._read(found["awb"])
        if request.method == "POST" and (found := _WRITE.fullmatch(path)):
            key = request.headers.get("Idempotency-Key", "")
            if key in self._answers:
                return _ok(self._answers[key])  # a reused key replays the old answer (OBS)
            payload = json.loads(request.content or b"{}")
            response = self._write(found["awb"], found["endpoint"], payload)
            if response.status_code == httpx2.codes.OK:
                self._answers[key] = response.json()
            return response
        return _error(404, "NOT_FOUND")

    def _pincode(self, pincode: str) -> dict[str, Any]:
        valid = _SIX_DIGITS.fullmatch(pincode) is not None
        return {"pincode": pincode, "valid": valid, "serviceable": valid}

    def _read(self, awb: str) -> httpx2.Response:
        shipment = self._shipments.get(awb)
        if shipment is None:
            return _error(404, "NOT_FOUND")
        body = shipment | {"timeline": []}
        if body["payment_link"] is None:
            del body["payment_link"]  # absent until a prepaid switch (OBS)
        return _ok(body)

    def _write(self, awb: str, endpoint: str, payload: dict[str, Any]) -> httpx2.Response:
        shipment = self._shipments.get(awb)
        if shipment is None:
            return _error(404, "NOT_FOUND")
        match endpoint:
            case "reattempt":
                if shipment["opted_out"]:
                    return _error(409, "OPTED_OUT")
                shipment["status"] = "REATTEMPT_SCHEDULED"
                shipment["next_attempt"] = {"date": payload["date"], "slot": payload["slot"]}
            case "address":
                address = {
                    "line1": payload["line1"],
                    "city": payload.get("city", shipment["address"]["city"]),
                    "pincode": payload["pincode"],
                }
                if "landmark" in payload:
                    address["landmark"] = payload["landmark"]
                shipment["address"] = address
            case "payment-mode":
                shipment["payment_mode"] = "PREPAID_PENDING"
                shipment["payment_link"] = PAYMENT_LINK_BASE + awb
            case "rto":
                shipment["status"] = "RTO_CONFIRMED"
            case "opt-out":
                shipment["opted_out"] = True
            case _:
                return _error(404, "NOT_FOUND")
        self.writes.append(Write(awb=awb, endpoint=endpoint, payload=payload))
        return _ok({key: shipment[key] for key in _STATE_KEYS})


def _ok(body: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(httpx2.codes.OK, json=body)


def _error(status: int, code: str) -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"code": code, "message": "eval double"}})
