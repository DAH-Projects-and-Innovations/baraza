import pytest

from baraza.core.meeting_access import Permission, authorize
from baraza.storage.auth import UserRole


@pytest.mark.parametrize("role", list(UserRole))
@pytest.mark.parametrize(
    ("relationship", "maximum"),
    [
        ("organizer", Permission.EDIT),
        ("participant", Permission.READ),
        ("shared_read", Permission.READ),
        ("shared_edit", Permission.EDIT),
        ("unrelated", None),
    ],
)
@pytest.mark.parametrize("action", list(Permission))
def test_role_and_relationship(role, relationship, maximum, action):
    expected = role == UserRole.ADMIN or (
        maximum is not None
        and (action == Permission.READ or (role == UserRole.EDITOR and maximum == Permission.EDIT))
    )
    assert (
        authorize(
            role,
            action,
            email="person@example.org",
            organizer="PERSON@example.org" if relationship == "organizer" else None,
            participants=["PERSON@example.org"] if relationship == "participant" else [],
            share=maximum if relationship.startswith("shared") else None,
        )
        is expected
    )
