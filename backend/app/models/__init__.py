"""SQLAlchemy ORM models.

Importing this package registers every table on `Base.metadata`; Alembic's
autogenerate and the model/migration consistency test both rely on that.
"""

from app.models.base import Base
from app.models.brand_policy import BrandPolicyRecord
from app.models.case import NdrCase
from app.models.case_event import CaseEvent
from app.models.conversation import Conversation, Message
from app.models.eval_tenant import EvalTenant
from app.models.ops_user import OpsAdminBootstrap, OpsSession, OpsUser
from app.models.suppression import Suppression
from app.models.tms_action import TmsAction

__all__ = [
    "Base",
    "BrandPolicyRecord",
    "CaseEvent",
    "Conversation",
    "EvalTenant",
    "Message",
    "NdrCase",
    "OpsAdminBootstrap",
    "OpsSession",
    "OpsUser",
    "Suppression",
    "TmsAction",
]
