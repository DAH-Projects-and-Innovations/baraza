"""Read versioned minutes from the shared database.

Mounted under ``/minutes/stored`` because ``GET /meetings/{id}/minutes`` is still served from
the meeting record (``baraza.api.meetings``) until the worker writes minute versions.
"""

from fastapi import APIRouter, Depends, HTTPException, Response

from baraza.api.meeting_access import meeting_access
from baraza.core.meeting_access import Permission
from baraza.core.minute_versions import MinutesNotFound, MinutesService
from baraza.core.minutes import Minutes
from baraza.db.session import SessionDep

router = APIRouter(prefix="/meetings/{meeting_id}/minutes/stored", tags=["minutes"])


@router.get("", dependencies=[Depends(meeting_access(Permission.READ, "capture"))])
async def get_minutes(meeting_id: str, response: Response, session: SessionDep) -> Minutes:
    try:
        stored = await MinutesService(session).get(meeting_id)
    except MinutesNotFound:
        raise HTTPException(status_code=404, detail="No minutes for this meeting") from None
    response.headers["ETag"] = f'"{stored.version}"'
    return stored.content
