"""Meeting access rules shared by all API entry points."""

from collections.abc import Iterable
from enum import StrEnum

from baraza.storage.auth import UserRole


class Permission(StrEnum):
    READ = "read"
    EDIT = "edit"


def authorize(
    role: UserRole,
    action: Permission,
    *,
    email: str,
    organizer: str | None,
    participants: Iterable[str] = (),
    share: Permission | None = None,
) -> bool:
    if role == UserRole.ADMIN:
        return True
    identity = email.lower()
    is_organizer = organizer is not None and identity == organizer.lower()
    if action == Permission.EDIT:
        return role == UserRole.EDITOR and (is_organizer or share == Permission.EDIT)
    return (
        is_organizer
        or share is not None
        or any(identity == participant.lower() for participant in participants)
    )
