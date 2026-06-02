from __future__ import annotations

from datetime import datetime, date
from typing import Optional

from pydantic import BaseModel, Field


class NormalizedRecord(BaseModel):
    source: str
    source_record_id: str
    registry_number: Optional[str] = None
    disclosure_number: Optional[str] = None
    title: str
    drug: Optional[str] = None
    indication: Optional[str] = None
    protocol_summary: Optional[str] = None
    study_phase: Optional[str] = None
    primary_endpoint: Optional[str] = None
    secondary_endpoint: Optional[str] = None
    sponsor: Optional[str] = None
    first_published_date: Optional[date] = None
    last_updated_date: Optional[date] = None
    detail_url: Optional[str] = None
    raw_hash: Optional[str] = None
    captured_at: datetime = Field(default_factory=datetime.utcnow)


class RawPayload(BaseModel):
    source: str
    source_record_id: str
    payload_type: str
    payload: str
    payload_hash: str
    captured_at: datetime = Field(default_factory=datetime.utcnow)


class RunLog(BaseModel):
    job_name: str
    source: str
    started_at: datetime = Field(default_factory=datetime.utcnow)
    finished_at: Optional[datetime] = None
    status: str = "started"
    new_count: int = 0
    updated_count: int = 0
    failed_count: int = 0
    message: Optional[str] = None
