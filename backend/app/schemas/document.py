from datetime import datetime

from pydantic import BaseModel


class DocumentOut(BaseModel):
    id: str
    job_id: str | None
    tool: str
    display_name: str
    mime_type: str
    size_bytes: int
    page_count: int | None
    created_at: datetime
    expires_at: datetime
    save_to_storage: bool = False
    file_available: bool = False

    model_config = {"from_attributes": True}


class DocumentListResponse(BaseModel):
    items: list[DocumentOut]
    total_bytes: int
    max_bytes: int
    max_documents: int
