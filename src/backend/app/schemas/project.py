from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ReadModel


class ProjectCreate(BaseModel):
    name: str = Field(max_length=255)
    description: str | None = Field(default=None, max_length=1000)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=1000)


class ProjectRead(ReadModel):
    id: int
    name: str
    description: str | None = None
    document_count: int = 0
    created_at: datetime
    updated_at: datetime
