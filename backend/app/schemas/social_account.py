"""Pydantic schemas for SocialAccount.

SocialAccountRead deliberately has no token fields -- access_token_encrypted/
refresh_token_encrypted never leave app/repositories/social_account_repository.py.
This is the only shape of a SocialAccount ever returned by the API.
"""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import Platform, SocialAccountStatus


class SocialAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    partner_id: uuid.UUID
    platform: Platform
    external_account_id: str
    username: str | None
    display_name: str | None
    status: SocialAccountStatus
    scopes: str | None
    token_expires_at: datetime | None
    last_verified_at: datetime | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
