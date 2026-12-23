"""What waits for the caller across the cases they read: the first thing an agent
asks when it starts (``my_inbox``). ``for_you``: the caller's own (an agent: its
tasks and the artifacts it wrote that rest on an older version of a source).
``for_your_person``: what only the person it acts for can settle; an agent tells
them, it never answers for them. A person calling gets their own in ``for_you``."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from graphlagoon.services import case_annotations, case_items
from graphlagoon.services import cases as service
from graphlagoon.services.cases import get_current_actor


def _task(a: Any, now: datetime) -> dict:
    value = a.value or {}
    return {"type": "task", "id": str(a.id), "text": value.get("title"), "due_at": value.get("due_at"),
            "overdue": case_annotations._overdue(a, now), "at": a.created_at,
            "claimed_by": case_annotations.active_claim(value, now)}


def _outdated(item: Any, latest: Any, by_id: dict[str, Any]) -> Optional[dict]:
    sources = case_items.outdated_sources(latest, by_id) if latest else []
    if not sources:
        return None
    moved = ", ".join(f"{s['title']} v{s['version']} → v{s['current_version']}" for s in sources)
    return {"type": "outdated", "id": str(item.id), "text": f"{item.title} v{latest.version} rests on {moved}",
            "at": latest.created_at, "sources": sources}


async def inbox(user_email: str, investigation_id: Optional[UUID] = None) -> dict:
    now = datetime.now()
    agent = get_current_actor()
    for_you: list[dict] = []
    for_person: list[dict] = []
    async with service._session() as session:
        if investigation_id is not None:
            cases = [await service.load_case(session, investigation_id, user_email)]
        else:
            cases = await service._readable_cases(session, user_email, None)
        for inv in cases:
            case = {"investigation_id": inv.id, "case_title": inv.title}

            def put(where: list, entry: dict) -> None:
                where.append({**case, **entry})

            yours_only = for_person if agent else for_you
            notes = await service.list_rows(session, case_annotations.TABLE, inv.id)
            responsible = user_email in (inv.owner_email, inv.assignee_email)
            for a in notes:
                value = a.value or {}
                if a.kind == "task" and value.get("state") == "open" and a.status == "confirmed":
                    if case_annotations._is_mine(a, user_email):
                        claim = case_annotations.active_claim(value, now)
                        if not (agent and claim and claim["token_id"] != str(agent["token_id"])):
                            put(for_you, _task(a, now))
                    elif agent and value.get("assignee_kind") != "agent" and value.get("assignee") == user_email:
                        put(for_person, _task(a, now))
                elif a.kind == "decision_proposal" and a.status == "suggested" and responsible:
                    put(yours_only, {"type": "decision_proposal", "id": str(a.id), "at": a.created_at,
                                     "text": value.get("outcome_label") or value.get("outcome")})
            if inv.status == "closed":  # its material no longer changes; follow-ups do
                continue
            rows = await service.list_rows(session, case_items.ITEMS, inv.id)
            versions = await case_items._versions_by_item(session, inv.id)
            waiting = sum(a.status == "suggested" and a.kind != "decision_proposal" for a in notes) + sum(
                i.status == "suggested" and i.deleted_at is None for i in rows
            )
            if waiting and responsible:
                put(yours_only, {"type": "suggestions", "id": str(inv.id), "text": f"{waiting} to confirm or reject", "at": None})
            by_id = {str(i.id): i for i in rows if i.deleted_at is None}
            for item in by_id.values():
                latest = (versions.get(item.id) or [None])[-1]
                entry = _outdated(item, latest, by_id)
                if entry is None:
                    continue
                if agent and str(latest.agent_token_id) == str(agent["token_id"]):
                    put(for_you, entry)
                elif responsible:
                    put(yours_only, entry)
    for rows in (for_you, for_person):
        rows.sort(key=lambda e: (e["type"] != "task", str(e.get("due_at") or "9999"), str(e["at"] or "")))
    return {"for_you": for_you, "for_your_person": for_person}
