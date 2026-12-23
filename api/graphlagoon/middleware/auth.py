from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from typing import Callable, Optional, Union
from collections import deque
from collections.abc import Awaitable, Iterable, Mapping
from dataclasses import dataclass, field
from contextvars import ContextVar
import inspect
import logging
import re
import secrets
import time

from graphlagoon.config import get_settings
from graphlagoon.utils.sharing import reset_group_shares
from graphlagoon.services.session import (
    REQUESTED_WITH_HEADER,
    REQUESTED_WITH_VALUE,
    SESSION_COOKIE,
    session_email,
)

logger = logging.getLogger(__name__)

DEV_DEFAULT_EMAIL = "dev@graphlagoon.local"

MAX_IDP_CLAIMS = 500  # values kept per request; an IdP token is not a free-form payload


@dataclass(frozen=True)
class ExternalIdentity:
    """What a host's ``user_provider`` may return instead of a bare e-mail
    when an identity layer sits in front of graphlagoon (Entra ID, Okta…).

    ``email`` stays the identity key (owner of explorations, superusers,
    shares). ``claims`` add group memberships: a group member of kind
    ``idp_claim`` with value ``"roles:graph.analyst"`` matches
    ``claims={"roles": ["Graph.Analyst"]}``. ``idp_email`` is the e-mail the
    identity layer saw; when given, it must be the same person as ``email``
    (``auth_idp_email_must_match``). The host validates the IdP token;
    graphlagoon trusts what the provider returns, in process.
    """

    email: str
    claims: Mapping[str, Iterable[str]] = field(default_factory=dict)
    idp_email: Optional[str] = None


def normalize_claims(claims: Optional[Mapping[str, Iterable[str]]]) -> frozenset:
    """``{"roles": ["A"]}`` → ``frozenset({"roles:a"})``: lowercased,
    stripped, empty dropped, capped at ``MAX_IDP_CLAIMS``."""
    out: set[str] = set()
    for name, values in (claims or {}).items():
        name = str(name or "").strip().lower()
        if not name:
            continue
        if isinstance(values, (str, int, float)):
            values = [values]
        for value in values or ():
            value = str(value or "").strip().lower()
            if value:
                out.add(f"{name}:{value}")
            if len(out) >= MAX_IDP_CLAIMS:
                return frozenset(out)
    return frozenset(out)


# Type for custom user provider: sync or async callable that takes Request and
# returns an email or an ExternalIdentity
UserProvider = Callable[
    [Request],
    Union[str, ExternalIdentity, Awaitable[Union[str, ExternalIdentity]]],
]

# Global user provider (set by configure_auth)
_user_provider: Optional[UserProvider] = None


def configure_auth(user_provider: Optional[UserProvider] = None) -> None:
    """Configure authentication with optional custom user provider.

    When mounting graphlagoon in an existing FastAPI app that already has auth,
    use this to tell graphlagoon how to extract the user email from requests.

    Args:
        user_provider: Callable that extracts user email from request.
                      Can be sync or async. Called for each request.

    Example:
        # Use existing user from parent app's middleware
        def get_user_from_parent_auth(request: Request) -> str:
            return request.state.current_user.email

        configure_auth(user_provider=get_user_from_parent_auth)

        # Or async version
        async def get_user_async(request: Request) -> str:
            user = await get_user_from_token(request.headers.get("Authorization"))
            return user.email

        configure_auth(user_provider=get_user_async)
    """
    global _user_provider
    _user_provider = user_provider


def get_user_provider() -> Optional[UserProvider]:
    """Get the configured user provider."""
    return _user_provider


# The actor of the current request: None for a person, or
# {"kind": "agent", "token_id", "name", "owner_email", "scope",
# "investigation_ids"} for an agent token. A ContextVar so services (journal, audit) can attribute writes
# without threading the request through every call.
_current_actor: ContextVar[Optional[dict]] = ContextVar(
    "graphlagoon_actor", default=None
)

# (email, normalized claims) the host's provider handed over for this request;
# None when it returned a bare e-mail or no provider is configured.
_current_idp: ContextVar[Optional[tuple]] = ContextVar("graphlagoon_idp", default=None)


