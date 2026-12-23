"""MCP over OAuth: graphlagoon as the authorization server (docs/guide/agents-mcp-oauth.md).

The protocol routes (authorize, token, register, revoke, metadata) come from
the MCP SDK (``mcp.server.auth``); this module is the provider behind them:

* **Clients.** A ``client_id`` that is an HTTPS URL is a Client ID Metadata
  Document (CIMD): fetched (https only, no redirects, size-capped, never a
  private address) and validated, never stored. Any other ``client_id`` was
  registered through DCR (RFC 7591) and lives in ``oauth_clients``.
* **Consent.** ``authorize`` parks the request in ``oauth_grants`` and sends
  the browser to the SPA's consent page, which sits behind the app's normal
  login (and so behind whatever identity layer the deployment has). Approving
  there (``routers/oauth_consent.py``) turns the request into a single-use
  code bound to that person and to the browser that started the flow.
* **Tokens.** An approved client gets an agent token (``services/agent_tokens``,
  ``kind="oauth"``): every check an agent token has applies unchanged. The
  access token rotates with its refresh token; the token is bound to this
  server's MCP URL (RFC 8707) and accepted on ``/mcp`` only.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import secrets
import socket
import time
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from graphlagoon.config import get_settings
from graphlagoon.db.database import get_session_maker, is_database_available
from graphlagoon.db.memory_store import MemoryOAuthGrant, get_memory_store
from graphlagoon.services import agent_tokens

logger = logging.getLogger(__name__)

SCOPE = "mcp"
CONSENT_PATH = "/oauth/consent"
REQUEST_TTL = timedelta(minutes=10)
CODE_TTL = timedelta(minutes=5)
CIMD_MAX_BYTES = 64 * 1024
CIMD_CACHE_SECONDS = 300
BROWSER_COOKIE = "graphlagoon_oauth_browser"

# Set by the /authorize wrapper (mcp/server.py) for the request being handled:
# the hash of the browser nonce the wrapper puts in a cookie.
current_browser_hash: ContextVar[Optional[str]] = ContextVar("graphlagoon_oauth_browser", default=None)

_cimd_cache: dict[str, tuple[float, Any]] = {}
CIMD_FAILURE_CACHE_SECONDS = 60
CIMD_CACHE_MAX = 1000


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# URLs
# ---------------------------------------------------------------------------


# Where the app is served (the mount prefix), for the dev-mode default issuer.
# Set by mount_mcp from create_app / create_mountable_app(mount_prefix=...).
_public_prefix = "/graphlagoon"


def set_public_prefix(prefix: str) -> None:
    global _public_prefix
    clean = (prefix or "").strip("/")
    _public_prefix = f"/{clean}" if clean else ""


def issuer_url(settings=None) -> str:
    """The authorization server's issuer: the app's public base URL with its
    mount prefix, no trailing slash. Unset, in dev: localhost with the prefix
    the app was mounted at (``mount_prefix``)."""
    settings = settings or get_settings()
    if settings.mcp_oauth_issuer_url:
        return settings.mcp_oauth_issuer_url.rstrip("/")
    return f"http://localhost:{settings.port}{_public_prefix}"


def issuer_identifier(settings=None) -> str:
    """The issuer exactly as the metadata document spells it (pydantic gives a
    path-less URL a trailing slash): the ``iss`` a client compares verbatim."""
    from pydantic import AnyHttpUrl

    return str(AnyHttpUrl(issuer_url(settings)))


def mcp_resource_url(settings=None) -> str:
    """The canonical URI of the MCP server: the RFC 8707 audience of every token."""
    return issuer_url(settings) + "/mcp"


def resource_metadata_url(settings=None) -> str:
    return issuer_url(settings) + "/.well-known/oauth-protected-resource"


def validate_issuer(settings) -> None:
    """Startup check: a canonical issuer (HTTPS outside dev mode)."""
    url = issuer_url(settings)
    parsed = urlparse(url)
    if parsed.query or parsed.fragment or not parsed.netloc:
        raise ValueError(f"mcp_oauth_issuer_url {url!r} must be a plain URL (no query or fragment)")
    if parsed.scheme != "https" and not settings.dev_mode:
        raise ValueError(f"mcp_oauth_issuer_url {url!r} must be HTTPS outside dev mode")
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"mcp_oauth_issuer_url {url!r} must be http(s)")


def _same_resource(given: Optional[str], expected: str) -> bool:
    if not given:
        return True  # an older client that omits it: the token is still bound to us
    a, b = urlparse(given), urlparse(expected)
    return (
        a.scheme.lower() == b.scheme.lower()
        and a.netloc.lower() == b.netloc.lower()
        and a.path.rstrip("/") == b.path.rstrip("/")
    )


def redirect_uri_allowed(uri: str, settings=None) -> bool:
    """https to an allowed host, or http to an allowed loopback host (any port)."""
    settings = settings or get_settings()
    parsed = urlparse(str(uri))
    host = (parsed.hostname or "").lower()
    if host not in settings.mcp_oauth_redirect_host_list:
        return False
    if parsed.scheme == "https":
        return True
    return parsed.scheme == "http" and host in ("localhost", "127.0.0.1", "::1")


# ---------------------------------------------------------------------------
# Grants: pending requests and codes (DB, or the memory store in dev)
# ---------------------------------------------------------------------------


async def _put_grant(grant_id: str, kind: str, client_id: str, data: dict, ttl: timedelta,
                     browser_hash: Optional[str] = None, owner_email: Optional[str] = None) -> None:
    expires_at = datetime.now() + ttl
    if not is_database_available():
        store = get_memory_store()
        now = datetime.now()
        for key in [k for k, g in store.oauth_grants.items() if g.expires_at < now]:
            del store.oauth_grants[key]
        store.oauth_grants[grant_id] = MemoryOAuthGrant(
            id=grant_id, kind=kind, client_id=client_id, data=data, expires_at=expires_at,
            browser_hash=browser_hash, owner_email=owner_email,
        )
        return
    from sqlalchemy import delete

    from graphlagoon.db.models import OAuthGrant

    async with get_session_maker()() as session:
        await session.execute(delete(OAuthGrant).where(OAuthGrant.expires_at < datetime.now()))
        session.add(OAuthGrant(
            id=grant_id, kind=kind, client_id=client_id, data=data, expires_at=expires_at,
            browser_hash=browser_hash, owner_email=owner_email,
        ))
        await session.commit()


async def get_grant(grant_id: str, kind: str) -> Optional[Any]:
    """An unexpired grant of that kind, else None."""
    if not is_database_available():
        grant = get_memory_store().oauth_grants.get(grant_id)
    else:
        from graphlagoon.db.models import OAuthGrant

        async with get_session_maker()() as session:
            grant = await session.get(OAuthGrant, grant_id)
    if grant is None or grant.kind != kind or grant.expires_at < datetime.now():
        return None
    return grant


async def take_grant(grant_id: str, kind: str) -> Optional[Any]:
    """Deletes and returns an unexpired grant: what makes a code single use."""
    if not is_database_available():
        grant = get_memory_store().oauth_grants.pop(grant_id, None)
    else:
        from graphlagoon.db.models import OAuthGrant

        from sqlalchemy import delete

        async with get_session_maker()() as session:
            grant = await session.get(OAuthGrant, grant_id)
            if grant is not None:
                # Only the request whose DELETE removes the row wins: two concurrent
                # redemptions of one code both read it, but one deletes nothing.
                result = await session.execute(delete(OAuthGrant).where(OAuthGrant.id == grant_id))
                await session.commit()
                if result.rowcount != 1:
                    grant = None
    if grant is None or grant.kind != kind or grant.expires_at < datetime.now():
        return None
    return grant


# ---------------------------------------------------------------------------
# Consent (called by routers/oauth_consent.py)
# ---------------------------------------------------------------------------


async def approve(request_id: str, owner_email: str, agent_name: Optional[str] = None) -> str:
    """Turns a pending request into a code for ``owner_email``; returns the
    client's redirect URL carrying it. ``agent_name``: what the person calls this
    agent (the client's own name otherwise); the client never sees it."""
    from mcp.server.auth.provider import construct_redirect_uri

    grant = await take_grant(request_id, "request")
    if grant is None:
        raise LookupError(request_id)
    code = secrets.token_urlsafe(32)
    data = {**grant.data, **({"agent_name": agent_name} if agent_name else {})}
    await _put_grant(_sha(code), "code", grant.client_id, data, CODE_TTL, owner_email=owner_email)
    return construct_redirect_uri(
        grant.data["redirect_uri"], code=code, state=grant.data.get("state"), iss=issuer_identifier()
    )


async def deny(request_id: str) -> str:
    from mcp.server.auth.provider import construct_redirect_uri

    grant = await take_grant(request_id, "request")
    if grant is None:
        raise LookupError(request_id)
    return construct_redirect_uri(
        grant.data["redirect_uri"],
        error="access_denied",
        error_description="The person declined to connect this client.",
        state=grant.data.get("state"),
        iss=issuer_identifier(),
    )


# ---------------------------------------------------------------------------
# Clients: CIMD (fetched) and DCR (stored)
# ---------------------------------------------------------------------------


def is_cimd_client_id(client_id: str) -> bool:
    return client_id.startswith("https://")


def _private_address(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return True  # unresolvable: refuse
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:  # private, loopback, link-local, CGNAT, reserved…
            return True
    return False


async def _fetch_document(url: str) -> bytes:
    """GET the metadata document: https, no redirects, at most CIMD_MAX_BYTES,
    never a private or loopback address. Test seam (monkeypatched)."""
    host = urlparse(url).hostname or ""
    if await asyncio.to_thread(_private_address, host):
        raise ValueError("the metadata host resolves to a private address")
    async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
        async with client.stream("GET", url, headers={"Accept": "application/json"}) as response:
            if response.status_code != 200:
                raise ValueError(f"metadata document answered {response.status_code}")
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > CIMD_MAX_BYTES:
                    raise ValueError("metadata document is too large")
            return body


async def _cimd_client(client_id: str):
    cached = _cimd_cache.get(client_id)
    if cached and time.time() - cached[0] < (CIMD_CACHE_SECONDS if cached[1] else CIMD_FAILURE_CACHE_SECONDS):
        return cached[1]
    info = await _load_cimd_client(client_id)
    if len(_cimd_cache) >= CIMD_CACHE_MAX:
        _cimd_cache.pop(next(iter(_cimd_cache)))  # oldest first
    # Refusals are cached too, so repeated /authorize calls with one bad URL
    # do not make the server fetch it every time.
    _cimd_cache[client_id] = (time.time(), info)
    return info


async def _load_cimd_client(client_id: str):
    from mcp.shared.auth import OAuthClientInformationFull

    parsed = urlparse(client_id)
    if parsed.scheme != "https" or parsed.fragment or parsed.path in ("", "/"):
        return None
    try:
        doc = json.loads(await _fetch_document(client_id))
    except Exception as exc:  # unreachable, too big, private, not JSON
        logger.warning("CIMD %s refused: %s", client_id, exc)
        return None
    if not isinstance(doc, dict) or doc.get("client_id") != client_id:
        logger.warning("CIMD %s refused: client_id in the document does not match its URL", client_id)
        return None
    if doc.get("token_endpoint_auth_method", "none") != "none":
        logger.warning("CIMD %s refused: only public clients (token_endpoint_auth_method none)", client_id)
        return None
    redirect_uris = doc.get("redirect_uris") or []
    if not redirect_uris or not all(redirect_uri_allowed(u) for u in redirect_uris):
        logger.warning("CIMD %s refused: a redirect_uri is outside mcp_oauth_redirect_hosts", client_id)
        return None
    try:
        info = OAuthClientInformationFull(
            client_id=client_id,
            client_name=doc.get("client_name"),
            client_uri=doc.get("client_uri"),
            redirect_uris=redirect_uris,
            token_endpoint_auth_method="none",
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope=SCOPE,
        )
    except Exception as exc:
        logger.warning("CIMD %s refused: %s", client_id, exc)
        return None
    return info


async def _stored_client(client_id: str):
    from mcp.shared.auth import OAuthClientInformationFull

    if not is_database_available():
        raw = get_memory_store().oauth_clients.get(client_id)
    else:
        from graphlagoon.db.models import OAuthClient

        async with get_session_maker()() as session:
            row = await session.get(OAuthClient, client_id)
            raw = row.info if row else None
    return OAuthClientInformationFull.model_validate(raw) if raw else None


async def list_clients() -> list[dict]:
    """DCR clients, for the admin area."""
    if not is_database_available():
        items = [(cid, info, None) for cid, info in get_memory_store().oauth_clients.items()]
    else:
        from sqlalchemy import select

        from graphlagoon.db.models import OAuthClient

        async with get_session_maker()() as session:
            rows = (await session.execute(select(OAuthClient))).scalars().all()
            items = [(r.client_id, r.info, r.created_at) for r in rows]
    return [
        {
            "client_id": cid,
            "client_name": info.get("client_name"),
            "redirect_uris": info.get("redirect_uris") or [],
            "created_at": created,
        }
        for cid, info, created in items
    ]


async def delete_client(client_id: str) -> bool:
    """Removes a DCR client and revokes every connection it holds."""
    if not is_database_available():
        store = get_memory_store()
        if store.oauth_clients.pop(client_id, None) is None:
            return False
        for token in store.agent_tokens.values():
            if token.client_id == client_id and token.revoked_at is None:
                token.revoked_at = datetime.now()
        return True
    from sqlalchemy import update

    from graphlagoon.db.models import AgentToken, OAuthClient

    async with get_session_maker()() as session:
        row = await session.get(OAuthClient, client_id)
        if row is None:
            return False
        await session.delete(row)
        await session.execute(
            update(AgentToken)
            .where(AgentToken.client_id == client_id, AgentToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now())
        )
        await session.commit()
    return True


def client_label(client) -> str:
    name = (client.client_name or "").strip()
    if is_cimd_client_id(client.client_id):
        host = urlparse(client.client_id).hostname or client.client_id
        return f"{name} ({host})" if name else host
    return name or "MCP client"


async def label_of(client_id: str) -> Optional[str]:
    """The program behind a connection, whatever the person named it; never fetches."""
    if is_cimd_client_id(client_id):
        return urlparse(client_id).hostname
    client = await _stored_client(client_id)
    return client_label(client) if client is not None else None


async def with_programs(tokens: list[dict]) -> list[dict]:
    labels = {c: await label_of(c) for c in {t["client_id"] for t in tokens if t["client_id"]}}
    return [{**t, "program": labels.get(t["client_id"])} for t in tokens]


async def agent_names(owner_email: str, client_id: str, label: str) -> dict:
    """What the consent page offers as this agent's name. ``in_use``: the person's active agents.
    ``suggested``: the name they gave this program before, when that connection ended (they are
    reconnecting it: the same name keeps its messages and tasks), else the program's own."""
    tokens = await agent_tokens.list_tokens(owner_email)  # newest first
    in_use = sorted({t["name"] for t in tokens if t["active"]})
    suggested = label[:100]
    for t in tokens:
        if t["kind"] != "oauth" or t["name"] in in_use:
            continue
        if t["client_id"] == client_id or await label_of(t["client_id"]) == label:
            suggested = t["name"]
            break
    return {"suggested": suggested, "in_use": in_use}


# ---------------------------------------------------------------------------
# The provider the SDK routes call
# ---------------------------------------------------------------------------


class GraphlagoonOAuthProvider:
    """``mcp.server.auth.provider.OAuthAuthorizationServerProvider`` for graphlagoon."""

    async def get_client(self, client_id: str):
        settings = get_settings()
        if is_cimd_client_id(client_id):
            return await _cimd_client(client_id) if settings.mcp_oauth_cimd_enabled else None
        return await _stored_client(client_id) if settings.mcp_oauth_dcr_enabled else None

    async def register_client(self, client_info) -> None:
        from mcp.server.auth.provider import RegistrationError

        from graphlagoon.services import audit
        from graphlagoon.services.audit import AuditAction

        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris or not all(redirect_uri_allowed(u) for u in uris):
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description="redirect_uris must use a host in mcp_oauth_redirect_hosts "
                "(http only for localhost/127.0.0.1).",
            )
        info = json.loads(client_info.model_dump_json(exclude_none=True))
        if not is_database_available():
            get_memory_store().oauth_clients[client_info.client_id] = info
        else:
            from graphlagoon.db.models import OAuthClient

            async with get_session_maker()() as session:
                session.add(OAuthClient(client_id=client_info.client_id, info=info))
                await session.commit()
        await audit.record(
            "oauth:dcr",
            AuditAction.OAUTH_CLIENT_REGISTER,
            resource_type="oauth_client",
            metadata={"client_id": client_info.client_id, "client_name": client_info.client_name,
                      "redirect_uris": uris},
        )

    async def authorize(self, client, params) -> str:
        from mcp.server.auth.provider import AuthorizeError

        if not _same_resource(params.resource, mcp_resource_url()):
            raise AuthorizeError(
                error="invalid_target",
                error_description=f"This server only issues tokens for {mcp_resource_url()}.",
            )
        request_id = secrets.token_urlsafe(24)
        await _put_grant(
            request_id,
            "request",
            client.client_id,
            {
                "client_label": client_label(client),
                "registration": "cimd" if is_cimd_client_id(client.client_id) else "dcr",
                "redirect_uri": str(params.redirect_uri),
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                "code_challenge": params.code_challenge,
                "state": params.state,
                "scopes": params.scopes or [SCOPE],
                "resource": mcp_resource_url(),
            },
            REQUEST_TTL,
            browser_hash=current_browser_hash.get(),
        )
        return f"{issuer_url()}{CONSENT_PATH}?request={request_id}"

    async def load_authorization_code(self, client, authorization_code: str):
        from mcp.server.auth.provider import AuthorizationCode

        grant = await get_grant(_sha(authorization_code), "code")
        if grant is None or grant.client_id != client.client_id:
            return None
        data = grant.data
        return AuthorizationCode(
            code=authorization_code,
            scopes=data["scopes"],
            expires_at=grant.expires_at.timestamp(),
            client_id=grant.client_id,
            code_challenge=data["code_challenge"],
            redirect_uri=data["redirect_uri"],
            redirect_uri_provided_explicitly=data["redirect_uri_provided_explicitly"],
            resource=data["resource"],
            subject=grant.owner_email,
        )

    async def exchange_authorization_code(self, client, authorization_code):
        from mcp.server.auth.provider import TokenError

        grant = await take_grant(_sha(authorization_code.code), "code")
        if grant is None:
            raise TokenError(error="invalid_grant", error_description="The code was already used or expired.")
        await self._check_owner(grant.owner_email)
        settings = get_settings()
        token, access, refresh = await agent_tokens.create_oauth_connection(
            grant.owner_email,
            grant.data.get("agent_name") or grant.data["client_label"],
            grant.client_id,
            grant.data["resource"],
            settings.mcp_oauth_access_token_minutes,
            min(settings.mcp_oauth_refresh_days, settings.agent_token_max_days),
        )
        return self._token(access, refresh)

    async def load_refresh_token(self, client, refresh_token: str):
        from mcp.server.auth.provider import RefreshToken

        token = await agent_tokens.find_by_refresh(refresh_token)
        if token is None or token["client_id"] != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=client.client_id,
            scopes=[SCOPE],
            expires_at=int(token["expires_at"].timestamp()),
            resource=token["resource"],
            subject=token["owner_email"],
        )

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        from mcp.server.auth.provider import TokenError

        token = await agent_tokens.find_by_refresh(refresh_token.token)
        if token is None:
            raise TokenError(error="invalid_grant", error_description="The connection was revoked.")
        await self._check_owner(token["owner_email"])
        rotated = await agent_tokens.rotate_oauth(
            token["id"], get_settings().mcp_oauth_access_token_minutes, refresh_token.token
        )
        if rotated is None:
            raise TokenError(error="invalid_grant", error_description="The connection was revoked.")
        access, refresh, _ = rotated
        return self._token(access, refresh)

    async def load_access_token(self, token: str):
        from mcp.server.auth.provider import AccessToken

        found = await agent_tokens.resolve_token(token)
        if found is None or found["kind"] != "oauth":
            return None
        return AccessToken(
            token=token,
            client_id=found["client_id"],
            scopes=[SCOPE],
            resource=found["resource"],
            subject=found["owner_email"],
        )

    async def revoke_token(self, token) -> None:
        await agent_tokens.revoke_by_secret(token.token)

    async def revoke_endpoint(self, request):
        """RFC 7009 ``/revoke``. The SDK's own handler requires a
        ``client_secret`` field even from public clients, so no MCP client
        could revoke: this one authenticates the client the same way and
        answers 200 whatever the token (RFC 7009 §2.2)."""
        from mcp.server.auth.middleware.client_auth import AuthenticationError, ClientAuthenticator
        from starlette.responses import JSONResponse

        try:
            client = await ClientAuthenticator(self).authenticate_request(request)
        except AuthenticationError as exc:
            return JSONResponse({"error": "invalid_client", "error_description": exc.message}, status_code=401)
        token = (await request.form()).get("token")
        if token:
            await agent_tokens.revoke_by_secret(str(token), client_id=client.client_id)
        return JSONResponse({}, headers={"Cache-Control": "no-store"})

    async def exchange_identity_assertion(self, client, params):
        from mcp.server.auth.provider import TokenError

        raise TokenError(error="unsupported_grant_type")

    @staticmethod
    async def _check_owner(owner_email: Optional[str]) -> None:
        from mcp.server.auth.provider import TokenError

        from graphlagoon.services.permissions import check_permission

        if not owner_email or not (await check_permission(owner_email, "investigation.agent")).allowed:
            raise TokenError(
                error="invalid_grant",
                error_description="The person who approved this client may no longer use agents.",
            )

    @staticmethod
    def _token(access: str, refresh: str):
        from mcp.shared.auth import OAuthToken

        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=get_settings().mcp_oauth_access_token_minutes * 60,
            refresh_token=refresh,
            scope=SCOPE,
        )
