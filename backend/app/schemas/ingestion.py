"""Pydantic schema for the ingestion summary response."""
import uuid

from pydantic import BaseModel


class IngestionSummary(BaseModel):
    source_id: uuid.UUID
    discovered: int
    created: int
    duplicates: int
    failed: int
