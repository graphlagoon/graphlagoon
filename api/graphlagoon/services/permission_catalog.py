"""The fixed catalog of app-level permissions.

Groups & permission rules (``services.permissions``) govern *who* may perform
an action; this module is the single source of truth for *which* actions are
governable. Adding a permission is deliberately a two-line change:

1. add a ``Permission`` entry here;
2. put ``Depends(require_permission("<id>"))`` on the route it protects
   (and hide the matching frontend affordance behind ``can('<id>')``).

``tests/test_admin_registry.py`` fails the build when a
``require_permission("...")`` literal in a router references an id that is
not in this catalog — a rule with no catalog entry would be dead
configuration, and a catalog entry with no gate would be security theater.

Ids follow the ``AuditAction`` shape (``<resource>.<verb>``, exactly one
dot). Permissions default to "everyone" until an admin writes a rule, so a
new catalog entry never changes behavior on upgrade.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Permission:
    id: str
    label: str  # shown in 403 messages and in the admin matrix
    description: str
    # "restricted" for a permission nobody holds until an admin grants it to a group.
    default_mode: str = "everyone"
    # False: being a superuser does not grant it; only a group rule does.
    superuser_holds: bool = True


PERMISSIONS: tuple[Permission, ...] = (
    Permission(
        id="context.create",
        label="Create graph contexts",
        description=(
            "Create new graph contexts from warehouse tables. Also gates "
            "browsing the warehouse catalog (the authoring surface), and "
            "widens query scope: holders may read any table in the "
            "configured catalog.schema allowlist, while everyone else is "
            "restricted to the tables of the context they have open."
        ),
    ),
    Permission(
        id="exploration.save",
        label="Save explorations",
        description=(
            "Save or update explorations. Exploring and querying stay open — "
            "this only gates persisting the result."
        ),
    ),
    Permission(
        id="exploration.edit_graph",
        label="Add your own data to explorations",
        description=(
            "Add nodes, edges and enrichment files to an exploration you can "
            "write. The layer is saved beside the exploration, never in the "
            "context. Viewing a layer someone saved stays open."
        ),
    ),
    Permission(
        id="investigation.create",
        label="Create investigations",
        description=(
            "Open new investigation cases. Working on a case someone shared "
            "with you stays open — this only gates creating one."
        ),
    ),
    Permission(
        id="investigation.upload",
        label="Upload investigation files",
        description=(
            "Upload files (statements, registries, CSV) to investigation cases. "
            "Reading files already in a case stays open to its readers."
        ),
    ),
    Permission(
        id="investigation.decide",
        label="Decide investigations",
        description=(
            "Record a decision on a case (one of its type's outcomes) or review "
            "another person's (four eyes); an outcome that closes the case "
            "freezes it with a hash. Analysing and writing in a case stays open "
            "to its editors."
        ),
    ),
    Permission(
        id="investigation.share",
        label="Share investigations",
        description=(
            "Share a case with named people and assign it. Only the case owner "
            "(or a superuser) can do it; this gate decides who may do it at all."
        ),
    ),
    Permission(
        id="investigation.agent",
        label="Create agent tokens",
        description=(
            "Mint personal tokens that let an AI agent act on investigations "
            "with your access. Only offered when agents are enabled."
        ),
    ),
    Permission(
        id="agent.author",
        label="Let an agent configure the platform",
        description=(
            "Mint an agent token with the author scope: the agent may create graph "
            "contexts (private to you, code held until a person turns it on) and "
            "propose case types and library docs as drafts a superuser publishes. "
            "Nobody holds it until an admin allows a group; being a superuser does "
            "not grant it."
        ),
        default_mode="restricted",
        superuser_holds=False,
    ),
)

PERMISSION_IDS: frozenset[str] = frozenset(p.id for p in PERMISSIONS)

_BY_ID: dict[str, Permission] = {p.id: p for p in PERMISSIONS}


def get_permission(perm_id: str) -> Permission:
    """The catalog entry for ``perm_id``; raises ``KeyError`` for unknown ids
    so a typo in a ``require_permission(...)`` call fails at import time."""
    return _BY_ID[perm_id]
