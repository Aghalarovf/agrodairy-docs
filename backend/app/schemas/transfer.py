from datetime import datetime

from pydantic import BaseModel, Field

from app.models.direct_transfer import DirectTransferStatus


class TransferOut(BaseModel):
    id: str
    display_name: str
    size_bytes: int
    sha256: str
    has_password: bool
    require_auth: bool
    max_downloads: int
    download_count: int
    note: str | None
    is_revoked: bool
    created_at: datetime
    expires_at: datetime


class TransferCreatedResponse(TransferOut):
    share_token: str


class TransferPublicInfo(BaseModel):
    display_name: str
    size_bytes: int
    has_password: bool
    require_auth: bool
    remaining_downloads: int
    note: str | None
    expires_at: datetime
    sender_name: str


class DirectTransferRequestIn(BaseModel):
    recipient_code: str = Field(..., min_length=9, max_length=16)
    filename: str = Field(..., min_length=1, max_length=255)
    size_bytes: int = Field(..., ge=1)
    note: str = Field(default="", max_length=300)


class DirectTransferOut(BaseModel):
    id: str
    direction: str
    peer_username: str
    peer_full_name: str
    peer_code: str
    display_name: str
    declared_bytes: int
    note: str | None
    status: DirectTransferStatus
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


class DirectTransferFeedResponse(BaseModel):
    my_code: str
    incoming: list[DirectTransferOut]
    outgoing: list[DirectTransferOut]
    pending_incoming_count: int
