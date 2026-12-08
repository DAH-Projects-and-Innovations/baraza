"""Track explicit meeting shares and the organizer of durable captures."""

import sqlalchemy as sa

from alembic import op

revision = "0006_meeting_access"
down_revision = "0005_user_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("meetings", sa.Column("created_by", sa.String(320), nullable=True))
    op.create_table(
        "meeting_access",
        sa.Column("meeting_id", sa.String(200), primary_key=True),
        sa.Column("source", sa.String(16), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("permission", sa.String(4), nullable=False),
        sa.CheckConstraint(
            "permission in ('read', 'edit')", name=op.f("ck_meeting_access_permission")
        ),
    )
    op.create_index("ix_meeting_access_user_id", "meeting_access", ["user_id"])


def downgrade() -> None:
    op.drop_table("meeting_access")
    op.drop_column("meetings", "created_by")