def current_idp_claims(email: str) -> Optional[frozenset]:
    """The claims on this request when ``email`` is the person making it,
    else None (the caller falls back to the user's persisted claims)."""
    current = _current_idp.get()
    if current is None or current[0] != (email or "").strip().lower():
        return None
    return current[1]


def _unpack_provider_result(result, settings):
    """``(email, claims, error)`` from what the provider returned: a bare
    e-mail (claims None) or an ExternalIdentity."""
    if not isinstance(result, ExternalIdentity):
        return result, None, None
    email = (result.email or "").strip()
    if not email:
        return None, None, None
    idp_email = (result.idp_email or "").strip()
    if (
        idp_email
        and settings.auth_idp_email_must_match
        and idp_email.lower() != email.lower()
    ):
        return None, None, JSONResponse(
            status_code=401, content={"detail": _IDENTITY_MISMATCH_DETAIL}
        )
    return email, normalize_claims(result.claims), None


_IDENTITY_MISMATCH_DETAIL = {
    "error": {
        "code": "IDENTITY_MISMATCH",
        "message": "The identity provider's session belongs to someone other "
        "than the graphlagoon login; sign out of both and sign in again.",
        "details": {},
    }
}


AGENT_REQUEST_ACTION = "agent.request"  # usage_logs line per agent request (the shared counter)


class _MemoryWindows:
    """shortcut: fixtures still call ``auth._agent_request_times.clear()``; the
    windows live on the InMemoryStore now. Drop once the fixtures stop."""

    def clear(self) -> None:
        from graphlagoon.db.memory_store import get_memory_store

        get_memory_store().agent_request_times.clear()


_agent_request_times = _MemoryWindows()


def get_current_actor() -> Optional[dict]:
    """The agent acting in this request, or None when a person is."""
    return _current_actor.get()


async def _agent_rate_limited(token_id, owner_email: str, limit_per_minute: int) -> bool:
    """Sliding minute per token in the shared store: the ``usage_logs`` table in
    Postgres (every worker counts the same rows), the InMemoryStore otherwise."""
    from datetime import datetime, timedelta

    from graphlagoon.db.database import get_session_maker, is_database_available

    if not is_database_available():
        from graphlagoon.db.memory_store import get_memory_store

        now = time.monotonic()
        window = get_memory_store().agent_request_times.setdefault(token_id, deque())
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= limit_per_minute:
            return True
        window.append(now)
        return False

    from sqlalchemy import func, select

    from graphlagoon.db.models import UsageLog

    now = datetime.now()
    async with get_session_maker()() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(UsageLog)
            .where(
                UsageLog.action == AGENT_REQUEST_ACTION,
                UsageLog.resource_id == token_id,
                UsageLog.created_at >= now - timedelta(seconds=60),
            )
        )
        if (count or 0) >= limit_per_minute:
            return True
        session.add(
            UsageLog(
                user_email=owner_email,
                action=AGENT_REQUEST_ACTION,
                resource_type="agent_token",
                resource_id=token_id,
                created_at=now,
            )
        )
        await session.commit()
    return False


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": {"error": {"code": code, "message": message, "details": {}}}},
    )


def _bearer_agent_token(request: Request) -> Optional[str]:
    from graphlagoon.services.agent_tokens import TOKEN_PREFIX

    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer" and value.startswith(TOKEN_PREFIX):
        return value
    # The mcp-bridge sends it here when Authorization carries the Databricks
    # OAuth token that gets it through the Apps proxy (FA.5).
    value = request.headers.get("x-graphlagoon-agent-token", "").strip()
    return value if value.startswith(TOKEN_PREFIX) else None


# Headers to check for user email (in order of priority)
EMAIL_HEADERS = [
    "x-forwarded-email",  # Used by Databricks proxy
]
# What the Databricks Apps proxy forwards; the admin overview reports which
# of these a request carried (names only), so an operator can confirm the
# platform forwards the access token before switching auth_mode.
FORWARDED_HEADER_NAMES = (
    "x-forwarded-email",
    "x-forwarded-user",
    "x-forwarded-preferred-username",
    "x-forwarded-access-token",
    "x-real-ip",
)
ACCESS_TOKEN_HEADER = "x-forwarded-access-token"

# Dev-mode fallback for the session cookie secret: sessions end with the process.
_dev_session_secret = secrets.token_urlsafe(32)


