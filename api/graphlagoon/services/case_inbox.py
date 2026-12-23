"""What waits for the caller across the cases they read: the first thing an agent
asks when it starts (``my_inbox``). ``for_you``: the caller's own (an agent: its
tasks, questions and answers, disagreements with what it wrote, and its artifacts that
rest on an older version of a source).
``for_your_person``: what only the person it acts for can settle; an agent tells
them, it never answers for them. A person calling gets their own in ``for_you``."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from graphlagoon.services import case_annotations, case_items, case_messages
from graphlagoon.services import cases as service
from graphlagoon.services.agent_identity import answers_to, same_agent
from graphlagoon.services.cases import get_current_actor

#: What stops someone first.
ORDER = ("disagreement", "question", "relayed", "answer", "task", "decision_proposal", "outdated", "suggestions")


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
            "at": latest.created_at, "item_id": str(item.id), "sources": sources}


def _wrote(agent: dict, row: Any) -> bool:
    """This agent's work, or (a connection without a nickname) any of its connection's."""
    return str(row.agent_token_id) == str(agent["token_id"]) and (not row.agent_name or answers_to(agent["name"], row.agent_name))


def _name(row: Any) -> str:
    return f"agent {row['agent_name']}" if row.get("agent_name") else row["author_email"]


def _disagreements(notes: list, items: list, versions: dict, threads: list[dict]) -> list[dict]:
    """What someone disagrees with and nobody settled, with every position on it. The author
    of the thing is on its side without having to say so."""
    open_ids = {t["id"] for t in threads if t["state"] == "open"}
    out = []
    # An item's disagreement is with whoever wrote the version it is about.
    things = [(str(i.id), (versions.get(i.id) or [i])[-1], i.title, i.current_version or None) for i in items]
    things += [(str(a.id), a, None, None) for a in notes if a.kind != case_messages.KIND and a.status != "rejected"]
    for key, row, title, version in things:
        positions = case_messages.positions(notes, key, version)
        if not any(p["stance"] == "disagree" and p["thread_id"] in open_ids for p in positions):
            continue
        out.append({"type": "disagreement", "id": key, "target": key, "item_id": key if title else None, "row": row,
                    "text": title or f"{row.kind} {(row.value or {}).get('text') or (row.value or {}).get('tag') or ''}".strip(),
                    "annotation": None if title else {"kind": row.kind, "targets": row.targets, "value": row.value, "status": row.status,
                                                      "reason": row.reason, **case_messages.author(row)},
                    "positions": positions, "at": max(p["at"] for p in positions),
                    "thread_id": next(p["thread_id"] for p in positions if p["stance"] == "disagree" and p["thread_id"] in open_ids)})
    return out


async def entries(session, inv: Any, user_email: str) -> tuple[list[dict], list[dict]]:
    """(for the caller, for the person the calling agent acts for) in one case."""
    now = datetime.now()
    agent = get_current_actor()
    for_you: list[dict] = []
    for_person: list[dict] = []
    persons = for_person if agent else for_you  # what only a person settles
    responsible = user_email in (inv.owner_email, inv.assignee_email)
    notes = await service.list_rows(session, case_annotations.TABLE, inv.id)
    threads = case_messages.threads_of(notes)
    rows = [i for i in await service.list_rows(session, case_items.ITEMS, inv.id) if i.deleted_at is None]

    for a in notes:
        value = a.value or {}
        if a.kind == "task" and value.get("state") == "open" and a.status == "confirmed":
            if case_annotations._is_mine(a, user_email):
                claim = case_annotations.active_claim(value, now)
                if not (agent and claim and not same_agent(agent, claim["token_id"], claim["name"])):
                    for_you.append(_task(a, now))
            elif agent and value.get("assignee_kind") != "agent" and value.get("assignee") == user_email:
                for_person.append(_task(a, now))
        elif a.kind == "decision_proposal" and a.status == "suggested" and responsible:
            persons.append({"type": "decision_proposal", "id": str(a.id), "at": a.created_at,
                            "text": value.get("outcome_label") or value.get("outcome")})
        elif a.kind == case_messages.KIND and a.status == "suggested" and a.author_email == user_email:
            persons.append({"type": "relayed", "id": str(a.id), "thread_id": value["reply_to"], "at": a.created_at,
                            "text": value["text"], "from": f"agent {a.agent_name}"})

    versions = await case_items._versions_by_item(session, inv.id)
    disputed = _disagreements(notes, rows, versions, threads)
    for d in disputed:
        row = d.pop("row")
        if agent and _wrote(agent, row):
            for_you.append(d)
        if responsible:
            persons.append(dict(d))
    known = {d["thread_id"] for d in disputed} if responsible else set()
    for t in threads:
        waiting = t["waiting_for"]
        if waiting is None:
            continue
        last = next(m for m in t["messages"] if m["id"] == waiting["message_id"])
        entry = {"type": "answer" if waiting["answered"] else "question", "id": t["id"], "thread_id": t["id"],
                 "target": t["target"], "text": last["text"], "about": t["messages"][0]["text"] if waiting["answered"] else None,
                 "from": _name(last), "at": last["at"]}
        if case_messages.is_for(waiting, user_email, agent):
            if agent or t["id"] not in known:
                for_you.append(entry)
        elif agent and case_messages.is_for(waiting, user_email, None) and t["id"] not in known:
            for_person.append(entry)
    await case_messages.mark_read(session, inv.id, threads, user_email)

    if inv.status == "closed":  # its material no longer changes; follow-ups do
        return for_you, for_person
    argued = {d["target"] for d in disputed}
    waiting_n = sum(
        a.status == "suggested" and a.kind not in ("decision_proposal", case_messages.KIND) and str(a.id) not in argued for a in notes
    ) + sum(i.status == "suggested" for i in rows)
    if waiting_n and responsible:
        persons.append({"type": "suggestions", "id": str(inv.id), "text": f"{waiting_n} to confirm or reject", "at": None})
    by_id = {str(i.id): i for i in rows}
    for item in rows:
        latest = (versions.get(item.id) or [None])[-1]
        entry = _outdated(item, latest, by_id)
        if entry is None:
            continue
        if agent and _wrote(agent, latest):
            for_you.append(entry)
        elif responsible:
            persons.append(entry)
    return for_you, for_person


async def inbox(user_email: str, investigation_id: Optional[UUID] = None) -> dict:
    out: tuple[list, list] = ([], [])
    async with service._session() as session:
        if investigation_id is not None:
            cases = [await service.load_case(session, investigation_id, user_email)]
        else:
            cases = await service._readable_cases(session, user_email, None)
        for inv in cases:
            for rows, found in zip(out, await entries(session, inv, user_email)):
                rows += [{"investigation_id": inv.id, "case_title": inv.title, **e} for e in found]
        await service.commit(session)
    for rows in out:
        rows.sort(key=lambda e: (ORDER.index(e["type"]), str(e.get("due_at") or "9999"), str(e["at"] or "")))
    return {"for_you": out[0], "for_your_person": out[1]}
