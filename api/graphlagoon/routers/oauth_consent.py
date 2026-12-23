"""The consent step of MCP over OAuth (services/mcp_oauth.py): a person, logged
in through the app's normal login, sees which client asks to act for them and
approves or declines. Human-only; 404 while ``mcp_oauth_enabled`` is off."""

from __future__ import annotations

import hashlib
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from graphlagoon.config import get_settings
from graphlagoon.middleware.auth import get_current_user
from graphlagoon.services import audit
from graphlagoon.services import mcp_oauth
from graphlagoon.services.audit import AuditAction
from graphlagoon.utils.authz import forbid_agents, require_permission


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
    )


def require_oauth_enabled() -> None:
    settings = get_settings()
    if not (settings.agents_enabled and settings.mcp_oauth_enabled):
        raise _error(404, "NOT_FOUND", "Not Found")


router = APIRouter(
    prefix="/api/oauth",
    tags=["agent-tokens"],
    dependencies=[Depends(require_oauth_enabled), Depends(forbid_agents)],
)


async def _pending(request_id: str, browser: Optional[str]):
    """The pending request, only in the browser that started it (a link to
    someone else's request is useless: confused-deputy guard)."""
    grant = await mcp_oauth.get_grant(request_id, "request")
    if grant is None:
        raise _error(404, "OAUTH_REQUEST_NOT_FOUND", "This connection request expired or was already answered; start again from the client.")
    expected = grant.browser_hash
    given = hashlib.sha256(browser.encode()).hexdigest() if browser else None
    if expected is None or given != expected:
        raise _error(403, "OAUTH_REQUEST_OTHER_BROWSER", "This connection request was started in another browser; start again from the client on this machine.")
    return grant


class ConsentApproval(BaseModel):
    name: Optional[str] = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def _trimmed(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip() or None


@router.get("/requests/{request_id}")
async def get_request(
    request_id: str,
    request: Request,
    graphlagoon_oauth_browser: Optional[str] = Cookie(default=None),
):
    """What the consent page shows: who asks, how it is identified, where the
    answer goes, and what to call the agent."""
    grant = await _pending(request_id, graphlagoon_oauth_browser)
    data = grant.data
    return {
        "client_label": data["client_label"],
        "client_id": grant.client_id,
        "registration": data["registration"],  # "cimd": its URL vouches for it; "dcr": unverified
        "redirect_host": urlparse(data["redirect_uri"]).netloc,
        "expires_at": grant.expires_at,
        "agent_names": await mcp_oauth.agent_names(get_current_user(request), grant.client_id, data["client_label"]),
    }


@router.post("/requests/{request_id}/approve")
async def approve_request(
    request_id: str,
    request: Request,
    body: Optional[ConsentApproval] = None,
    graphlagoon_oauth_browser: Optional[str] = Cookie(default=None),
    user_email: str = Depends(require_permission("investigation.agent")),
):
    """Approve: the client gets an agent token that acts as you, on MCP only. `name` is what the
    agent is called on your cases; the client's own name when omitted."""
    grant = await _pending(request_id, graphlagoon_oauth_browser)
    redirect_to = await mcp_oauth.approve(request_id, get_current_user(request), body.name if body else None)
    await audit.record(
        user_email,
        AuditAction.AGENT_TOKEN_OAUTH_GRANT,
        resource_type="agent_token",
        metadata={
            "client_id": grant.client_id,
            "client_label": grant.data["client_label"],
            "registration": grant.data["registration"],
            **({"name": body.name} if body and body.name else {}),
        },
    )
    return {"redirect_to": redirect_to}


@router.post("/requests/{request_id}/deny")
async def deny_request(
    request_id: str,
    graphlagoon_oauth_browser: Optional[str] = Cookie(default=None),
):
    """Decline: the client is told access_denied."""
    await _pending(request_id, graphlagoon_oauth_browser)
    return {"redirect_to": await mcp_oauth.deny(request_id)}