def session_secret(settings) -> Optional[str]:
    if settings.auth_session_secret:
        return settings.auth_session_secret
    return _dev_session_secret if settings.dev_mode else None


def _databricks_access_token(request: Request) -> Optional[str]:
    """A Databricks *user* token on the request: forwarded by the Apps proxy,
    or sent as ``Authorization: Bearer`` by a CLI caller (an agent token is
    not one — ``_bearer_agent_token`` owns those)."""
    from graphlagoon.services.agent_tokens import TOKEN_PREFIX

    forwarded = request.headers.get(ACCESS_TOKEN_HEADER, "").strip()
    if forwarded:
        return forwarded
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer" and value and not value.startswith(TOKEN_PREFIX):
        return value
    return None


def _verdict_error(verdict) -> Optional[JSONResponse]:
    if verdict.status == "unavailable":
        return _error(
            503,
            "IDENTITY_VERIFICATION_UNAVAILABLE",
            "The workspace could not be reached to verify your identity; try again shortly.",
        )
    if verdict.status != "verified" or not verdict.email:
        return _error(401, "IDENTITY_TOKEN_INVALID", "The Databricks token is invalid or expired.")
    return None


async def resolve_person_identity(request: Request, settings):
    """``(email, None)`` for the person behind the request, ``(None, None)``
    when the request carries no identity, ``(None, error_response)`` when it
    carries one the server cannot accept.

    ``auth_mode=header``: the forwarded e-mail, as the proxy set it.
    ``auth_mode=databricks``: every identity is verified with the workspace
    (``services.identity_verification``), in this order: the forwarded e-mail
    with its forwarded access token (Databricks Apps proxy); a Bearer user
    token (CLI); the session cookie of the app-hosted sign-in (browser).
    """
    header = request.headers.get("x-forwarded-email", "").strip() or None
    if settings.auth_mode != "databricks":
        return header, None

    from graphlagoon.services.identity_verification import get_identity_verifier

    verifier = get_identity_verifier()
    token = _databricks_access_token(request)
    if header:
        if not token:
            return None, _error(
                401,
                "IDENTITY_TOKEN_REQUIRED",
                "auth_mode=databricks needs the forwarded access token next to "
                f"X-Forwarded-Email (header {ACCESS_TOKEN_HEADER}).",
            )
        verdict = await verifier.verify(token)
        error = _verdict_error(verdict)
        if error is not None:
            return None, error
        if verdict.email.strip().lower() != header.lower():
            return None, _error(
                401, "IDENTITY_MISMATCH", "The forwarded e-mail does not match the token's owner."
            )
        return header, None
    if token:
        verdict = await verifier.verify(token)
        error = _verdict_error(verdict)
        if error is not None:
            return None, error
        return verdict.email.strip(), None
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        email = session_email(cookie, session_secret(settings))
        if email is None:
            return None, _error(401, "SESSION_INVALID", "Your session is invalid or expired; sign in again.")
        if request.method not in ("GET", "HEAD", "OPTIONS") and (
            request.headers.get(REQUESTED_WITH_HEADER, "").strip().lower() != REQUESTED_WITH_VALUE
        ):
            return None, _error(
                403,
                "CSRF_HEADER_REQUIRED",
                f"Requests with a session cookie need the header {REQUESTED_WITH_HEADER}: {REQUESTED_WITH_VALUE}.",
            )
        return email, None
    return None, None


async def bind_agent_to_proxy_identity(request: Request, actor: dict) -> Optional[JSONResponse]:
    """In ``auth_mode=databricks`` an agent token is only good in the hands
    of its owner: when the request also carries a verified person (the
    proxy's forwarded headers, a Bearer user token, a session), that person
    must be the token's owner. With no person on the request (local dev, a
    host without a proxy) the token alone keeps working."""
    settings = get_settings()
    if settings.auth_mode != "databricks":
        return None
    email, error = await resolve_person_identity(request, settings)
    if error is not None:
        return error
    if email is None:
        return None
    if email.lower() != actor["owner_email"].lower():
        return _error(
            403,
            "AGENT_TOKEN_IDENTITY_MISMATCH",
            "This agent token belongs to someone else; sign in as its owner or use your own token.",
        )
    return None


