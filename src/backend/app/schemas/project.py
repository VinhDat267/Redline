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
    # Role of the requesting user in this project; drives which actions the UI offers.
    current_user_role: str | None = None
    created_at: datetime
    updated_at: datetime
