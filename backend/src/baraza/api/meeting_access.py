"""Resolve meeting permissions before accessing a meeting's data."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from baraza.api.auth import CurrentUser, UserDep
from baraza.api.dependencies import get_meeting_store
from baraza.core.meeting_access import Permission, authorize
from baraza.db.session import get_database
from baraza.storage.auth import UserRole
from baraza.storage.captures import MeetingRow
from baraza.storage.meeting_access import MeetingAccessRow
from baraza.storage.sql import SqlMeetingStore

Source = Literal["record", "capture", "either"]


async def shares_for(user: CurrentUser, session: AsyncSession) -> dict[str, Permission]:
    rows = await session.scalars(
        select(MeetingAccessRow).where(
            MeetingAccessRow.user_id == user.id, MeetingAccessRow.source == "record"
        )
    )
    return {row.meeting_id: Permission(row.permission) for row in rows}


def require_creator(user: UserDep) -> None:
    if user.role == UserRole.READER:
        raise HTTPException(status_code=403, detail="An editor or administrator is required")


def meeting_access(action: Permission, source: Source = "record") -> Callable[..., Awaitable[None]]:
    async def check(
        request: Request,
        user: UserDep,
        store: Annotated[SqlMeetingStore, Depends(get_meeting_store)],
    ) -> None:
        if user.id == "local-user":
            return
        database = get_database(request)
        meeting_id = request.path_params.get("meeting_id") or request.path_params["capture_id"]
        record = await store.get(meeting_id) if source != "capture" else None
        async with database.sessions() as session:
            capture = await session.get(MeetingRow, meeting_id) if source != "record" else None
            if (record is None and capture is None) or (
                record is not None and capture is not None and user.role != UserRole.ADMIN
            ):
                raise HTTPException(status_code=404, detail="Unknown meeting")
            organizer = record.created_by if record is not None else None
            if capture is not None:
                organizer = capture.created_by
            participants = record.participant_emails if record is not None else []
            grant = await session.get(
                MeetingAccessRow,
                (meeting_id, "record" if record is not None else "capture", user.id),
            )

        def permitted(requested: Permission) -> bool:
            return authorize(
                user.role,
                requested,
                email=user.email,
                organizer=organizer,
                participants=participants,
                share=Permission(grant.permission) if grant is not None else None,
            )

        if not permitted(Permission.READ):
            raise HTTPException(status_code=404, detail="Unknown meeting")
        if not permitted(action):
            raise HTTPException(status_code=403, detail="Insufficient meeting permission")

    return check