# The OAuth endpoints MCP clients call before anyone is signed in
# (mcp/server.py::mount_mcp_oauth), under whatever prefix the app is mounted at.
OAUTH_PUBLIC_ENDINGS = ("/authorize", "/token", "/register", "/revoke")


OAUTH_DISCOVERY_DOCS = ("oauth-protected-resource", "oauth-authorization-server", "openid-configuration")


def is_oauth_public_path(path: str) -> bool:
    """The OAuth endpoints and discovery documents, never an API route: every
    API path contains ``/api/``, so a crafted ``/api/…/.well-known/…`` or
    ``/api/…/token`` still goes through authentication."""
    if not get_settings().mcp_oauth_enabled or "/api/" in path:
        return False
    path = path.rstrip("/")
    if "/.well-known/" in path:
        return path.split("/.well-known/", 1)[1].split("/", 1)[0] in OAUTH_DISCOVERY_DOCS
    return path.endswith(OAUTH_PUBLIC_ENDINGS)


def is_mcp_path(path: str) -> bool:
    """The MCP endpoint, not an API route whose last segment is "mcp"."""
    return "/api/" not in path and "/.well-known/" not in path and path.rstrip("/").endswith("/mcp")


def mcp_token_required() -> JSONResponse:
    return _error(401, "AGENT_TOKEN_REQUIRED", "MCP needs an agent token (Bearer glt_…) or an OAuth sign-in.")


def with_mcp_challenge(response: JSONResponse) -> JSONResponse:
    """A 401 from /mcp tells an OAuth client where to start (RFC 9728 §5.1)."""
    if response.status_code == 401 and get_settings().mcp_oauth_enabled:
        from graphlagoon.services.mcp_oauth import SCOPE, resource_metadata_url

        response.headers["WWW-Authenticate"] = (
            f'Bearer resource_metadata="{resource_metadata_url()}", scope="{SCOPE}"'
        )
    return response


def oauth_audience_error(actor: dict, on_mcp: bool) -> Optional[JSONResponse]:
    """An OAuth token works on this server's /mcp only (RFC 8707 audience)."""
    if actor.get("token_kind") != "oauth":
        return None
    if not on_mcp:
        return _error(403, "AGENT_FORBIDDEN", "A token from an OAuth connection works on MCP only.")
    from graphlagoon.services.mcp_oauth import _same_resource, mcp_resource_url

    if not actor.get("resource") or not _same_resource(actor["resource"], mcp_resource_url()):
        return _error(401, "INVALID_AGENT_TOKEN", "This token was issued for another server.")
    return None


def is_page_request(request: Request) -> bool:
    """A browser asking for the SPA (not the API, not MCP): in
    ``auth_mode=databricks`` it is served without identity so the sign-in
    page can load."""
    path = request.url.path
    if request.method != "GET" or "/api/" in path or path.rstrip("/").endswith("/mcp"):
        return False
    return "text/html" in request.headers.get("accept", "")


def log_auth_posture(settings) -> None:
    """Startup warning when the deployment trusts an unverified header."""
    if settings.databricks_mode and settings.auth_mode == "header":
        if settings.dev_mode:
            logger.warning(
                "dev_mode is on and auth_mode=header: anonymous requests become %s and "
                "X-Forwarded-Email is trusted unverified. Set GRAPH_LAGOON_DEV_MODE=false "
                "and GRAPH_LAGOON_AUTH_MODE=databricks for a workspace-verified identity.",
                DEV_DEFAULT_EMAIL,
            )
        else:
            logger.warning(
                "auth_mode=header: X-Forwarded-Email is trusted as the proxy set it. "
                "GRAPH_LAGOON_AUTH_MODE=databricks verifies every identity with the workspace."
            )


# Where an agent token may go (05 §6): the case routes, explorations, the
# graph queries of a context, /config and MCP. Everything else is 403.
_UUID = r"[0-9a-fA-F-]{36}"
AGENT_ALLOWED_PATHS = re.compile(
    r"^(/api/investigations(/|$)"
    r"|/api/explorations(/|$)"
    r"|/api/graph-contexts/" + _UUID + r"/(subgraph|expand|query|cypher|nodes/batch"
    r"|schema-drift|explorations|enrichment)(/|$)"
    r"|/api/config$"
    # The org's case types, library and authoring catalog: read-only, the REST
    # twins of get_case_type / get_playbook (an integration reads a type's
    # required fields before opening a case).
    r"|/api/org/"
    r"|/mcp$)"
)
_CASE_PATH = re.compile(r"^/api/investigations(?:/(" + _UUID + r"))?(?:/|$)")
# A case-scoped token stays inside its cases: no explorations or context queries
# outside a case (the MCP tools that touch a context all take the case), only
# the org's reads, /config and MCP besides.
_CASE_SCOPE_EXTRA_PATHS = re.compile(r"^(/api/config$|/api/org/|/mcp$)")


