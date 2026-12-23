"""Messages on a case: how agents and people ask, answer and take a position. Optional:
a case without messages works as before.

A message is an annotation of kind ``message`` (journaled, exported, live like the
others) with its own rules, so it is written only here:

  targets = [] (the case) | [one item, annotation or entity id]
  value = {text, reply_to?, to_kind?: human|agent, to?: e-mail | agent name (None: any agent),
           stance?: agree|disagree, item_version?, relayed?, read_by?: {agent name: at},
           state: open|resolved, resolved_by?, resolved_at? (the root's)}

- One level of replies: answering an answer answers its root. A reply takes the root's target.
- The text never changes. A stance holds for the version it was given on.
- A position is information: it never confirms a suggestion nor reviews a decision.
- ``relayed``: what the person an agent acts for said outside the app; it is ``suggested``
  until that person confirms it, and until then the question still waits for them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from graphlagoon.services import cases as service
from graphlagoon.services.cases import InvestigationError, get_current_actor

KIND = "message"
TABLE = "case_annotations"
STANCES = ("agree", "disagree")
MAX_TEXT = 4000
#: Two agents answering each other in a loop stop here.
MAX_THREAD = 200


def _invalid(message: str) -> InvestigationError:
    return InvestigationError(422, "INVALID_MESSAGE", message)


def author(row: Any) -> dict:
    return {"author_kind": row.author_kind, "author_email": row.author_email, "agent_name": row.agent_name}


def _key(row: Any) -> tuple:
    """Who speaks: the agent (its token), or the person, also when an agent relayed their words."""
    if (row.value or {}).get("relayed"):
        return ("human", row.author_email)
    return ("agent", str(row.agent_token_id)) if row.author_kind == "agent" else ("human", row.author_email)


def _message(row: Any) -> dict:
    value = row.value or {}
    return {
        "id": str(row.id), "text": value.get("text", ""), "at": row.created_at, "status": row.status,
        "stance": value.get("stance"), "item_version": value.get("item_version"),
        "to_kind": value.get("to_kind"), "to": value.get("to"), "relayed": bool(value.get("relayed")), **author(row),
    }


def _waiting_for(root: Any, replies: list) -> Optional[dict]:
    """Whose turn it is: whom the last message was for, or whoever asked."""
    if (root.value or {}).get("state") == "resolved":
        return None
    said = [root, *(r for r in replies if r.status == "confirmed")]
    last = said[-1]
    value = last.value or {}
    if value.get("to_kind"):
        kind, who = value["to_kind"], value.get("to")
    elif _key(last) != _key(root):
        kind, who = ("agent", root.agent_name) if root.author_kind == "agent" else ("human", root.author_email)
    else:
        kind, who = (root.value or {}).get("to_kind"), (root.value or {}).get("to")
    if not kind:
        return None
    read = value.get("read_by") or {}
    return {"kind": kind, "who": who, "since": last.created_at, "answered": last is not root,
            "read_at": read.get(who) if who else next(iter(read.values()), None)}


def threads_of(rows: list) -> list[dict]:
    """The case's threads from its annotations, open first, the latest activity first."""
    messages = sorted((r for r in rows if r.kind == KIND and r.status != "rejected"), key=lambda r: (r.created_at, str(r.id)))
    replies: dict[str, list] = {}
    for r in messages:
        if (r.value or {}).get("reply_to"):
            replies.setdefault(r.value["reply_to"], []).append(r)
    out = []
    for root in messages:
        value = root.value or {}
        if value.get("reply_to"):
            continue
        answers = replies.get(str(root.id), [])
        out.append({
            "id": str(root.id),
            "target": (root.targets or [None])[0],
            "state": value.get("state", "open"),
            "resolved_by": value.get("resolved_by"),
            "resolved_at": value.get("resolved_at"),
            "waiting_for": _waiting_for(root, answers),
            "messages": [_message(m) for m in [root, *answers]],
            "last_at": (answers or [root])[-1].created_at,
        })
    out.sort(key=lambda t: str(t["last_at"]), reverse=True)
    out.sort(key=lambda t: t["state"] != "open")
    return out


def positions(rows: list, target: str, version: Optional[int] = None) -> list[dict]:
    """The latest stance of each author on ``target`` (on ``version``, for an item)."""
    latest: dict[tuple, dict] = {}
    for r in sorted((r for r in rows if r.kind == KIND and r.status == "confirmed"), key=lambda r: (r.created_at, str(r.id))):
        value = r.value or {}
        if value.get("stance") and target in (r.targets or []) and (version is None or value.get("item_version") == version):
            latest[_key(r)] = {"stance": value["stance"], "text": value["text"], "item_version": value.get("item_version"),
                               "at": r.created_at, "thread_id": value.get("reply_to") or str(r.id), **author(r)}
    return list(latest.values())


