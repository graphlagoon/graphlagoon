"""Finding, listing in short and taking away what was said on the cases.

Search is a case-insensitive substring over titles and texts, in one case or in every
case the caller reads (a case-scoped token: its cases), newest first: phones and account
numbers are not words. Postgres filters it (indexed by migration 020 where ``pg_trgm``
is there); memory mode reads the same way."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from graphlagoon.services import case_items, case_messages
from graphlagoon.services import cases as service
from graphlagoon.services.cases import InvestigationError

MIN_QUERY = 2
#: The very expression migration 020 indexes.
_SEARCHED = "((value ->> 'text') || ' ' || coalesce(value ->> 'title', ''))"


def _like(needle: str) -> str:
    return "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


async def _matches(session, ids: list[UUID], needle: str, limit: int, offset: int) -> list:
    if session is None:
        from graphlagoon.db.memory_store import get_memory_store

        wanted = set(ids)
        rows = [
            r for r in get_memory_store().case_annotations.values()
            if r.investigation_id in wanted and r.kind == case_messages.KIND and r.status != "rejected"
            and needle.lower() in f"{r.value.get('text', '')} {r.value.get('title') or ''}".lower()
        ]
        rows.sort(key=lambda r: (r.created_at, str(r.id)), reverse=True)
        return rows[offset : offset + limit]
    from sqlalchemy import select, text

    model = service._model(case_messages.TABLE)
    found = await session.execute(
        select(model)
        .where(model.investigation_id.in_(ids), text("kind = 'message'"), model.status != "rejected",
               text(f"{_SEARCHED} ILIKE :needle").bindparams(needle=_like(needle)))
        .order_by(model.created_at.desc(), model.id.desc())
        .limit(limit).offset(offset)
    )
    return list(found.scalars().all())


async def search(
    user_email: str, q: str, investigation_id: Optional[UUID] = None, limit: int = 20, offset: int = 0
) -> dict:
    """``{hits, more}``: each message found, with its thread's title and its case."""
    needle = " ".join((q or "").split())
    if len(needle) < MIN_QUERY:
        raise InvestigationError(422, "QUERY_TOO_SHORT", f"Search for at least {MIN_QUERY} characters")
    async with service._session() as session:
        if investigation_id is not None:
            cases = [await service.load_case(session, investigation_id, user_email)]
        else:
            cases = await service._readable_cases(session, user_email, None)
        by_id = {inv.id: inv for inv in cases}
        if not by_id:
            return {"hits": [], "more": False}
        rows = await _matches(session, list(by_id), needle, limit + 1, offset)
        hits = []
        for r in rows[:limit]:
            value = r.value or {}
            root = await service.get_row(session, case_messages.TABLE, UUID(value["reply_to"])) if value.get("reply_to") else r
            asked = (root.value if root is not None else None) or {}
            hits.append({
                "investigation_id": r.investigation_id, "case_title": by_id[r.investigation_id].title,
                "thread_id": str(root.id if root is not None else r.id), "message_id": str(r.id),
                "title": asked.get("title") or cut(asked.get("text", ""), 90), "state": asked.get("state", "open"),
                "target": (r.targets or [None])[0], "at": r.created_at, "status": r.status,
                "snippet": case_items.snippet_of(value.get("text", ""), needle) or cut(value.get("text", ""), 160),
                **case_messages.author(r),
            })
        return {"hits": hits, "more": len(rows) > limit}


def cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def summary(thread: dict) -> dict:
    """A thread in a few lines: what it is about, whose turn it is, how it stands."""
    first, last = thread["messages"][0], thread["messages"][-1]
    stances: dict[tuple, str] = {}
    for m in thread["messages"]:
        if m["stance"] and m["status"] == "confirmed":
            stances[(m["agent_name"], m["author_email"])] = m["stance"]
    who = lambda m: {k: m[k] for k in ("author_kind", "author_email", "agent_name")}  # noqa: E731
    return {
        "id": thread["id"], "title": thread["title"] or cut(first["text"], 90), "target": thread["target"], "state": thread["state"],
        "waiting_for": thread["waiting_for"], "opened_by": who(first), "opened_at": first["at"], "text": cut(first["text"], 200), "stance": first["stance"],
        "replies": len(thread["messages"]) - 1,
        "last": None if last is first else {**who(last), "id": last["id"], "at": last["at"], "text": cut(last["text"], 200)},
        **({"agree": sum(s == "agree" for s in stances.values()), "disagree": sum(s == "disagree" for s in stances.values())} if stances else {}),
    }


# ---------------------------------------------------------------------------
# Taking them away (people only; the route audits it)
# ---------------------------------------------------------------------------


def _name(a: dict) -> str:
    return f"{a['agent_name'] or 'agent'} (agent, for {a['author_email']})" if a["author_kind"] == "agent" else a["author_email"]


def _markdown(case: Any, threads: list[dict], about: dict[str, str]) -> str:
    out = [f"# Discussions · {case.title}", "", f"Case {case.id} · {len(threads)} discussion(s) · taken {datetime.now():%Y-%m-%d %H:%M}", ""]
    for t in threads:
        out += [f"## {t['title'] or cut(t['messages'][0]['text'], 90)}", "",
                f"About {about.get(t['target'] or '', t['target'] or 'the case')} · {t['state']}"
                + (f" · closed by {_name(t['resolved_by'])}" if t.get("resolved_by") else ""), ""]
        depth: dict[str, int] = {}
        for m in case_messages.in_tree(t["messages"]):
            level = depth[m["id"]] = min(depth.get(m["parent"] or "", -1) + 1, 6)
            bar = "> " * level
            notes = [f"{m['stance']}s" + (f" with v{m['item_version']}" if m["item_version"] else "") if m["stance"] else "",
                     "relayed by an agent" + ("" if m["status"] == "confirmed" else ", not confirmed") if m["relayed"] else ""]
            out.append(f"{bar}**{_name(m)}** · {m['at']:%Y-%m-%d %H:%M}" + "".join(f" · {n}" for n in notes if n))
            out.append(bar.rstrip())
            out += [f"{bar}{line}".rstrip() for line in m["text"].splitlines()]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


async def export(investigation_id: UUID, user_email: str, format: str, thread_id: Optional[str] = None):
    from graphlagoon.services.investigation_exports import Export, _dumps

    async with service._session() as session:
        inv = await service.load_case(session, investigation_id, user_email)
        rows = await service.list_rows(session, case_messages.TABLE, investigation_id)
        items = await service.list_rows(session, case_items.ITEMS, investigation_id)
        threads = [t for t in case_messages.threads_of(rows) if thread_id in (None, t["id"])]
        if thread_id and not threads:
            raise InvestigationError(404, "MESSAGE_NOT_FOUND", f"No discussion '{thread_id}' in this case")
        threads.sort(key=lambda t: t["messages"][0]["at"])
        about = {str(i.id): i.title for i in items}
        about.update({str(a.id): f"the {a.kind.replace('_', ' ')} on {', '.join(map(str, a.targets or [])) or 'the case'}"
                      for a in rows if a.kind != case_messages.KIND})
        name = f"discussion{'s' if thread_id is None else ''}-{str(investigation_id)[:8]}{'-' + thread_id[:8] if thread_id else ''}"
        if format == "md":
            return Export(_markdown(inv, threads, about).encode("utf-8"), f"{name}.md", "text/markdown; charset=utf-8")
        body = {"format": "graphlagoon.discussions", "version": 1, "exported_at": datetime.now(), "exported_by": user_email,
                "case": {"id": inv.id, "title": inv.title},
                "discussions": [{**t, "about": about.get(t["target"] or "")} for t in threads]}
        return Export(_dumps(json.loads(json.dumps(body, default=str))), f"{name}.json", "application/json")
