from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ReadModel
from app.schemas.project_invitation import ProjectInvitationRead


class ProjectMemberCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_email: str = Field(min_length=3, max_length=255)
    user_display_name: str | None = None
    role: Literal["admin", "editor", "reviewer", "viewer"] = "reviewer"

    @field_validator("user_email")
    @classmethod
    def validate_email_address(cls, value: str) -> str:
        from app.schemas.auth import validate_email

        return validate_email(value)


class ProjectMemberUpdate(BaseModel):
    role: Literal["owner", "admin", "editor", "reviewer", "viewer"]


class ProjectMemberRead(ReadModel):
    id: int
    project_id: int
    user_id: int
    role: str | None = None
    joined_at: datetime
    user_display_name: str | None = None
    user_email: str | None = None


class ProjectMemberCreateResultRead(BaseModel):
    result_type: Literal["member_added", "invitation_created"]
    member: ProjectMemberRead | None = None
    invitation: ProjectInvitationRead | None = None
    invite_token: str | None = None
    email_sent: bool = False
    message: str | None = None
