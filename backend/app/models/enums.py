"""Closed value sets stored in the database.

Stored as VARCHAR + a named CHECK constraint, not native PostgreSQL ENUM types:
a native ENUM cannot drop or rename a value, while a CHECK is simply dropped and
recreated in a migration.
"""

from enum import StrEnum


class ReasonCode(StrEnum):
    """NDR reason codes. All five seen in the pilot data (docs/02-pilot-data.md)."""

    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"
    COD_NOT_READY = "COD_NOT_READY"


class Language(StrEnum):
    """Conversation languages. `hinglish` = Hindi in Roman script (never in NDR data)."""

    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"
    TA = "ta"


class CaseStatus(StrEnum):
    PENDING = "pending"  # ingested, customer not contacted yet
    IN_PROGRESS = "in_progress"  # conversation open
    HANDED_OFF = "handed_off"  # waiting in the ops desk queue
    CLOSED = "closed"  # finished; `outcome` says how


class CaseOutcome(StrEnum):
    REATTEMPT_BOOKED = "reattempt_booked"
    ADDRESS_UPDATED = "address_updated"
    PREPAID_SWITCHED = "prepaid_switched"
    RTO_REQUESTED = "rto_requested"
    OPTED_OUT = "opted_out"
    ENDED_POLITELY = "ended_politely"  # abuse: no write-back (R-22)
    SUPPRESSED = "suppressed"  # on the opt-out list when we would have messaged them
    # A person on the desk finished it by hand (docs/10-ops-dashboard.md). Not counted as
    # rescued: no write of ours proves the delivery was saved (Q3).
    CLOSED_BY_DESK = "closed_by_desk"


class ConversationHandler(StrEnum):
    BOT = "bot"
    DESK = "desk"  # a human took over; the bot must stay silent (R-31)


class ConversationStage(StrEnum):
    """Where the bot's flow stands (app/workflows/policy.py)."""

    OPEN = "open"  # only "how would you like us to proceed?" is pending
    COLLECTING_SCHEDULE = "collecting_schedule"  # a re-attempt: day or slot still missing
    COLLECTING_ADDRESS = "collecting_address"  # an address change: a part still missing
    CONFIRMING = "confirming"  # a change was read back; waiting for an explicit yes (R-15)
    SUBMITTING = "submitting"  # the TMS write is decided but not finished
    DONE = "done"  # the bot has nothing more to do here


class MessageSender(StrEnum):
    CUSTOMER = "customer"
    BOT = "bot"
    DESK = "desk"
    SYSTEM = "system"


class TmsActionType(StrEnum):
    """One value per documented TMS write endpoint (docs/03-tms-api.md)."""

    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PAYMENT_MODE = "payment_mode"
    RTO = "rto"
    OPT_OUT = "opt_out"


class OpsRole(StrEnum):
    """What a signed-in ops user may do (Phase 9 builds the screens)."""

    DESK = "desk"  # works the conversations handed to people
    OPS_HEAD = "ops_head"  # also sees the whole operation (KPIs, every case)


class TmsActionStatus(StrEnum):
    PENDING = "pending"  # recorded, not yet confirmed by the TMS
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # gave up; does not block a new attempt


class CaseEventKind(StrEnum):
    """What happened to a shipment's case (the timeline, Phase 17: docs/10-ops-dashboard.md).

    Stored with a detail of closed values only (app/schemas/case_events.py): never the
    customer's words, address, phone, a TMS body or the model's reasoning.
    """

    NDR_RECEIVED = "ndr_received"
    CONTACTED = "contacted"
    CUSTOMER_REPLIED = "customer_replied"
    INTENT_UNDERSTOOD = "intent_understood"
    DETAILS_COLLECTED = "details_collected"
    PINCODE_CHECKED = "pincode_checked"
    CONFIRMATION_REQUESTED = "confirmation_requested"
    CONFIRMED = "confirmed"
    TMS_WRITE_REQUESTED = "tms_write_requested"
    TMS_WRITE_SENT = "tms_write_sent"
    TMS_WRITE_FAILED_TEMPORARILY = "tms_write_failed_temporarily"  # retried later
    # Not done and not retried: a guard of ours, a TMS rejection, an unreadable answer.
    TMS_WRITE_FAILED = "tms_write_failed"
    TMS_WRITE_SUCCEEDED = "tms_write_succeeded"  # with the TMS answer checked
    REMINDER_SENT = "reminder_sent"
    ESCALATED = "escalated"  # handed to the ops desk
    TAKEN_OVER = "taken_over"  # a person on the desk holds it
    OPTED_OUT = "opted_out"
    RESOLVED = "resolved"  # closed; the detail names the outcome


class EscalationReason(StrEnum):
    """Why a conversation went to the ops desk."""

    NO_REPLY = "no_reply"
    ASKED_FOR_A_PERSON = "asked_for_a_person"
    NOT_UNDERSTOOD = "not_understood"
    PINCODE_CHECKS_USED = "pincode_checks_used"
    WRITE_REFUSED = "write_refused"
    WRITE_STUCK = "write_stuck"
    PROMISE_BLOCKED = "promise_blocked"
    BOT_FAILED = "bot_failed"
    # Phase 20: the brand's policy leaves the action or the language to a person.
    BRAND_POLICY = "brand_policy"


# ---------- brand policies (Phase 20, app/workflows/brand_policy.py) ----------


class BrandAction(StrEnum):
    """What a brand may let the bot write on its own. Never the opt-out (R-20)."""

    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID_SWITCH = "prepaid_switch"
    RTO = "rto"


class Tone(StrEnum):
    """How the opener and the reminder greet the customer. Every other reply keeps one
    reviewed wording: a second set per tone would double the promise and native-speaker
    review (docs/07)."""

    FRIENDLY = "friendly"
    FORMAL = "formal"


# The global limit (docs/07, rule 11): a second message not understood goes to a person.
# A brand may hand off sooner, never later.
MAX_UNCLEAR_BEFORE_HAND_OFF = 2
