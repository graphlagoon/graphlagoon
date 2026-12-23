"""User registry helpers shared by the auth middleware and the admin area.

Users are identified by e-mail (injected by the platform proxy or chosen by
the client in dev mode); there is no sign-up. ``touch_user`` is the single
place that records "this e-mail exists and was seen": the middleware calls it
per request, admin handlers call it for the user they act on behalf of, and
ownership transfers call it for the new owner so the Users tab lists them
even before they log in.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from graphlagoon.db.database import get_session_maker, is_database_available
from graphlagoon.db.memory_store import get_memory_store

logger = logging.getLogger(__name__)

# Cap on how often ``last_seen_at`` is written back. Every request already
# SELECTs the user row; a conditional UPDATE every 15 minutes keeps the write
# amplification negligible while still answering "who is active?".
LAST_SEEN_REFRESH = timedelta(minutes=15)


def _needs_refresh(last_seen: datetime | None, now: datetime) -> bool:
    if last_seen is None:
        return True
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return now - last_seen > LAST_SEEN_REFRESH


async def touch_user(email: str, session=None, idp_claims: frozenset | None = None) -> None:
    """Ensure ``email`` exists in the user registry and bump ``last_seen_at``.

    ``idp_claims`` (from the host's ExternalIdentity) are stored when they
    changed or ``LAST_SEEN_REFRESH`` passed since the last write; None leaves
    the stored claims as they are. Works in both persistence modes. When ``session`` is given (DB mode) the
    caller owns commit/rollback; otherwise a short-lived session is opened.
    Never raises: a registry hiccup must not fail the request that caused it.
    """
    if not email:
        return
    now = datetime.now(timezone.utc)
    try:
        if is_database_available():
            if session is not None:
                await _touch_db(session, email, now, idp_claims)
            else:
                session_maker = get_session_maker()
                async with session_maker() as own:
                    await _touch_db(own, email, now, idp_claims)
                    await own.commit()
        else:
            store = get_memory_store()
            user = store.ensure_user(email)
            if _needs_refresh(user.last_seen_at, now):
                user.last_seen_at = now
            _apply_claims(user, idp_claims, now)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("touch_user(%s) failed: %s", email, exc)


def _apply_claims(user, idp_claims: frozenset | None, now: datetime) -> bool:
    """Write the claims onto ``user`` if they changed or are due a refresh."""
    if idp_claims is None:
        return False
    claims = sorted(idp_claims)
    if user.idp_claims == claims and not _needs_refresh(user.idp_claims_at, now):
        return False
    user.idp_claims = claims
    user.idp_claims_at = now
    return True


async def _touch_db(session, email: str, now: datetime, idp_claims: frozenset | None = None) -> None:
    from sqlalchemy import select

    from graphlagoon.db.models import User

    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(email=email, display_name=email.split("@")[0], last_seen_at=now)
        _apply_claims(user, idp_claims, now)
        session.add(user)
        await session.flush()
        return
    changed = _apply_claims(user, idp_claims, now)
    if _needs_refresh(user.last_seen_at, now):
        user.last_seen_at = now
        changed = True
    if changed:
        await session.flush()


async def persisted_idp_claims(email: str) -> tuple[frozenset, datetime | None]:
    """The user's last stored IdP claims and when they were written
    (``(frozenset(), None)`` for a user never seen with claims)."""
    email = (email or "").strip().lower()
    if is_database_available():
        from sqlalchemy import func, select

        from graphlagoon.db.models import User

        async with get_session_maker()() as session:
            row = (
                await session.execute(
                    select(User.idp_claims, User.idp_claims_at)
                    .where(func.lower(User.email) == email)
                    # one person stored under two casings: the newest claims win
                    .order_by(User.idp_claims_at.desc().nulls_last())
                )
            ).first()
        claims, at = (row[0], row[1]) if row else (None, None)
    else:
        same = [u for e, u in get_memory_store().users.items() if e.lower() == email]
        dated = [u for u in same if u.idp_claims_at is not None]
        user = max(dated, key=lambda u: u.idp_claims_at) if dated else (same[0] if same else None)
        claims, at = (user.idp_claims, user.idp_claims_at) if user else (None, None)
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return frozenset(claims or ()), at
