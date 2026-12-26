"""NDR ingestion: feed items become cases, once each (R-03).

Runs on every poll, so one bad item must never stop the rest. Nothing here logs
NDR contents: they carry phone numbers and addresses.
"""

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.schemas import TmsNdr
from app.repositories.cases import CaseRepository
from app.schemas.cases import NewCase
from app.security.pii import EVALUATION_PHONE_DOMAIN, hash_phone

# Phase 10: the evaluator's NDR ids live in their own namespace, so one can never claim
# an id before the feed delivers it (the real NDR would then look known and be dropped).
EVALUATION_NDR_PREFIX = "eval:"


def new_case_from_ndr(
    ndr: TmsNdr, *, pii_hash_key: SecretStr, is_evaluation: bool = False
) -> NewCase:
    """The case to store for an NDR: phone as an HMAC, no address (docs/05-data-model.md).

    Raises ValueError (pydantic's ValidationError is one) if the NDR cannot be
    a case; the message never contains the offending value.

    `is_evaluation`: the evaluator API's NDR (Phase 10). Its NDR id and phone hash go in
    namespaces of their own, apart from every real customer's.
    """
    return NewCase(
        tms_ndr_id=f"{EVALUATION_NDR_PREFIX}{ndr.ndr_id}" if is_evaluation else ndr.ndr_id,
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
            domain=EVALUATION_PHONE_DOMAIN if is_evaluation else b"",
        ),
        is_evaluation=is_evaluation,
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

    async def ingest(self, ndrs: Sequence[TmsNdr], *, is_evaluation: bool = False) -> IngestResult:
        """Store the NDRs not seen before. One transaction for the whole batch.

        `is_evaluation`: the evaluator API's NDRs (Phase 10). A known NDR keeps its mark.
        """
        new_cases: list[NewCase] = []
        for ndr in ndrs:
            try:
                new_cases.append(
                    new_case_from_ndr(
                        ndr, pii_hash_key=self._pii_hash_key, is_evaluation=is_evaluation
                    )
                )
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
