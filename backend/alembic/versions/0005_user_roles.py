"""Extend existing users with roles and provider information."""

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

revision = "0005_user_roles"
down_revision = "0004_users_and_sessions"
branch_labels = None
depends_on = None


def preserve_sqlite_sessions(connection: Connection) -> None:
    if connection.dialect.name == "sqlite":
        # Batch ALTER rebuilds users. The session foreign key prevents dropping that table.
        connection.exec_driver_sql(
            "CREATE TEMP TABLE saved_auth_sessions AS SELECT * FROM auth_sessions"
        )
        connection.exec_driver_sql("DELETE FROM auth_sessions")


def restore_sqlite_sessions(connection: Connection) -> None:
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("INSERT INTO auth_sessions SELECT * FROM saved_auth_sessions")
        connection.exec_driver_sql("DROP TABLE saved_auth_sessions")


def upgrade() -> None:
    connection = op.get_bind()
    preserve_sqlite_sessions(connection)
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column(
                "role",
                sa.Enum(
                    "admin",
                    "editor",
                    "reader",
                    name="user_role",
                    native_enum=False,
                    create_constraint=True,
                ),
                server_default="reader",
                nullable=False,
            )
        )
        batch.add_column(
            sa.Column("auth_provider", sa.String(64), server_default="local", nullable=False)
        )
        batch.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
        )
        batch.alter_column("password_hash", existing_type=sa.String(300), nullable=True)
    op.execute("UPDATE users SET updated_at = created_at")
    op.execute("UPDATE users SET email = lower(email) WHERE email <> lower(email)")
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)
    restore_sqlite_sessions(connection)


def downgrade() -> None:
    connection = op.get_bind()
    preserve_sqlite_sessions(connection)
    op.drop_index("uq_users_email_lower", table_name="users")
    with op.batch_alter_table("users") as batch:
        batch.alter_column("password_hash", existing_type=sa.String(300), nullable=False)
        batch.drop_column("updated_at")
        batch.drop_column("auth_provider")
        batch.drop_constraint(op.f("ck_users_user_role"), type_="check")
        batch.drop_column("role")
    restore_sqlite_sessions(connection)
