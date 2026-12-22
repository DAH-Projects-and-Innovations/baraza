"""Issue and atomically consume short-lived password reset links."""

import asyncio
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import structlog
from sqlalchemy import delete, select

from baraza.config import Settings
from baraza.core.auth import check_password_policy, hash_password, hash_token, new_session_token
from baraza.core.notifications import send_smtp
from baraza.db.session import Database
from baraza.storage.auth import PasswordResetRow, SessionRow, UserRow


async def send_reset(database: Database, settings: Settings, email: str) -> None:
    if not settings.smtp_host:
        return
    try:
        async with database.sessions() as session, session.begin():
            user = await session.scalar(
                select(UserRow).where(UserRow.email == email).with_for_update()
            )
            if user is None or not user.is_active or user.auth_provider != "local":
                return
            now = datetime.now(UTC)
            current = await session.get(PasswordResetRow, user.id)
            if current is not None:
                expiry = current.expires_at.replace(tzinfo=UTC)
                if expiry > now + timedelta(minutes=29):
                    return
            token, token_hash = new_session_token()
            await session.merge(
                PasswordResetRow(
                    user_id=user.id, token_hash=token_hash, expires_at=now + timedelta(minutes=30)
                )
            )
        message = EmailMessage()
        message["From"] = settings.smtp_from
        message["To"] = email
        message["Subject"] = "Reset your Baraza password"
        url = f"{settings.public_url.rstrip('/')}/reset-password#token={token}"
        message.set_content(f"Open this link within 30 minutes to reset your password:\n\n{url}")
        await asyncio.to_thread(send_smtp, settings, message)
    except Exception:
        structlog.get_logger().warning("password_reset_delivery_failed")


async def consume_reset(database: Database, token: str, password: str) -> bool:
    digest = hash_token(token)
    async with database.sessions() as session, session.begin():
        user = await session.scalar(
            select(UserRow)
            .join(PasswordResetRow, PasswordResetRow.user_id == UserRow.id)
            .where(
                PasswordResetRow.token_hash == digest,
                PasswordResetRow.expires_at > datetime.now(UTC),
                UserRow.is_active.is_(True),
                UserRow.auth_provider == "local",
            )
            .with_for_update(of=UserRow)
        )
        if user is None:
            return False
        check_password_policy(password, user.email)
        password_hash = await asyncio.to_thread(hash_password, password)
        claimed = await session.scalar(
            delete(PasswordResetRow)
            .where(
                PasswordResetRow.user_id == user.id,
                PasswordResetRow.token_hash == digest,
                PasswordResetRow.expires_at > datetime.now(UTC),
            )
            .returning(PasswordResetRow.user_id)
        )
        if claimed is None:
            return False
        user.password_hash = password_hash
        await session.execute(delete(SessionRow).where(SessionRow.user_id == user.id))
        return True
