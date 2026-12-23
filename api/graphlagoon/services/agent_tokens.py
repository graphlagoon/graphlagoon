"""Personal agent tokens (03-arquitetura §8.2): create, list, revoke, resolve.

A token is ``glt_`` + 32 random bytes in base64url. Only its sha256 is
stored, so a leaked database does not leak usable tokens.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any, Optional
from uuid import UUID, uuid4

from graphlagoon.db.database import get_session_maker, is_database_available
from graphlagoon.db.memory_store import get_memory_store

TOKEN_PREFIX = "glt_"
REFRESH_PREFIX = "glr_"  # an OAuth refresh token: never accepted as a bearer token


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_active(token: Any, now: Optional[datetime] = None) -> bool:
    return token.revoked_at is None and token.expires_at > (now or datetime.now())


def serialize(token: Any) -> dict:
    return {
        "id": token.id,
        "owner_email": token.owner_email,
        "name": token.name,
        "scope": token.scope,
        "investigation_ids": [str(i) for i in (token.investigation_ids or [])],
        "created_at": token.created_at,
        "expires_at": token.expires_at,
        "revoked_at": token.revoked_at,
        "last_used_at": getattr(token, "last_used_at", None),
        "active": is_active(token),
        "kind": getattr(token, "kind", None) or "manual",
        "client_id": getattr(token, "client_id", None),
        "resource": getattr(token, "resource", None),
    }


def _usable(token: Any, now: Optional[datetime] = None) -> bool:
    """Active, and for an OAuth connection its current access token unexpired."""
    now = now or datetime.now()
    if not is_active(token, now):
        return False
    access = getattr(token, "access_expires_at", None)
    return access is None or access > now


TOUCH_EVERY = timedelta(minutes=1)


def _touch(token: Any, now: Optional[datetime] = None) -> bool:
    """Bumps ``last_used_at`` when it is older than a minute; True when it did."""
    now = now or datetime.now()
    if token.last_used_at is not None and now - token.last_used_at < TOUCH_EVERY:
        return False
    token.last_used_at = now
    return True


async def create_token(
    owner_email: str,
    name: str,
    expires_in_days: int,
    scope: str = "user",
    investigation_ids: Optional[list] = None,
) -> tuple[dict, str]:
    """Returns the stored token and the raw secret (shown to the caller once)."""
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    fields = {
        "id": uuid4(),
        "owner_email": owner_email,
        "name": name,
        "token_hash": hash_token(raw),
        "scope": scope,
        "investigation_ids": [str(i) for i in (investigation_ids or [])],
        "created_at": datetime.now(),
        "expires_at": datetime.now() + timedelta(days=expires_in_days),
    }
    if not is_database_available():
        from graphlagoon.db.memory_store import MemoryAgentToken

        token = MemoryAgentToken(**fields)
        get_memory_store().agent_tokens[token.id] = token
        return serialize(token), raw

    from graphlagoon.db.models import AgentToken

    async with get_session_maker()() as session:
        token = AgentToken(**fields)
        session.add(token)
        await session.commit()
        await session.refresh(token)
        return serialize(token), raw


async def list_tokens(owner_email: Optional[str] = None) -> list[dict]:
    """The owner's tokens, or every token when ``owner_email`` is None (admin)."""
    if not is_database_available():
        rows = [
            t
            for t in get_memory_store().agent_tokens.values()
            if owner_email is None or t.owner_email == owner_email
        ]
    else:
        from sqlalchemy import select

        from graphlagoon.db.models import AgentToken

        query = select(AgentToken)
        if owner_email is not None:
            query = query.where(AgentToken.owner_email == owner_email)
        async with get_session_maker()() as session:
            rows = list((await session.execute(query)).scalars().all())
    rows.sort(key=lambda t: t.created_at, reverse=True)
    return [serialize(t) for t in rows]


async def revoke_token(token_id: UUID, owner_email: Optional[str] = None) -> bool:
    """Revokes the token (only the owner's when ``owner_email`` is given).
    False when it does not exist for that caller. Revoking twice is a no-op."""
    if not is_database_available():
        token = get_memory_store().agent_tokens.get(token_id)
        if token is None or (owner_email and token.owner_email != owner_email):
            return False
        token.revoked_at = token.revoked_at or datetime.now()
        return True

    from graphlagoon.db.models import AgentToken

    async with get_session_maker()() as session:
        token = await session.get(AgentToken, token_id)
        if token is None or (owner_email and token.owner_email != owner_email):
            return False
        if token.revoked_at is None:
            token.revoked_at = datetime.now()
            await session.commit()
        return True


async def resolve_token(raw: str) -> Optional[dict]:
    """The active token for a raw ``glt_…`` secret, or None (unknown,
    expired or revoked). Records the activity (``last_used_at``)."""
    digest = hash_token(raw)
    if not is_database_available():
        token = next(
            (
                t
                for t in get_memory_store().agent_tokens.values()
                if t.token_hash == digest
            ),
            None,
        )
        if token is None or not _usable(token):
            return None
        _touch(token)
        return serialize(token)

    from sqlalchemy import select

    from graphlagoon.db.models import AgentToken

    async with get_session_maker()() as session:
        token = (
            await session.execute(
                select(AgentToken).where(AgentToken.token_hash == digest)
            )
        ).scalar_one_or_none()
        if token is None or not _usable(token):
            return None
        if _touch(token):
            await session.commit()
        return serialize(token)


