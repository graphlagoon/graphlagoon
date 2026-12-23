"""How a case came to be what it is, read from its journal, versions, messages and
decisions (nothing is generated): what needs the caller and who is on the case
(``collaboration``), one artifact's life (``item_history``) and what a decision
rests on (``decision_story``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from graphlagoon.services import case_annotations, case_inbox, case_items, case_messages
from graphlagoon.services import cases as service
from graphlagoon.services.cases import InvestigationError


def _by(version: Any) -> dict:
    return {"author_kind": version.author_kind, "author_email": version.created_by, "agent_name": version.agent_name}


async def _material(session, inv: Any) -> tuple[dict[str, Any], dict[str, list], list]:
    items = {str(i.id): i for i in await service.list_rows(session, case_items.ITEMS, inv.id)}
    versions = {str(k): v for k, v in (await case_items._versions_by_item(session, inv.id)).items()}
    return items, versions, await service.list_rows(session, case_annotations.TABLE, inv.id)



def _sources(version: Any, items: dict[str, Any]) -> list[dict]:
    return [{"item_id": s["item_id"], "version": s["version"], "title": items[s["item_id"]].title,
             "current_version": items[s["item_id"]].current_version}
            for s in version.based_on or [] if s["item_id"] in items]


def open_questions(item_id: str, items: dict[str, Any], versions: dict[str, list], threads: list[dict]) -> list[dict]:
    """Questions still open on the item or on anything it rests on, however far back."""
    out, seen, queue = [], set(), [item_id]
    while queue:
        current = queue.pop()
        if current in seen or current not in items:
            continue
        seen.add(current)
        out += [{"thread_id": t["id"], "item_id": current, "title": items[current].title, "text": t["messages"][0]["text"]}
                for t in threads
                if t["target"] == current and t["state"] == "open" and not t["messages"][0]["stance"]]
        latest = (versions.get(current) or [None])[-1]
        queue += [s["item_id"] for s in (latest.based_on or [])] if latest else []
    return out


async def item_history(investigation_id: UUID, user_email: str, item_id: UUID) -> dict:
    async with service._session() as session:
        inv = await service.load_case(session, investigation_id, user_email)
        item = await case_items.item_row(session, investigation_id, item_id, deleted_ok=True)
        items, versions, notes = await _material(session, inv)
        threads = case_messages.threads_of(notes)
        key, mine = str(item_id), versions.get(str(item_id), [])
        entries: list[dict] = [
            {"type": "version", "at": v.created_at, "version": v.version, **_by(v), "based_on": _sources(v, items),
             "run": v.run, "checked_sources": v.checked_sources or []}
            for v in mine
        ]
        entries += [{"type": "pinned", "at": v.pinned_at, "version": v.version, "author_kind": "human",
                     "author_email": v.pinned_by, "agent_name": None, "label": v.pin_label} for v in mine if v.pinned_at]
        entries += [{"type": "thread", "at": t["messages"][0]["at"], "thread": t} for t in threads if t["target"] == key]
        for e in await service._list_events(session, investigation_id):
            verb = e.kind.partition(".")[2]
            if (e.payload or {}).get("item_id") == key and e.kind in (
                "item.confirmed", "item.rejected", "item.deleted", "item.restored", "item.sources_checked"
            ):
                entries.append({"type": verb, "at": e.created_at, "author_kind": e.actor_kind or "human",
                                "author_email": e.actor_email, "agent_name": e.agent_name})
        for n, d in enumerate(inv.decisions or [], 1):
            used = [x["version"] for x in d.get("evidence") or [] if x["item_id"] == key]
            if used:
                entries.append({"type": "decision", "at": datetime.fromisoformat(d["decided_at"]), "decision_id": d["id"],
                                "label": f"D{n} · {d['outcome_label']}", "version": used[-1], "author_kind": "human",
                                "author_email": d["decided_by"], "agent_name": (d.get("decided_by_agent") or {}).get("name")})
        entries.sort(key=lambda e: e["at"], reverse=True)
        latest = mine[-1] if mine else None
        used_by = []
        for other_id, rows in versions.items():
            for s in rows[-1].based_on or []:
                if s["item_id"] == key and items[other_id].deleted_at is None:
                    used_by.append({"item_id": other_id, "title": items[other_id].title, "version": rows[-1].version,
                                    "uses_version": s["version"],
                                    "outdated": any(o["item_id"] == key for o in case_items.outdated_sources(rows[-1], items))})
        return {
            "item_id": item.id, "title": item.title, "current_version": item.current_version,
            "based_on": _sources(latest, items) if latest else [],
            "outdated_sources": case_items.outdated_sources(latest, items) if latest else [],
            "used_by": used_by,
            "positions": case_messages.positions(notes, key, item.current_version or None),
            "open_questions": open_questions(key, items, versions, threads),
            "entries": entries,
        }


async def collaboration(investigation_id: UUID, user_email: str, since: Optional[datetime] = None) -> dict:
    """``needs_you`` as the caller's inbox has it for this case, the ``agents`` that acted, and
    the artifacts that changed ``since``."""
    async with service._session() as session:
        inv = await service.load_case(session, investigation_id, user_email)
        items, versions, notes = await _material(session, inv)
        needs, _ = await case_inbox.entries(session, inv, user_email)
        await service.commit(session)  # what an agent was shown is marked read
        events = await service._list_events(session, investigation_id)
        now = datetime.now()
        working = {}
        for a in notes:
            claim = case_annotations.active_claim(a.value or {}, now) if a.kind == "task" else None
            if claim:
                working[(claim["token_id"], claim["name"])] = {"task_id": str(a.id), "title": a.value["title"], "until": claim["until"]}
        agents: dict[str, dict] = {}
        for e in events:
            if e.actor_kind != "agent":
                continue
            token = (str(e.agent_token_id), e.agent_name)
            row = agents.setdefault(token, {"name": e.agent_name, "for": e.actor_email, "versions": 0, "working": working.get(token)})
            row["last_at"] = e.created_at
            row["versions"] += e.kind == "item.version_added"
        changes = []
        for key, rows in versions.items():
            item = items[key]
            fresh = [v for v in rows if since is None or v.created_at > since]
            if not fresh or item.deleted_at is not None:
                continue
            before = fresh[0].version - 1
            changes.append({"item_id": key, "title": item.title, "from_version": before or None,
                            "to_version": fresh[-1].version, "at": fresh[-1].created_at, **_by(fresh[-1])})
        changes.sort(key=lambda c: c["at"], reverse=True)
        return {
            "needs_you": needs,
            "agents": sorted(agents.values(), key=lambda a: (a["working"] is None, -a["last_at"].timestamp())),
            "changes": changes,
        }


async def check_sources(investigation_id: UUID, user_email: str, item_id: UUID, seen: Optional[dict[str, int]] = None) -> dict:
    """"Still valid": a person says the latest version holds against its sources as they are now.
    ``based_on`` does not change: it was made from what it was made from. Each check is kept: what
    was known at a past decision must stay readable. ``seen``: the versions they looked at."""
    async with service._session() as session:
        inv = await service.load_case(session, investigation_id, user_email, "write")
        service.ensure_not_closed(inv)
        item = await case_items.item_row(session, investigation_id, item_id)
        items, versions, _ = await _material(session, inv)
        latest = (versions.get(str(item_id)) or [None])[-1]
        outdated = case_items.outdated_sources(latest, items) if latest else []
        if not outdated:
            raise InvestigationError(409, "NOT_OUTDATED", "Every source of this item is at the version it was made from or checked against")
        moved = next((o for o in outdated if (seen or {}).get(o["item_id"]) not in (None, o["current_version"])), None)
        if moved:
            raise InvestigationError(409, "ITEM_CHANGED", f"“{moved['title']}” is now at version {moved['current_version']}: look at it first")
        await service.lock_row(session, latest)
        now = datetime.now().isoformat()
        fresh = [{"item_id": s["item_id"], "version": s["current_version"], "by": user_email, "at": now} for s in outdated]
        await service.update_row(session, case_items.VERSIONS, latest, checked_sources=[*(latest.checked_sources or []), *fresh])
        await service.append_event(session, investigation_id, user_email, "item.sources_checked",
                                   {"item_id": str(item_id), "title": item.title, "version": latest.version, "sources": outdated})
        await service.commit(session)
        return await case_items._serialize(session, item, user_email)


def _version_at(rows: list, when: datetime) -> int:
    return max((v.version for v in rows if v.created_at <= when), default=0)


async def decision_story(investigation_id: UUID, user_email: str, decision_id: str) -> dict:
    """From the decision back: each version it rests on and what that was made from, who made it,
    who disagreed, what was asked and answered; and what an auditor can check."""
    checks = {c["id"]: c["verified"] for c in await service.verify_decisions(investigation_id, user_email)}
    labels = case_items.evidence_numbers(await case_items.list_items(investigation_id, user_email, include_deleted=True))
    async with service._session() as session:
        inv = await service.load_case(session, investigation_id, user_email)
        number, decision = next(((n, d) for n, d in enumerate(inv.decisions or [], 1) if d["id"] == decision_id), (0, None))
        if decision is None:
            raise InvestigationError(404, "DECISION_NOT_FOUND", f"No decision '{decision_id}' in this case")
        when = datetime.fromisoformat(decision["decided_at"])
        items, versions, notes = await _material(session, inv)
        events = await service._list_events(session, investigation_id)
        state_then: dict[str, str] = {}
        for e in events:
            if e.kind in ("message.resolved", "message.reopened") and e.created_at <= when:
                state_then[(e.payload or {}).get("annotation_id")] = "open" if e.kind == "message.reopened" else "resolved"
        # As the case stood then: what was said or settled later does not belong to how it was decided.
        threads = []
        for t in case_messages.threads_of(notes):
            said = [m for m in t["messages"] if m["at"] <= when]
            if said:
                state = state_then.get(t["id"], "resolved" if case_messages.starts_settled(said[0]) else "open")
                threads.append({"id": t["id"], "target": t["target"], "state": state, "messages": said, "last_at": said[-1]["at"]})
        threads.sort(key=lambda t: t["messages"][0]["at"])
        pinned = [(e["item_id"], e["version"]) for e in decision.get("evidence") or []]
        rests_on, seen, queue = [], set(), list(pinned)
        while queue:
            key, number_v = queue.pop(0)
            if (key, number_v) in seen or key not in items:
                continue
            seen.add((key, number_v))
            v = next((v for v in versions.get(key, []) if v.version == number_v), None)
            if v is None:  # a live item used before it had versions
                rests_on.append({"item_id": key, "title": items[key].title, "kind": items[key].kind, "version": number_v,
                                 "label": None, "pinned": False, "based_on": [], "sources_recorded": False, "outdated": [],
                                 "threads": [], "author_kind": items[key].author_kind, "author_email": items[key].author_email,
                                 "agent_name": items[key].agent_name, "at": items[key].created_at, "from_file": False})
                continue
            checked = {c["item_id"]: c["version"] for c in v.checked_sources or [] if datetime.fromisoformat(c["at"]) <= when}
            sources = _sources(v, items)
            for s in sources:
                del s["current_version"]  # now, not then
                s["version_then"] = _version_at(versions.get(s["item_id"], []), when)
                s["label"] = labels.get((s["item_id"], s["version"]))
            rests_on.append({
                "item_id": key, "title": items[key].title, "kind": items[key].kind, "version": number_v,
                "label": labels.get((key, number_v)), "pinned": (key, number_v) in pinned, "at": v.created_at, **_by(v),
                "based_on": sources,
                "sources_recorded": bool(sources),
                # An upload or a query run is a beginning: it has no source in the case to record.
                "from_file": items[key].subkind in ("upload", "csv") or bool(v.run),
                "outdated": [s for s in sources
                             if s["version"] and s["version_then"] > max(s["version"], checked.get(s["item_id"], 0))],
                "threads": [t for t in threads if t["target"] == key],
            })
            queue += [(s["item_id"], s["version"]) for s in sources]
        settled = [
            {"annotation_id": str(a.id), "kind": a.kind, "targets": a.targets, "value": a.value, "status": a.status,
             "decided_by": a.confirmed_by, "at": a.confirmed_at, "author_kind": a.author_kind, "author_email": a.author_email,
             "agent_name": a.agent_name, "threads": [t for t in threads if t["target"] == str(a.id)]}
            for a in notes
            if a.confirmed_at and a.confirmed_at <= when and a.kind not in (case_messages.KIND, "decision_proposal")
            and any(t["target"] == str(a.id) for t in threads)
        ]
        people: dict[tuple, dict] = {}
        for e in events:
            if e.created_at > when and (e.payload or {}).get("id") != decision_id:
                continue
            kind = e.actor_kind or "human"
            row = people.setdefault((kind, str(e.agent_token_id or e.actor_email), e.agent_name), {
                "author_kind": kind, "author_email": e.actor_email, "agent_name": e.agent_name,
                "versions": 0, "messages": 0, "reviewed": 0, "decisions": 0})
            row["versions"] += e.kind == "item.version_added"
            row["messages"] += e.kind == "message.posted"
            row["reviewed"] += e.kind.endswith((".confirmed", ".rejected"))
            row["decisions"] += e.kind == "decision.recorded"

        # What was stale in the case then and the decision did not rest on: an auditor should not
        # read "nothing it used was out of date" as "nothing was".
        used = {key for key, _ in seen}
        stale_elsewhere = []
        for key, rows in versions.items():
            n = _version_at(rows, when)
            if key in used or not n or (items[key].deleted_at and items[key].deleted_at <= when):
                continue
            v = next(x for x in rows if x.version == n)
            checked = {c["item_id"]: c["version"] for c in v.checked_sources or [] if datetime.fromisoformat(c["at"]) <= when}
            if any(s["version"] and _version_at(versions.get(s["item_id"], []), when) > max(s["version"], checked.get(s["item_id"], 0))
                   for s in v.based_on or []):
                stale_elsewhere.append({"item_id": key, "title": items[key].title, "version": n})

        return {
            "decision": {**decision, "number": number},
            "rests_on": rests_on,
            "settled": settled,
            "participants": list(people.values()),
            "checks": {
                "record_intact": checks.get(decision_id, False),
                "hash_covers_agents": int(decision.get("hash_version") or 1) >= 2,
                "outdated": [{"item_id": r["item_id"], "title": r["title"], "sources": r["outdated"]} for r in rests_on if r["outdated"]],
                "outdated_not_used": stale_elsewhere,
                "not_pinned": [{"item_id": r["item_id"], "title": r["title"], "version": r["version"]} for r in rests_on if not r["pinned"]],
                "sources_not_recorded": [{"item_id": r["item_id"], "title": r["title"]} for r in rests_on
                                         if not r["sources_recorded"] and not r["from_file"]],
                "open_threads": [{"thread_id": t["id"], "target": t["target"], "text": t["messages"][0]["text"], "stance": t["messages"][0]["stance"]}
                                 for t in threads if t["state"] == "open"],
            },
        }
