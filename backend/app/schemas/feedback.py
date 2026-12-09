from datetime import datetime

from pydantic import BaseModel, Field

from app.models.feedback import FeedbackCategory, FeedbackPriority, FeedbackStatus


class FeedbackConfigResponse(BaseModel):
    feedback_email: str
    default_email: str
    updated_at: datetime | None = None
    updated_by: str | None = None


class FeedbackConfigUpdateRequest(BaseModel):
    feedback_email: str = Field(..., min_length=5, max_length=255)


class FeedbackTicketCreateRequest(BaseModel):
    category: FeedbackCategory = FeedbackCategory.BUG
    priority: FeedbackPriority = FeedbackPriority.MEDIUM
    subject: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=5, max_length=4000)
    page_context: str | None = Field(default=None, max_length=120)


class FeedbackTicketUpdateRequest(BaseModel):
    status: FeedbackStatus | None = None
    priority: FeedbackPriority | None = None
    admin_reply: str | None = Field(default=None, max_length=4000)


class FeedbackTicketOut(BaseModel):
    id: str
    ticket_number: str
    author_id: str
    author_username: str
    author_full_name: str
    author_email: str | None
    category: FeedbackCategory
    priority: FeedbackPriority
    subject: str
    message: str
    page_context: str | None
    status: FeedbackStatus
    admin_reply: str | None
    handled_by: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None

    model_config = {"from_attributes": True}


class FeedbackTicketListResponse(BaseModel):
    items: list[FeedbackTicketOut]
    total_count: int
    open_count: int
    in_progress_count: int
    resolved_count: int
