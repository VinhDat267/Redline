from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ReadModel


class TestCaseCreate(BaseModel):
    test_case_code: str = Field(max_length=100)
    title: str = Field(max_length=255)
    description: str | None = None
    priority: str | None = Field(default=None, max_length=100)
    status: str | None = Field(default=None, max_length=100)


class TestCaseUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    description: str | None = None
    priority: str | None = Field(default=None, max_length=100)
    status: str | None = Field(default=None, max_length=100)


class TestCaseRead(ReadModel):
    id: int
    project_id: int
    test_case_code: str
    title: str
    description: str | None = None
    priority: str | None = None
    status: str | None = None
    created_at: datetime
    updated_at: datetime
