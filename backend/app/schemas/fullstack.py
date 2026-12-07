from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class RequirementOut(BaseModel):
    key: str
    title_uz: str
    title_ru: str
    locked: bool
    done: bool
    progress: str
    evidence: list[Any] = []


class DefenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    teacher_id: Optional[int] = None
    status: str
    requested_at: datetime
    decided_at: Optional[datetime] = None
    teacher_note: Optional[str] = None
    checks: Optional[Any] = None
    random_file_json: Optional[str] = None
    requirements_snapshot_json: str


class CertificateBrief(BaseModel):
    code: str
    issued_at: datetime
    revoked: bool


class FullStackMe(BaseModel):
    requirements: list[RequirementOut]
    can_request: bool
    open_defense: Optional[DefenseOut] = None
    last_failed: Optional[DefenseOut] = None
    retry_after: Optional[datetime] = None
    certificate: Optional[CertificateBrief] = None