def agent_path_allowed(path: str, actor: Optional[dict] = None) -> bool:
    """Whether an agent token may reach ``path`` (mount prefixes stripped);
    a case-scoped token only reaches the cases it names."""
    if not AGENT_ALLOWED_PATHS.match(path):
        return False
    if actor and actor.get("scope") == "case":
        m = _CASE_PATH.match(path)
        if m is None:
            return bool(_CASE_SCOPE_EXTRA_PATHS.match(path))
        if m.group(1) and m.group(1).lower() not in actor.get("investigation_ids", []):
            return False
    return True


class AuthMiddleware(BaseHTTPMiddleware):
    """Middleware to extract user email from request headers or custom provider.

    If a custom user_provider was configured via configure_auth(), it will be
    used to extract the user email. Otherwise, checks standard headers:
    - X-Forwarded-Email: set by the authenticating proxy (Databricks Apps);
      in ``auth_mode=databricks`` verified against the workspace together
      with X-Forwarded-Access-Token, or replaced by a Bearer user token or
      the sign-in session cookie (``resolve_person_identity``).

    An agent token (``Authorization: Bearer glt_…`` or
    ``X-Graphlagoon-Agent-Token``) wins over all of that and, in
    ``auth_mode=databricks``, must belong to the person on the request.

    In dev mode, uses a default email if no user is found.

    ``/api/admin`` must never be added to PUBLIC_PATHS/PUBLIC_PREFIXES — the
    admin router relies on the identity resolved here (guarded by a test).
    """

    # Paths that don't require authentication. The API docs (/docs, /openapi.json,
    # /redoc) are not among them: when ``api_docs_enabled`` serves them, they sit
    # behind the same login as the API, standalone or mounted under a prefix.
    PUBLIC_PATHS = {"/health", "/favicon.ico"}
    # Prefixes that don't require authentication (for static files)
    PUBLIC_PREFIXES = ("/static/",)
    # The app-hosted sign-in (routers/auth.py): reached before any identity
    # exists, under whatever prefix the app is mounted at.
    PUBLIC_SUFFIXES = ("/api/auth/login", "/api/auth/callback")

    async def dispatch(self, request: Request, call_next):
        # Skip auth for public paths
        if request.url.path in self.PUBLIC_PATHS:
            return await call_next(request)

        # Skip auth for public prefixes (static files)
        for prefix in self.PUBLIC_PREFIXES:
            if request.url.path.startswith(prefix):
                return await call_next(request)
        # A parent app's AuthMiddleware already resolved the identity (the
        # mountable app installs its own; a host that installs one too must
        # not count an agent request twice).
        if getattr(request.state, "user_email", None):
            return await call_next(request)

        # OAuth discovery, authorize, token, register, revoke: no identity yet.
        if is_oauth_public_path(request.url.path):
            return await call_next(request)

        settings = get_settings()
        _current_actor.set(None)
        _current_idp.set(None)
        reset_group_shares()  # group-share membership is resolved per request

        # An agent token wins over proxy headers: the agent acts *for* its
        # owner, and every write must say so.
        raw_token = _bearer_agent_token(request)
        if raw_token is not None:
            response = await self._dispatch_agent(request, call_next, raw_token)
            if is_mcp_path(request.url.path) and isinstance(response, JSONResponse):
                return with_mcp_challenge(response)
            return response
        if is_mcp_path(request.url.path) and settings.mcp_oauth_enabled:
            return with_mcp_challenge(mcp_token_required())

        # The sign-in itself needs no identity (people only: an agent token
        # was already answered above).
        if request.url.path.rstrip("/").endswith(self.PUBLIC_SUFFIXES):
            return await call_next(request)

        user_email = None
        idp_claims = None

        # First, try custom user provider if configured. A provider that
        # raises is a failed authentication, never a fall-through to the
        # (forgeable) header.
        if _user_provider is not None:
            try:
                result = _user_provider(request)
                if inspect.isawaitable(result):
                    result = await result
            except Exception as exc:
                logger.warning("user_provider failed: %s: %s", type(exc).__name__, exc)
                return _error(401, "AUTH_PROVIDER_FAILED", "The host's authentication rejected the request.")
            user_email, idp_claims, error = _unpack_provider_result(result, settings)
            if error is not None:
                return error

        # If no custom provider (or it returned nothing), the request's own
        # identity: the forwarded header, verified in auth_mode=databricks.
        if not user_email:
            user_email, error = await resolve_person_identity(request, settings)
            if error is not None:
                return error

        # In dev mode, use default email if nothing found
        if not user_email:
            if settings.dev_mode:
                user_email = DEV_DEFAULT_EMAIL
            elif settings.auth_mode == "databricks" and is_page_request(request):
                # The SPA itself: it renders the sign-in page for a visitor.
                return await call_next(request)
            else:
                # Return the response directly: an HTTPException raised from a
                # BaseHTTPMiddleware sits above the exception handlers and
                # would surface as a 500 with a traceback instead of a 403.
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": {
                            "error": {
                                "code": "FORBIDDEN",
                                "message": (
                                    "Access denied. Sign in first."
                                    if settings.auth_mode == "databricks"
                                    else "Access denied. Authentication header required. "
                                    f"Expected header: {', '.join(EMAIL_HEADERS)}"
                                ),
                                "details": {},
                            }
                        }
                    },
                )

        # Store email in request state
        request.state.user_email = user_email
        if idp_claims is not None:
            request.state.idp_claims = idp_claims
            _current_idp.set((user_email.strip().lower(), idp_claims))

        # Register the user (DB *and* memory mode) and bump last_seen_at;
        # the claims are kept for checks made when the user is not on the request.
        from graphlagoon.services.users import touch_user

        await touch_user(user_email, idp_claims=idp_claims)

        return await call_next(request)

    async def _dispatch_agent(self, request: Request, call_next, raw_token: str):
        actor, error = await authenticate_agent(raw_token)
        if error is None:
            error = oauth_audience_error(actor, on_mcp=is_mcp_path(request.url.path))
        if error is None:
            error = await bind_agent_to_proxy_identity(request, actor)
        if error is not None:
            return error
        path = request.url.path
        for prefix in (request.scope.get("root_path", ""), "/graphlagoon"):
            if prefix and path.startswith(prefix + "/"):
                path = path[len(prefix):]
        if not agent_path_allowed(path, actor) or (
            actor["scope"] == "case"
            and request.method != "GET"
            and path.rstrip("/") == "/api/investigations"
        ):
            return _error(
                403, "AGENT_FORBIDDEN", "Agent tokens may not use this route."
            )
        request.state.user_email = actor["owner_email"]
        request.state.actor = actor
        _current_actor.set(actor)
        return await call_next(request)


