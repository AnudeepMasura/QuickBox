"""The eval harness's in-process TMS, driven through the real TmsClient.

It must answer like the sandbox's documented and observed behaviour (docs/03-tms-api.md),
so the replay exercises our client, guards and outbox unchanged.
"""

import datetime as dt

import pytest

from app.integrations.tms.errors import TmsRejectedError
from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    RtoRequest,
    Slot,
)
from evals.tms_double import TmsDouble, Write

pytestmark = pytest.mark.anyio

AWB = "EVAL00000001"
DAY = dt.date(2026, 12, 24)


@pytest.fixture
def double() -> TmsDouble:
    tms = TmsDouble()
    tms.add_shipment(AWB, city="Pune", payment_mode="COD", cod_amount=899)
    return tms


async def test_a_new_shipment_reads_as_an_open_ndr(double: TmsDouble) -> None:
    shipment = await double.client().get_shipment(AWB)

    assert (shipment.status, shipment.payment_mode, shipment.opted_out) == ("NDR", "COD", False)
    assert shipment.next_attempt is None and shipment.payment_link is None


async def test_an_unknown_shipment_is_not_found(double: TmsDouble) -> None:
    with pytest.raises(TmsRejectedError) as raised:
        await double.client().get_shipment("EVAL99999999")

    assert (raised.value.status_code, raised.value.code) == (404, "NOT_FOUND")


async def test_a_six_digit_pincode_is_valid_and_served(double: TmsDouble) -> None:
    check = await double.client().check_pincode("560001")

    assert (check.valid, check.serviceable) == (True, True)


async def test_a_reattempt_is_booked_and_recorded(double: TmsDouble) -> None:
    request = ReattemptRequest(date=DAY, slot=Slot.EVENING)

    state = await double.client().write(AWB, request, idempotency_key="key-1")

    assert state.status == "REATTEMPT_SCHEDULED"
    assert state.next_attempt is not None
    assert (state.next_attempt.date, state.next_attempt.slot) == (DAY, Slot.EVENING)
    assert double.writes == [Write(awb=AWB, endpoint="reattempt", payload=request.payload())]


async def test_a_reused_key_replays_the_first_answer_and_changes_nothing(
    double: TmsDouble,
) -> None:
    client = double.client()
    first = await client.write(
        AWB, ReattemptRequest(date=DAY, slot=Slot.MORNING), idempotency_key="key-1"
    )

    again = await client.write(AWB, RtoRequest(), idempotency_key="key-1")

    assert again == first
    assert [write.endpoint for write in double.writes] == ["reattempt"]
    assert (await client.get_shipment(AWB)).status == "REATTEMPT_SCHEDULED"


async def test_an_address_write_replaces_the_address(double: TmsDouble) -> None:
    request = AddressRequest(line1="Flat 2, New Street", landmark="Near the park", pincode="799034")

    state = await double.client().write(AWB, request, idempotency_key="key-1")

    assert (state.address.line1, state.address.landmark, state.address.pincode) == (
        "Flat 2, New Street",
        "Near the park",
        "799034",
    )
    assert state.status == "NDR"  # an address write books no re-attempt (OBS)


async def test_a_prepaid_switch_sends_a_payment_link(double: TmsDouble) -> None:
    client = double.client()

    await client.write(AWB, PaymentModeRequest(), idempotency_key="key-1")

    shipment = await client.get_shipment(AWB)
    assert shipment.payment_mode == "PREPAID_PENDING" and shipment.payment_link is not None


async def test_an_rto_confirms_the_return(double: TmsDouble) -> None:
    state = await double.client().write(AWB, RtoRequest(), idempotency_key="key-1")

    assert state.status == "RTO_CONFIRMED"


async def test_an_opted_out_shipment_refuses_a_reattempt(double: TmsDouble) -> None:
    client = double.client()
    await client.write(AWB, OptOutRequest(), idempotency_key="key-1")

    with pytest.raises(TmsRejectedError) as raised:
        await client.write(
            AWB, ReattemptRequest(date=DAY, slot=Slot.EVENING), idempotency_key="key-2"
        )

    assert (raised.value.status_code, raised.value.code) == (409, "OPTED_OUT")
    assert (await client.get_shipment(AWB)).opted_out is True
