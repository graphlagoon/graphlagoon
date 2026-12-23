"""Which agent is it? A connection (a token) has a name; several agents on one
connection (subagents, parallel sessions) tell themselves apart with a nickname sent
on each call (``as_agent``): ``Claude Code / extractor``. The server keeps no MCP
session, so a call without it is the connection speaking.

The nickname is what the agent says of itself: it sorts the work, it proves nothing.
Access and revocation are the connection's, whose token stays on every record."""

from __future__ import annotations

import re
from typing import Any, Optional

SEPARATOR = " / "
NICKNAME = re.compile(r"[\w][\w .-]{0,38}[\w]|[\w]")
NAME_MAX = 100


def with_nickname(actor: dict, nickname: Optional[str]) -> dict:
    """The actor as ``nickname``; ValueError when it is not a short plain name."""
    nickname = (nickname or "").strip()
    if not nickname:
        return actor
    if not NICKNAME.fullmatch(nickname):
        raise ValueError("as_agent is a short name: letters, digits, spaces, . _ -, up to 40")
    connection = actor["name"][: NAME_MAX - len(SEPARATOR) - len(nickname)].rstrip()
    return {**actor, "name": f"{connection}{SEPARATOR}{nickname}"}


def same_agent(actor: Optional[dict], token_id: Any, name: Optional[str]) -> bool:
    """Whether a record of ``token_id``/``name`` is this very agent's (its nickname included).
    A record from before names were kept is its connection's."""
    return actor is not None and token_id is not None and str(token_id) == str(actor["token_id"]) and name in (None, actor["name"])


def answers_to(name: Optional[str], address: Optional[str]) -> bool:
    """Whether the agent called ``name`` is meant by ``address``: its full name, its nickname
    alone, or its connection. A connection speaking without a nickname answers for all of its
    own, so that a forgotten ``as_agent`` leaves nothing unread."""
    if not name or not address:
        return False
    connection, _, nickname = name.partition(SEPARATOR)
    if address in (name, connection) or (nickname and address == nickname):
        return True
    return not nickname and address.startswith(name + SEPARATOR)