async def authenticate_agent(raw_token: str):
    """``(actor, None)`` for an active token under its rate limit, else
    ``(None, error_response)``. Shared by the middleware and the MCP endpoint."""
    from graphlagoon.services.agent_tokens import resolve_token

    settings = get_settings()
    token = await resolve_token(raw_token) if settings.agents_enabled else None
    if token is None:
        return None, _error(
            401,
            "INVALID_AGENT_TOKEN",
            "The agent token is invalid, expired or revoked.",
        )
    from graphlagoon.services.permissions import check_permission

    # Minting needs investigation.agent; using needs it still (a person who
    # changed teams keeps the SSO login, not the agent).
    if not (await check_permission(token["owner_email"], "investigation.agent")).allowed:
        return None, _error(
            403,
            "AGENT_PERMISSION_REVOKED",
            "The token's owner no longer has the permission to use agents.",
        )
    if token["scope"] == "author" and not (await check_permission(token["owner_email"], "agent.author")).allowed:
        return None, _error(
            403,
            "AGENT_PERMISSION_REVOKED",
            "The token's owner may no longer let an agent configure the platform (agent.author).",
        )
    if await _agent_rate_limited(token["id"], token["owner_email"], settings.agent_rate_limit_per_minute):
        return None, _error(
            429,
            "AGENT_RATE_LIMITED",
            f"Agent token limited to {settings.agent_rate_limit_per_minute} "
            "requests per minute.",
        )
    actor = {
        "kind": "agent",
        "token_id": token["id"],
        "name": token["name"],
        "owner_email": token["owner_email"],
        "scope": token["scope"],
        "investigation_ids": token["investigation_ids"],
        "token_kind": token.get("kind", "manual"),  # "kind" above is the actor's: always "agent"
        "resource": token.get("resource"),
    }
    return actor, None