# ---------------------------------------------------------------------------
# OAuth connections (services/mcp_oauth.py): one row per approved MCP client.
# The access token is a glt_ secret like any agent token, rotated with its
# refresh token; expires_at is the end of the connection.
# ---------------------------------------------------------------------------


def _oauth_secrets(access_minutes: int) -> tuple[str, str, datetime]:
    access = TOKEN_PREFIX + secrets.token_urlsafe(32)
    refresh = REFRESH_PREFIX + secrets.token_urlsafe(32)
    return access, refresh, datetime.now() + timedelta(minutes=access_minutes)


async def create_oauth_connection(
    owner_email: str,
    name: str,
    client_id: str,
    resource: str,
    access_minutes: int,
    refresh_days: int,
) -> tuple[dict, str, str]:
    """Returns the stored connection, the raw access token and the raw refresh token."""
    access, refresh, access_expires = _oauth_secrets(access_minutes)
    fields = {
        "id": uuid4(),
        "owner_email": owner_email,
        "name": name[:100],
        "token_hash": hash_token(access),
        "scope": "user",
        "investigation_ids": [],
        "created_at": datetime.now(),
        "expires_at": datetime.now() + timedelta(days=refresh_days),
        "kind": "oauth",
        "client_id": client_id,
        "resource": resource,
        "refresh_hash": hash_token(refresh),
        "access_expires_at": access_expires,
    }
    if not is_database_available():
        from graphlagoon.db.memory_store import MemoryAgentToken

        token = MemoryAgentToken(**fields)
        get_memory_store().agent_tokens[token.id] = token
        return serialize(token), access, refresh

    from graphlagoon.db.models import AgentToken

    async with get_session_maker()() as session:
        token = AgentToken(**fields)
        session.add(token)
        await session.commit()
        await session.refresh(token)
        return serialize(token), access, refresh


async def find_by_refresh(raw_refresh: str) -> Optional[dict]:
    """The active OAuth connection a raw refresh token belongs to, else None."""
    digest = hash_token(raw_refresh)
    if not is_database_available():
        token = next(
            (t for t in get_memory_store().agent_tokens.values() if t.refresh_hash == digest),
            None,
        )
    else:
        from sqlalchemy import select

        from graphlagoon.db.models import AgentToken

        async with get_session_maker()() as session:
            token = (
                await session.execute(select(AgentToken).where(AgentToken.refresh_hash == digest))
            ).scalar_one_or_none()
    if token is None or not is_active(token):
        return None
    return serialize(token)


async def rotate_oauth(
    token_id: UUID, access_minutes: int, raw_refresh: str
) -> Optional[tuple[str, str, datetime]]:
    """New access and refresh secrets for a connection (the old ones stop
    working); None when the connection is gone, no longer active, or
    ``raw_refresh`` is no longer its refresh token (a concurrent refresh won)."""
    access, refresh, access_expires = _oauth_secrets(access_minutes)
    old_hash = hash_token(raw_refresh)

    def apply(token) -> bool:
        if token is None or not is_active(token) or token.refresh_hash != old_hash:
            return False
        token.token_hash = hash_token(access)
        token.refresh_hash = hash_token(refresh)
        token.access_expires_at = min(access_expires, token.expires_at)
        return True

    if not is_database_available():
        if not apply(get_memory_store().agent_tokens.get(token_id)):
            return None
        return access, refresh, access_expires

    from graphlagoon.db.models import AgentToken

    from sqlalchemy import update

    async with get_session_maker()() as session:
        token = await session.get(AgentToken, token_id)
        if token is None or not is_active(token) or token.refresh_hash != old_hash:
            return None
        # Compare-and-swap on the old refresh hash: of two concurrent refreshes
        # with the same secret, only one updates the row.
        result = await session.execute(
            update(AgentToken)
            .where(AgentToken.id == token_id, AgentToken.refresh_hash == old_hash)
            .values(
                token_hash=hash_token(access),
                refresh_hash=hash_token(refresh),
                access_expires_at=min(access_expires, token.expires_at),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        if result.rowcount != 1:
            return None
    return access, refresh, access_expires


async def revoke_by_secret(raw: str, client_id: Optional[str] = None) -> Optional[dict]:
    """Revokes the connection a raw access or refresh token belongs to
    (RFC 7009), only if it belongs to ``client_id`` when given; returns it,
    or None when the secret is unknown or another client's."""
    digest = hash_token(raw)
    if not is_database_available():
        token = next(
            (
                t
                for t in get_memory_store().agent_tokens.values()
                if t.token_hash == digest or t.refresh_hash == digest
            ),
            None,
        )
        if token is None or (client_id is not None and token.client_id != client_id):
            return None
        token.revoked_at = token.revoked_at or datetime.now()
        return serialize(token)

    from sqlalchemy import or_, select

    from graphlagoon.db.models import AgentToken

    async with get_session_maker()() as session:
        token = (
            await session.execute(
                select(AgentToken).where(
                    or_(AgentToken.token_hash == digest, AgentToken.refresh_hash == digest)
                )
            )
        ).scalar_one_or_none()
        if token is None or (client_id is not None and token.client_id != client_id):
            return None
        if token.revoked_at is None:
            token.revoked_at = datetime.now()
            await session.commit()
        return serialize(token)
