from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ReadModel


class DocumentCreate(BaseModel):
    title: str = Field(max_length=255)
    document_type: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1000)


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    document_type: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1000)


class DocumentRead(ReadModel):
    id: int
    project_id: int
    title: str
    document_type: str | None = None
    description: str | None = None
    created_at: datetime
    updated_at: datetime
