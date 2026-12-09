from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_admin, verify_csrf
from app.core.audit_logger import get_audit_logger
from app.core.config import get_settings
from app.core.database import get_db
from app.core.runtime_config import get_feedback_email, update_feedback_email
from app.models.feedback import (
    FeedbackCategory,
    FeedbackStatus,
    FeedbackTicket,
    generate_ticket_number,
)
from app.models.user import User, UserRole
from app.schemas.feedback import (
    FeedbackConfigResponse,
    FeedbackConfigUpdateRequest,
    FeedbackTicketCreateRequest,
    FeedbackTicketListResponse,
    FeedbackTicketOut,
    FeedbackTicketUpdateRequest,
)

router = APIRouter(prefix="/feedback", tags=["feedback"])


def _to_ticket_out(db: Session, ticket: FeedbackTicket, author: User | None = None) -> FeedbackTicketOut:
    owner = author or db.get(User, ticket.author_id)
    return FeedbackTicketOut(
        id=ticket.id,
        ticket_number=ticket.ticket_number,
        author_id=ticket.author_id,
        author_username=owner.username if owner else "unknown",
        author_full_name=(owner.full_name or owner.username) if owner else "Unknown",
        author_email=owner.email if owner else None,
        category=ticket.category,
        priority=ticket.priority,
        subject=ticket.subject,
        message=ticket.message,
        page_context=ticket.page_context,
        status=ticket.status,
        admin_reply=ticket.admin_reply,
        handled_by=ticket.handled_by,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        resolved_at=ticket.resolved_at,
    )


@router.get("/config", response_model=FeedbackConfigResponse)
def get_feedback_config(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FeedbackConfigResponse:
    _ = current_user
    email, updated_at, updated_by = get_feedback_email(db)
    return FeedbackConfigResponse(
        feedback_email=email,
        default_email=get_settings().feedback_email,
        updated_at=updated_at,
        updated_by=updated_by,
    )


@router.patch("/config", response_model=FeedbackConfigResponse, dependencies=[Depends(verify_csrf)])
def update_feedback_config(
    payload: FeedbackConfigUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> FeedbackConfigResponse:
    try:
        clean_email, updated_at, updated_by = update_feedback_email(
            db, payload.feedback_email, updated_by=admin.username
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    get_audit_logger().write(
        event="feedback_email_update",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
        tool="feedback",
        meta={"feedback_email": clean_email},
    )
    return FeedbackConfigResponse(
        feedback_email=clean_email,
        default_email=get_settings().feedback_email,
        updated_at=updated_at,
        updated_by=updated_by,
    )


@router.post("/tickets", response_model=FeedbackTicketOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_feedback_ticket(
    payload: FeedbackTicketCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FeedbackTicketOut:
    clean_subject = payload.subject.strip()
    clean_message = payload.message.strip()
    if len(clean_subject) < 3:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Subject must be at least 3 characters")
    if len(clean_message) < 5:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message must be at least 5 characters")

    ticket_num: str | None = None
    for _ in range(10):
        cand = generate_ticket_number()
        if not db.scalar(select(FeedbackTicket).where(FeedbackTicket.ticket_number == cand)):
            ticket_num = cand
            break
    if not ticket_num:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not allocate ticket number")

    now = datetime.now(UTC)
    ticket = FeedbackTicket(
        ticket_number=ticket_num,
        author_id=current_user.id,
        category=payload.category,
        priority=payload.priority,
        subject=clean_subject[:200],
        message=clean_message[:4000],
        page_context=payload.page_context.strip()[:120] if payload.page_context else None,
        status=FeedbackStatus.OPEN,
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)

    get_audit_logger().write(
        event="feedback_ticket_create",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        auth_source=current_user.auth_source.value,
        ip=get_client_ip(request),
        tool="feedback",
        meta={
            "ticket_id": ticket.id,
            "ticket_number": ticket.ticket_number,
            "category": ticket.category.value,
            "priority": ticket.priority.value,
        },
    )
    return _to_ticket_out(db, ticket, author=current_user)


@router.get("/tickets", response_model=FeedbackTicketListResponse)
def list_feedback_tickets(
    status_filter: FeedbackStatus | None = Query(default=None, alias="status"),
    category: FeedbackCategory | None = Query(default=None),
    scope: Literal["all", "mine"] = Query(default="all"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FeedbackTicketListResponse:
    base_stmt = select(FeedbackTicket)
    if current_user.role != UserRole.ADMIN or scope == "mine":
        base_stmt = base_stmt.where(FeedbackTicket.author_id == current_user.id)

    all_scoped = list(db.scalars(base_stmt.order_by(FeedbackTicket.created_at.desc())))
    total_count = len(all_scoped)
    open_count = sum(1 for t in all_scoped if t.status == FeedbackStatus.OPEN)
    in_progress_count = sum(1 for t in all_scoped if t.status == FeedbackStatus.IN_PROGRESS)
    resolved_count = sum(1 for t in all_scoped if t.status in (FeedbackStatus.RESOLVED, FeedbackStatus.CLOSED))

    filtered = [
        t
        for t in all_scoped
        if (status_filter is None or t.status == status_filter)
        and (category is None or t.category == category)
    ][:200]

    author_ids = {t.author_id for t in filtered}
    authors = {u.id: u for u in db.scalars(select(User).where(User.id.in_(author_ids)))} if author_ids else {}

    return FeedbackTicketListResponse(
        items=[_to_ticket_out(db, t, author=authors.get(t.author_id)) for t in filtered],
        total_count=total_count,
        open_count=open_count,
        in_progress_count=in_progress_count,
        resolved_count=resolved_count,
    )


@router.patch("/tickets/{ticket_id}", response_model=FeedbackTicketOut, dependencies=[Depends(verify_csrf)])
def update_feedback_ticket(
    ticket_id: str,
    payload: FeedbackTicketUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> FeedbackTicketOut:
    ticket = db.get(FeedbackTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    now = datetime.now(UTC)
    if payload.status is not None:
        ticket.status = payload.status
        if payload.status in (FeedbackStatus.RESOLVED, FeedbackStatus.CLOSED):
            ticket.resolved_at = now
        else:
            ticket.resolved_at = None
    if payload.priority is not None:
        ticket.priority = payload.priority
    if payload.admin_reply is not None:
        clean_reply = payload.admin_reply.strip()
        ticket.admin_reply = clean_reply[:4000] if clean_reply else None

    ticket.handled_by = admin.username
    ticket.updated_at = now
    db.commit()
    db.refresh(ticket)

    get_audit_logger().write(
        event="feedback_ticket_update",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
        tool="feedback",
        meta={
            "ticket_id": ticket.id,
            "ticket_number": ticket.ticket_number,
            "status": ticket.status.value,
            "priority": ticket.priority.value,
        },
    )
    return _to_ticket_out(db, ticket)


@router.delete("/tickets/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def delete_feedback_ticket(
    ticket_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    ticket = db.get(FeedbackTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    tnum = ticket.ticket_number
    db.delete(ticket)
    db.commit()

    get_audit_logger().write(
        event="feedback_ticket_delete",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
        tool="feedback",
        meta={"ticket_id": ticket_id, "ticket_number": tnum},
    )
