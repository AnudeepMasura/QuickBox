"""Ops sign-in requests and answers. Never a hash, an id or another user's data."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.models.enums import OpsRole
from app.models.ops_user import USERNAME_MAX_LENGTH
from app.security.passwords import MAX_PASSWORD_LENGTH


class LoginRequest(BaseModel):
    # forbid: a client cannot slip in a role or any other field we would ignore.
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    username: str = Field(min_length=1, max_length=USERNAME_MAX_LENGTH)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class OpsUserOut(BaseModel):
    username: str
    role: OpsRole


class LoginResponse(BaseModel):
    # Send it back as "Authorization: Bearer <token>". Shown once; we keep only a hash.
    token: str
    expires_at: datetime
    user: OpsUserOut
