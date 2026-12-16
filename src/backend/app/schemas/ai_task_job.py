from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AITaskJobRead(BaseModel):
    job_id: int
    project_id: int
    task_type: str
    target_type: str
    target_id: int
    status: str
    active: bool
    attempt_count: int = 0
    result: dict[str, Any] | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