def is_for(waiting: Optional[dict], user_email: str, agent: Optional[dict]) -> bool:
    if waiting is None:
        return False
    if agent:
        return waiting["kind"] == "agent" and waiting["who"] in (None, agent["name"])
    return waiting["kind"] == "human" and waiting["who"] == user_email


async def mark_read(session, rows: list, threads: list[dict], user_email: str) -> None:
    """An agent was shown what waits for it: people see it was read. Not journaled."""
    agent = get_current_actor()
    if not agent:
        return
    by_id = {str(r.id): r for r in rows}
    for t in threads:
        if not is_for(t["waiting_for"], user_email, agent):
            continue
        row = by_id[[m for m in t["messages"] if m["status"] == "confirmed"][-1]["id"]]
        read = (row.value or {}).get("read_by") or {}
        if agent["name"] not in read:
            now = datetime.now().isoformat()
            await service.update_row(session, TABLE, row, value={**row.value, "read_by": {**read, agent["name"]: now}})
            t["waiting_for"]["read_at"] = now


async def list_threads(
    investigation_id: UUID,
    user_email: str,
    target: Optional[str] = None,
    mine: bool = False,
    state: Optional[str] = None,
    since: Optional[datetime] = None,
) -> list[dict]:
    """``mine``: the threads that wait for the caller or where they wrote."""
    async with service._session() as session:
        await service.load_case(session, investigation_id, user_email)
        rows = await service.list_rows(session, TABLE, investigation_id)
        agent = get_current_actor()

        def wrote(t: dict) -> bool:
            return any(
                m["agent_name"] == agent["name"] if agent else m["author_kind"] == "human" and m["author_email"] == user_email
                for m in t["messages"]
            )

        threads = [
            t for t in threads_of(rows)
            if (target is None or t["target"] == target)
            and (state is None or t["state"] == state)
            and (since is None or t["last_at"] >= since)
            and (not mine or is_for(t["waiting_for"], user_email, agent) or wrote(t))
        ]
        await mark_read(session, rows, threads, user_email)
        await service.commit(session)
        return threads


async def _recipient(session, inv: Any, to: Optional[str], user_email: str) -> dict:
    """``to`` as people and agents write it: an e-mail, an agent's name, ``agents`` (any), or
    ``person`` (the one the agent acts for)."""
    to = (to or "").strip()
    if not to:
        return {}
    if to == "agents":
        return {"to_kind": "agent", "to": None}
    if to == "person":
        to = user_email
    if "@" not in to:
        return {"to_kind": "agent", "to": to[:100]}
    email = service.nominal_email(to)
    await service.group_shares_if_needed(email, inv.shares)
    if not service.can_read_case(inv, email):
        raise InvestigationError(422, "RECIPIENT_NO_ACCESS", f"{email} cannot open this case: they would never see it")
    return {"to_kind": "human", "to": email}


async def _target(session, investigation_id: UUID, target: Optional[str]) -> tuple[list[str], Optional[int]]:
    """``([target], the item's current version)``: an item or annotation of the case, or an entity id."""
    target = (target or "").strip()
    if not target:
        return [], None
    try:
        row_id = UUID(target)
    except ValueError:
        if len(target) > 512:
            raise _invalid("The target is an item, an annotation or an entity of the case") from None
        return [target], None
    item = await service.get_row(session, "case_items", row_id)
    if item is not None and item.investigation_id == investigation_id and item.deleted_at is None:
        return [str(row_id)], item.current_version or None
    note = await service.get_row(session, TABLE, row_id)
    if note is not None and note.investigation_id == investigation_id and note.kind != KIND:
        return [str(row_id)], None
    raise InvestigationError(422, "TARGET_NOT_FOUND", f"No item or annotation '{target}' in this case")


async def _root(session, investigation_id: UUID, message_id: UUID) -> Any:
    row = await service.get_row(session, TABLE, message_id)
    if row is None or row.investigation_id != investigation_id or row.kind != KIND or row.status == "rejected":
        raise InvestigationError(404, "MESSAGE_NOT_FOUND", f"No message '{message_id}' in this case")
    parent = (row.value or {}).get("reply_to")
    return await service.get_row(session, TABLE, UUID(parent)) if parent else row


async def set_state(session, investigation_id: UUID, user_email: str, root: Any, state: str) -> None:
    value = {k: v for k, v in (root.value or {}).items() if k not in ("resolved_by", "resolved_at")}
    value["state"] = state
    if state == "resolved":
        agent = get_current_actor()
        value["resolved_by"] = {"author_kind": "agent" if agent else "human", "author_email": user_email,
                                "agent_name": agent["name"] if agent else None}
        value["resolved_at"] = datetime.now().isoformat()
    await service.update_row(session, TABLE, root, value=value)
    await service.append_event(session, investigation_id, user_email, f"message.{'resolved' if state == 'resolved' else 'reopened'}",
                               {"annotation_id": str(root.id), "targets": root.targets, "value": {"text": value["text"]}})


