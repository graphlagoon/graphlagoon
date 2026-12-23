"""Where a registered source reads from, and how its last question went.

``Origin`` is what the author of a provider says about it (an API, a topic, a table):
text for people and agents, never a URL or a credential.

The status is written by real questions only — nothing polls a source, which could cost
money or load a service nobody is using. One row per context and source: the last answer,
the last failure's *code* (its message was for whoever asked, and may name their data)
and, when the provider says so, until when its data goes. Recording never breaks a run.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from graphlagoon.db.database import get_session_maker, is_database_available
from graphlagoon.db.memory_store import get_memory_store

logger = logging.getLogger(__name__)

OriginKind = Literal["api", "topic", "database", "computed"]
ORIGIN_KINDS = ("api", "topic", "database", "computed")

#: An automatic enrichment runs after every query of every user: an unchanged state is
#: written at most this often per process.
WRITE_EVERY_SECONDS = 60.0
_last_write: dict[tuple[str, str], tuple[bool, float]] = {}


@dataclass
class Origin:
    """Where a provider's data comes from."""

    kind: OriginKind
    #: "Ledger API", "topic card.declines.v1, through a table": what a person calls it.
    label: str
    #: Data older than this (``TableProviderResult.data_until``) is shown as late.
    max_age_minutes: Optional[float] = None


def validate_origin(origin: Any, owner: str) -> None:
    if origin is None:
        return
    if not isinstance(origin, Origin) or origin.kind not in ORIGIN_KINDS or not (origin.label or "").strip():
        raise ValueError(f"{owner}: origin must be an Origin with a kind ({', '.join(ORIGIN_KINDS)}) and a label")
    if "://" in origin.label:
        raise ValueError(f"{owner}: origin.label is shown to everyone; name the system, not its URL")
    if origin.max_age_minutes is not None and origin.max_age_minutes <= 0:
        raise ValueError(f"{owner}: origin.max_age_minutes must be positive")


def origin_payload(origin: Optional[Origin]) -> Optional[dict]:
    return None if origin is None else {
        "kind": origin.kind, "label": origin.label, "max_age_minutes": origin.max_age_minutes}


def as_utc(value: Any) -> Optional[datetime]:
    """A provider's ``data_until`` as an aware UTC time (a naive one is read as UTC)."""
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def record(context, source: str, provider: str, *, error: Optional[str] = None,
                 data_until: Optional[datetime] = None, duration_ms: Optional[float] = None) -> None:
    if getattr(context, "trial", False):
        return  # a source tried before it was added has no row to keep
    key, ok = (str(context.id), source), error is None
    said, at = _last_write.get(key, (None, 0.0))
    if said is ok and time.monotonic() - at < WRITE_EVERY_SECONDS:
        return
    now = datetime.now(timezone.utc)
    values: dict[str, Any] = {"provider": provider}
    if ok:
        values.update(last_ok_at=now, data_until=data_until, duration_ms=duration_ms)
    else:
        values.update(last_error_at=now, last_error=error)
    try:
        if is_database_available():
            from sqlalchemy.dialects.postgresql import insert

            from graphlagoon.db.models import SourceStatus

            async with get_session_maker()() as session:
                await session.execute(
                    insert(SourceStatus).values(context_id=context.id, source=source, **values)
                    .on_conflict_do_update(index_elements=["context_id", "source"], set_=values)
                )
                await session.commit()
        else:
            get_memory_store().source_status.setdefault((context.id, source), {}).update(values)
        _last_write[key] = (ok, time.monotonic())
    except Exception as exc:  # the answer matters more than its status
        logger.warning("source status not recorded (%s): %s", source, exc)


async def statuses(context_ids: list[UUID]) -> dict[UUID, dict[str, dict]]:
    """``{context_id: {source: row}}`` for the contexts given."""
    out: dict[UUID, dict[str, dict]] = {}
    if not context_ids:
        return out
    if is_database_available():
        from sqlalchemy import select

        from graphlagoon.db.models import SourceStatus

        async with get_session_maker()() as session:
            rows = (await session.execute(
                select(SourceStatus).where(SourceStatus.context_id.in_(context_ids)))).scalars().all()
        for r in rows:
            out.setdefault(r.context_id, {})[r.source] = {
                k: getattr(r, k) for k in
                ("provider", "last_ok_at", "last_error_at", "last_error", "data_until", "duration_ms")}
        return out
    wanted = set(context_ids)
    for (context_id, source), row in get_memory_store().source_status.items():
        if context_id in wanted:
            out.setdefault(context_id, {})[source] = dict(row)
    return out


def _iso(value: Optional[datetime]) -> Optional[str]:
    value = as_utc(value)
    return value.isoformat(timespec="seconds") if value else None


def describe(row: Optional[dict], provider: Optional[str], registered: bool, origin: Optional[dict]) -> dict:
    """What to tell about a source: ``state`` is ``not_registered``, ``not_asked``,
    ``last_failed`` (the last question failed: it may be the question), ``late`` (its
    data is older than its author promises) or ``answered``."""
    # A row left by another provider under the same source name says nothing about this one.
    row = row if row and row.get("provider") == provider else {}
    ok, failed = as_utc(row.get("last_ok_at")), as_utc(row.get("last_error_at"))
    until = as_utc(row.get("data_until"))
    limit = (origin or {}).get("max_age_minutes")
    if not registered:
        state = "not_registered"
    elif not ok and not failed:
        state = "not_asked"
    elif failed and (not ok or failed > ok):
        state = "last_failed"
    elif until and limit and datetime.now(timezone.utc) - until > timedelta(minutes=limit):
        state = "late"
    else:
        state = "answered"
    return {
        "state": state, "last_answer_at": _iso(ok), "last_failure_at": _iso(failed),
        "last_failure": row.get("last_error") if state == "last_failed" else None,
        "data_until": _iso(until), "duration_ms": row.get("duration_ms"),
    }
