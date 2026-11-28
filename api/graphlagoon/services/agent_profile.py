"""Who a caller acts for and what is left to people: the answer an agent
otherwise finds by hitting each wall (a blind trial took ten calls to conclude
it could configure nothing, and nothing said who could)."""

from __future__ import annotations

from typing import Optional

from graphlagoon.mcp.registry import AGENT_EXEMPT_ROUTES, HUMAN_ONLY
from graphlagoon.services.permission_catalog import PERMISSIONS
from graphlagoon.services.permissions import check_permission

# Where a person does what no tool does. Paths are the app's own pages.
PEOPLE_DO = {
    "contexts": "A person who can write a context edits it on the Contexts page (attaching a source needs "
    "context.create). An agent with an author-scoped token creates contexts private to the person and edits "
    "those nobody else sees (apply_config); sharing one, and turning on code an agent wrote, is the person's.",
    "case_types_and_library": "Case types, playbooks, report templates and saved mappings are written by a "
    "superuser in the admin area (/admin). An agent with an author-scoped token proposes them as drafts "
    "(apply_config) that a superuser publishes in Library. Every agent reads them: get_case_type, get_playbook.",
    "author_scope": "An author-scoped token is minted under Agents (/settings/agents) by someone an admin "
    "allowed to (permission agent.author, granted to a group; being a superuser does not grant it).",
    "access": "Sharing, groups, permissions and agent tokens are a person's: the Share dialog, the admin "
    "area, and Agents in the account menu (/settings/agents).",
}


async def profile(user_email: str, actor: Optional[dict]) -> dict:
    allowed = {}
    for permission in sorted(PERMISSIONS, key=lambda p: p.id):
        allowed[permission.id] = (await check_permission(user_email, permission.id)).allowed
    people_only = sorted({why[len(HUMAN_ONLY):].strip() for why in AGENT_EXEMPT_ROUTES.values() if why.startswith(HUMAN_ONLY)})
    scope = (actor or {}).get("scope") or "user"
    return {
        "acting_for": user_email,
        # What this token may write beyond cases and explorations.
        "configures": scope == "author",
        "agent": None if actor is None else {
            "name": actor.get("name"),
            "scope": actor.get("scope") or "user",
            "investigation_ids": list(actor.get("investigation_ids") or []),
        },
        # The person's permissions; an agent never has more, and being a superuser does not extend to it.
        "permissions": allowed,
        "people_only": people_only,
        "people_do": PEOPLE_DO,
    }