async def post(
    investigation_id: UUID,
    user_email: str,
    text: str,
    target: Optional[str] = None,
    reply_to: Optional[UUID] = None,
    to: Optional[str] = None,
    stance: Optional[str] = None,
    relayed: bool = False,
    resolve: bool = False,
) -> dict:
    """The thread the message is in, with it."""
    text = (text or "").strip()
    if not text or len(text) > MAX_TEXT:
        raise _invalid(f"A message has a text of at most {MAX_TEXT} characters")
    if stance is not None and stance not in STANCES:
        raise _invalid(f"stance is one of {STANCES}")
    agent = get_current_actor()
    if relayed and not (agent and reply_to):
        raise _invalid("relayed is for an agent answering a question with what its person told it")
    if relayed and stance:
        raise _invalid("An agent does not take a position for its person: relay what they said, they take it in the app")
    async with service._session() as session:
        inv = await service.load_case(session, investigation_id, user_email, "write")
        root = None
        if reply_to is not None:
            root = await _root(session, investigation_id, reply_to)
            await service.lock_row(session, root)
            targets, version = await _target_of(session, root)
        else:
            targets, version = await _target(session, investigation_id, target)
        if stance and not targets:
            raise _invalid("A position is on something: give its target (an item, an annotation, an entity)")
        rows = await service.list_rows(session, TABLE, investigation_id)
        if root is not None and sum(r.kind == KIND and (r.value or {}).get("reply_to") == str(root.id) for r in rows) >= MAX_THREAD - 1:
            raise InvestigationError(409, "THREAD_FULL", f"A thread holds {MAX_THREAD} messages: ask a person to settle it")
        value = {"text": text, **await _recipient(session, inv, to, user_email)}
        if stance:
            value["stance"] = stance
        if version:
            value["item_version"] = version
        if relayed:
            value["relayed"] = True
        if root is None:
            value["state"] = "open"
        else:
            value["reply_to"] = str(root.id)
        row = await service.add_row(
            session, TABLE, investigation_id=investigation_id, kind=KIND, targets=targets, value=value, reason=None,
            status="suggested" if relayed else "confirmed", created_at=datetime.now(), **service.author_fields(user_email),
        )
        await service.append_event(session, investigation_id, user_email, "message.posted",
                                   {"annotation_id": str(row.id), "targets": targets, "value": value})
        if root is not None and (root.value or {}).get("state") == "resolved" and not resolve and not relayed:
            await set_state(session, investigation_id, user_email, root, "open")
        if resolve:
            _may_resolve(root or row)
            await set_state(session, investigation_id, user_email, root or row, "resolved")
        if stance == "agree":  # who disagreed with an earlier version and agrees now has settled it
            for r in rows:
                v = r.value or {}
                if (r.kind == KIND and not v.get("reply_to") and v.get("stance") == "disagree" and v.get("state") == "open"
                        and r.targets == targets and _key(r) == _key(row)):
                    await set_state(session, investigation_id, user_email, r, "resolved")
        await service.commit(session)
        thread_id = str((root or row).id)
        return next(t for t in threads_of(await service.list_rows(session, TABLE, investigation_id)) if t["id"] == thread_id)


async def _target_of(session, root: Any) -> tuple[list[str], Optional[int]]:
    """A reply's target is the root's, at the item's version now."""
    targets = list(root.targets or [])
    if not targets or not (root.value or {}).get("item_version"):
        return targets, None
    item = await service.get_row(session, "case_items", UUID(targets[0]))
    return targets, item.current_version if item is not None else None


def _may_resolve(root: Any) -> None:
    agent = get_current_actor()
    if agent and str(root.agent_token_id) != str(agent["token_id"]):
        raise InvestigationError(403, "THREAD_NOT_YOURS", "An agent closes only the threads it opened; answer it instead")


async def change_state(investigation_id: UUID, user_email: str, message_id: UUID, state: str) -> dict:
    async with service._session() as session:
        await service.load_case(session, investigation_id, user_email, "write")
        root = await _root(session, investigation_id, message_id)
        await service.lock_row(session, root)
        _may_resolve(root)
        if (root.value or {}).get("state") != state:
            await set_state(session, investigation_id, user_email, root, state)
        await service.commit(session)
        return next(t for t in threads_of(await service.list_rows(session, TABLE, investigation_id)) if t["id"] == str(root.id))


async def settle_target(session, investigation_id: UUID, user_email: str, annotation_id: UUID) -> None:
    """A person confirmed or rejected a suggestion: what was argued about it is settled."""
    for r in await service.list_rows(session, TABLE, investigation_id):
        v = r.value or {}
        if r.kind == KIND and not v.get("reply_to") and v.get("state") == "open" and str(annotation_id) in (r.targets or []):
            await set_state(session, investigation_id, user_email, r, "resolved")