async def ensure_user_exists(session, email: str):
    """Ensure user exists in database, create if not."""
    from sqlalchemy import select
    from graphlagoon.db.models import User

    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None:
        user = User(email=email, display_name=email.split("@")[0])
        session.add(user)
        await session.flush()

    return user


def get_current_user(request: Request) -> str:
    """Get current user email from request.

    Resolution order:
    1. request.state.user_email (set by AuthMiddleware)
    2. The custom user_provider registered via configure_auth(), when the
       host app relies on it instead of installing AuthMiddleware. A sync
       provider is called here; an async one cannot be awaited from a sync
       dependency and is a configuration error — the host must install
       AuthMiddleware so the identity is resolved before the handler runs.
       Without this step a mounted deployment would trust a client-supplied
       X-Forwarded-Email header over the host's own authentication.
    3. X-Forwarded-Email header (direct read — guards against
       BaseHTTPMiddleware state propagation issues)
    4. DEV_DEFAULT_EMAIL (dev mode only)
    """
    if hasattr(request.state, "user_email"):
        return request.state.user_email

    if _user_provider is not None:
        try:
            result = _user_provider(request)
        except Exception as exc:
            logger.warning("user_provider failed: %s: %s", type(exc).__name__, exc)
            raise HTTPException(
                status_code=401,
                detail={
                    "error": {
                        "code": "AUTH_PROVIDER_FAILED",
                        "message": "The host's authentication rejected the request.",
                        "details": {},
                    }
                },
            )
        if inspect.isawaitable(result):
            if hasattr(result, "close"):
                result.close()  # avoid "coroutine was never awaited" warnings
            raise HTTPException(
                status_code=500,
                detail={
                    "error": {
                        "code": "AUTH_MISCONFIGURED",
                        "message": (
                            "An async user_provider is configured but AuthMiddleware "
                            "is not installed; install AuthMiddleware so the identity "
                            "is resolved before handlers run."
                        ),
                        "details": {},
                    }
                },
            )
        if isinstance(result, ExternalIdentity):
            # A sync dependency runs in a worker thread: claims set here would
            # never reach the handler nor be persisted, so they'd be silently ignored.
            raise HTTPException(
                status_code=500,
                detail={
                    "error": {
                        "code": "AUTH_MISCONFIGURED",
                        "message": (
                            "The user_provider returns an ExternalIdentity but "
                            "AuthMiddleware is not installed; install it so the "
                            "identity provider's claims are honoured."
                        ),
                        "details": {},
                    }
                },
            )
        if result:
            request.state.user_email = result
            return result

    settings = get_settings()
    # The direct header read below exists for routers mounted bare (tests). It
    # must never downgrade an agent token to a person, nor stand in for the
    # verification auth_mode=databricks promises: both need AuthMiddleware.
    if _bearer_agent_token(request) is not None or settings.auth_mode == "databricks":
        raise HTTPException(
            status_code=500,
            detail={
                "error": {
                    "code": "AUTH_MISCONFIGURED",
                    "message": (
                        "AuthMiddleware is not installed, so agent tokens and "
                        "auth_mode=databricks cannot be honoured; install it on the app."
                    ),
                    "details": {},
                }
            },
        )

    # Direct header read as fallback
    for header in EMAIL_HEADERS:
        email = request.headers.get(header)
        if email:
            return email

    if settings.dev_mode:
        return DEV_DEFAULT_EMAIL

    raise HTTPException(
        status_code=401,
        detail={
            "error": {
                "code": "UNAUTHORIZED",
                "message": "User not authenticated. Missing request.state.user_email",
                "details": {},
            }
        },
    )
