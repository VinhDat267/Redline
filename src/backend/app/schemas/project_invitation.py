from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import ReadModel


class ProjectInvitationRead(ReadModel):
    id: int
    project_id: int
    email: str
    role: str | None = None
    status: str
    invited_by_user_id: int | None = None
    invited_by_display_name: str | None = None
    project_name: str | None = None
    created_at: datetime
    updated_at: datetime
    accepted_at: datetime | None = None
    expires_at: datetime
    is_expired: bool


class ProjectInvitationLinkRotateRequest(BaseModel):
    send_email: bool = False


class ProjectInvitationLinkRead(BaseModel):
    invitation: ProjectInvitationRead
    invite_token: str
    email_sent: bool = False
