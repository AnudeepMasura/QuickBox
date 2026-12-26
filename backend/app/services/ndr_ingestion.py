"""NDR ingestion: feed items become cases, once each (R-03).

Runs on every poll, so one bad item must never stop the rest. Nothing here logs
NDR contents: they carry phone numbers and addresses.
"""

import uuid
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.schemas import TmsNdr
from app.repositories.cases import CaseRepository
from app.schemas.cases import NewCase
from app.security.pii import evaluation_phone_domain, hash_phone

# The evaluator's cases have NDR ids of their own namespace, so one can never claim an
# id before the feed delivers it (the real NDR would then look known and be dropped).
EVALUATION_NDR_PREFIX = "eval:"


def new_case_from_ndr(
    ndr: TmsNdr, *, pii_hash_key: SecretStr, eval_tenant_id: uuid.UUID | None = None
) -> NewCase:
    """The case to store for an NDR: phone as an HMAC, no address (docs/05-data-model.md).

    Raises ValueError (pydantic's ValidationError is one) if the NDR cannot be
    a case; the message never contains the offending value.

    `eval_tenant_id`: an evaluator's NDR, read with that tenant's own TMS key (Phase 15).
    Its NDR id is new for every case (an evaluator may run a shipment again after its
    conversation ended) and its phone is hashed in the tenant's own domain.
    """
    is_evaluation = eval_tenant_id is not None
    return NewCase(
        tms_ndr_id=f"{EVALUATION_NDR_PREFIX}{uuid.uuid4().hex}" if is_evaluation else ndr.ndr_id,
        awb=ndr.awb,
        brand=ndr.brand,
        reason_code=ndr.reason_code,
        courier_remark=ndr.courier_remark,
        attempt_no=ndr.attempt_no,
        attempted_at=ndr.attempted_at,
        payment_mode=ndr.payment_mode,
        cod_amount_inr=ndr.cod_amount,
        city=ndr.address.city,
        preferred_language=ndr.customer.preferred_language,
        customer_name=ndr.customer.name,
        customer_phone_hash=hash_phone(
            ndr.customer.phone,
            pii_hash_key,
            domain=evaluation_phone_domain(eval_tenant_id) if eval_tenant_id else b"",
        ),
        is_evaluation=is_evaluation,
        eval_tenant_id=eval_tenant_id,
    )


class IngestResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    created: int = 0
    known: int = 0  # already a case: polling sees every open NDR again and again
    skipped: int = 0  # could not become a case (e.g. no valid phone): needs a look

    def __add__(self, other: "IngestResult") -> "IngestResult":
        return IngestResult(
            created=self.created + other.created,
            known=self.known + other.known,
            skipped=self.skipped + other.skipped,
        )


class NdrIngestionService:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, pii_hash_key: SecretStr
    ) -> None:
        self._sessions = sessions
        self._pii_hash_key = pii_hash_key

    async def ingest(self, ndrs: Sequence[TmsNdr]) -> IngestResult:
        """Store the feed NDRs not seen before. One transaction for the whole batch."""
        new_cases: list[NewCase] = []
        for ndr in ndrs:
            try:
                new_cases.append(new_case_from_ndr(ndr, pii_hash_key=self._pii_hash_key))
            except ValueError:
                continue
        created = 0
        async with self._sessions.begin() as session:
            cases = CaseRepository(session)
            for new_case in new_cases:
                _, was_created = await cases.add_if_new(new_case)
                created += was_created
        return IngestResult(
            created=created,
            known=len(new_cases) - created,
            skipped=len(ndrs) - len(new_cases),
        )
