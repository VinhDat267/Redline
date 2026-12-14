from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ReadModel


class RequirementCreate(BaseModel):
    document_id: int
    requirement_code: str = Field(max_length=100)
    title: str = Field(max_length=255)
    description: str | None = None
    source_section: str | None = Field(default=None, max_length=255)
    source_block_key: str | None = Field(default=None, max_length=255)
    status: str | None = Field(default="active", max_length=100)


class RequirementUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    description: str | None = None
    source_section: str | None = Field(default=None, max_length=255)
    source_block_key: str | None = Field(default=None, max_length=255)
    status: str | None = Field(default=None, max_length=100)


class RequirementRead(ReadModel):
    id: int
    document_id: int
    requirement_code: str
    title: str
    description: str | None = None
    source_section: str | None = None
    source_block_key: str | None = None
    status: str | None = None
    created_at: datetime
    updated_at: datetime
