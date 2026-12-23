"""MCP over OAuth (services/mcp_oauth.py): discovery, DCR and CIMD clients,
consent behind the app's login, PKCE codes, refresh rotation, revocation, and
the audience of the tokens it issues. In-memory store; the app is mounted as
the standalone server mounts it (``/graphlagoon``)."""

import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("mcp")

import httpx  # noqa: E402
import httpx2  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from graphlagoon.app import create_api_router  # noqa: E402
from graphlagoon.config import get_settings  # noqa: E402
from graphlagoon.db.memory_store import InMemoryStore, get_memory_store  # noqa: E402
from graphlagoon.mcp.server import mcp_lifespan, mount_mcp  # noqa: E402
from graphlagoon.middleware import auth  # noqa: E402
from graphlagoon.services import mcp_oauth  # noqa: E402

OWNER = "owner@example.com"
BASE = "http://localhost"
ISSUER = f"{BASE}/graphlagoon"
MCP_URL = f"{ISSUER}/mcp"
REDIRECT = "http://127.0.0.1:33418/callback"
CIMD_ID = "https://client.example.com/oauth/metadata.json"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    monkeypatch.setenv("GRAPH_LAGOON_AGENTS_ENABLED", "true")
    monkeypatch.setenv("GRAPH_LAGOON_MCP_OAUTH_ENABLED", "true")
    monkeypatch.setenv("GRAPH_LAGOON_MCP_OAUTH_ISSUER_URL", ISSUER)
    monkeypatch.setenv("GRAPH_LAGOON_AGENT_RATE_LIMIT_PER_MINUTE", "100000")
    get_settings.cache_clear()
    InMemoryStore.reset()
    mcp_oauth._cimd_cache.clear()
    auth._agent_request_times.clear()
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router(), prefix="/graphlagoon")
    mount_mcp(app, "/graphlagoon")
    yield app
    InMemoryStore.reset()
    get_settings.cache_clear()


def _http(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE)


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


async def _register(http, redirect=REDIRECT):
    return await http.post(
        "/graphlagoon/register",
        json={
            "redirect_uris": [redirect],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "client_name": "Claude Code",
        },
    )


async def _authorize(http, client_id, challenge, resource=MCP_URL):
    return await http.get(
        "/graphlagoon/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "resource": resource,
        },
    )


def _request_id(response) -> str:
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{ISSUER}/oauth/consent?request=")
    return parse_qs(urlparse(location).query)["request"][0]


async def _approve(http, request_id, email=OWNER, name=None):
    return await http.post(
        f"/graphlagoon/api/oauth/requests/{request_id}/approve", headers={"X-Forwarded-Email": email},
        **({"json": {"name": name}} if name is not None else {}),
    )


async def _token(http, client_id, code, verifier):
    return await http.post(
        "/graphlagoon/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": MCP_URL,
        },
    )


async def _connect(http, name=None, seen=None):
    """DCR → authorize → consent → token; returns (client_id, tokens). ``seen`` gets what the page showed."""
    client_id = (await _register(http)).json()["client_id"]
    verifier, challenge = _pkce()
    request_id = _request_id(await _authorize(http, client_id, challenge))
    if seen is not None:
        page = await http.get(f"/graphlagoon/api/oauth/requests/{request_id}", headers={"X-Forwarded-Email": OWNER})
        seen.update(page.json()["agent_names"])
    redirect = (await _approve(http, request_id, name=name)).json()["redirect_to"]
    code = parse_qs(urlparse(redirect).query)["code"][0]
    tokens = (await _token(http, client_id, code, verifier)).json()
    return client_id, tokens


def _mcp(app, token):
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={"Authorization": f"Bearer {token}"})
    return Client(streamable_http_client(MCP_URL, http_client=http))


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_401_from_mcp_points_to_the_discovery_documents(app):
    async with _http(app) as http:
        r = await http.post("/graphlagoon/mcp", json={})
        assert r.status_code == 401
        challenge = r.headers["www-authenticate"]
        assert f'resource_metadata="{ISSUER}/.well-known/oauth-protected-resource"' in challenge

        resource = (await http.get("/graphlagoon/.well-known/oauth-protected-resource")).json()
        assert resource["resource"] == MCP_URL
        assert resource["authorization_servers"] == [ISSUER]

        for path in (
            "/graphlagoon/.well-known/oauth-authorization-server",
            "/graphlagoon/.well-known/openid-configuration",
            "/.well-known/oauth-authorization-server/graphlagoon",  # RFC 8414 path insertion, at the root
        ):
            meta = (await http.get(path)).json()
            assert meta["issuer"] == ISSUER
            assert meta["authorization_endpoint"] == f"{ISSUER}/authorize"
            assert meta["registration_endpoint"] == f"{ISSUER}/register"
            assert meta["client_id_metadata_document_supported"] is True
            assert "none" in meta["token_endpoint_auth_methods_supported"]
            assert meta["authorization_response_iss_parameter_supported"] is True
            assert meta["code_challenge_methods_supported"] == ["S256"]
        assert (await http.get("/.well-known/oauth-protected-resource/graphlagoon/mcp")).status_code == 200


# ---------------------------------------------------------------------------
# The whole flow with DCR
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dcr_consent_token_mcp_refresh_revoke(app):
    async with mcp_lifespan(app), _http(app) as http:
        client_id, tokens = await _connect(http)
        assert tokens["access_token"].startswith("glt_")
        assert tokens["refresh_token"].startswith("glr_")
        assert tokens["token_type"].lower() == "bearer"

        # the token works on MCP, as the person who approved, without the author-only tool
        async with _mcp(app, tokens["access_token"]) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert "list_cases" in names and "apply_config" not in names

        # it is an agent token on the Agents page, and nothing else
        listed = (await http.get("/graphlagoon/api/agent-tokens", headers={"X-Forwarded-Email": OWNER})).json()
        assert [(t["kind"], t["client_id"], t["name"]) for t in listed] == [("oauth", client_id, "Claude Code")]
        r = await http.get(
            "/graphlagoon/api/investigations", headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )
        assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "AGENT_FORBIDDEN"

        # refresh rotates both secrets
        r = await http.post(
            "/graphlagoon/token",
            data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id},
        )
        assert r.status_code == 200, r.text
        fresh = r.json()
        assert fresh["access_token"] != tokens["access_token"]
        old = await http.post("/graphlagoon/mcp", json={}, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert old.status_code == 401 and "www-authenticate" in old.headers
        r = await http.post(
            "/graphlagoon/token",
            data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id},
        )
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"

        # revoking ends the connection
        r = await http.post("/graphlagoon/revoke", data={"token": fresh["refresh_token"], "client_id": client_id})
        assert r.status_code == 200, r.text
        r = await http.post("/graphlagoon/mcp", json={}, headers={"Authorization": f"Bearer {fresh['access_token']}"})
        assert r.status_code == 401


@pytest.mark.asyncio
async def test_a_code_works_once(app):
    async with _http(app) as http:
        client_id = (await _register(http)).json()["client_id"]
        verifier, challenge = _pkce()
        request_id = _request_id(await _authorize(http, client_id, challenge))
        redirect = (await _approve(http, request_id)).json()["redirect_to"]
        query = parse_qs(urlparse(redirect).query)
        assert query["state"] == ["xyz"] and query["iss"] == [ISSUER]
        code = query["code"][0]
        assert (await _token(http, client_id, code, "wrong-verifier-" + verifier)).status_code == 400
        assert (await _token(http, client_id, code, verifier)).status_code == 200
        r = await _token(http, client_id, code, verifier)
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


@pytest.mark.asyncio
async def test_registration_refuses_redirects_outside_the_allow_list(app):
    async with _http(app) as http:
        r = await _register(http, "https://evil.example/callback")
        assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"
        r = await _register(http, "http://intranet.local/callback")
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_dcr_can_be_switched_off(app, monkeypatch):
    monkeypatch.setenv("GRAPH_LAGOON_MCP_OAUTH_DCR_ENABLED", "false")
    get_settings.cache_clear()
    app2 = FastAPI()
    app2.add_middleware(auth.AuthMiddleware)
    app2.include_router(create_api_router(), prefix="/graphlagoon")
    mount_mcp(app2, "/graphlagoon")
    async with _http(app2) as http:
        assert (await _register(http)).status_code in (404, 405)
        meta = (await http.get("/graphlagoon/.well-known/oauth-authorization-server")).json()
        assert "registration_endpoint" not in meta


# ---------------------------------------------------------------------------
# Consent
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_consent_shows_the_client_and_only_in_the_starting_browser(app):
    async with _http(app) as http:
        client_id = (await _register(http)).json()["client_id"]
        request_id = _request_id(await _authorize(http, client_id, _pkce()[1]))
        r = await http.get(f"/graphlagoon/api/oauth/requests/{request_id}", headers={"X-Forwarded-Email": OWNER})
        assert r.status_code == 200
        assert r.json()["client_label"] == "Claude Code"
        assert r.json()["registration"] == "dcr"
        assert r.json()["redirect_host"] == "127.0.0.1:33418"

    async with _http(app) as other_browser:  # no cookie: someone else got the link
        r = await _approve(other_browser, request_id)
        assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "OAUTH_REQUEST_OTHER_BROWSER"


@pytest.mark.asyncio
async def test_declining_tells_the_client(app):
    async with _http(app) as http:
        client_id = (await _register(http)).json()["client_id"]
        request_id = _request_id(await _authorize(http, client_id, _pkce()[1]))
        r = await http.post(
            f"/graphlagoon/api/oauth/requests/{request_id}/deny", headers={"X-Forwarded-Email": OWNER}
        )
        query = parse_qs(urlparse(r.json()["redirect_to"]).query)
        assert query["error"] == ["access_denied"] and query["state"] == ["xyz"]
        assert (await _approve(http, request_id)).status_code == 404  # answered once


@pytest.mark.asyncio
async def test_consent_needs_the_agent_permission(app):
    store = get_memory_store()
    group = store.create_group("agents", members=[{"kind": "email", "value": "someone@example.com"}])
    store.set_permission("investigation.agent", "restricted", [{"group_id": group.id, "effect": "allow"}])
    async with _http(app) as http:
        client_id = (await _register(http)).json()["client_id"]
        request_id = _request_id(await _authorize(http, client_id, _pkce()[1]))
        r = await _approve(http, request_id)
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_an_agent_token_cannot_approve(app):
    async with mcp_lifespan(app), _http(app) as http:
        _, tokens = await _connect(http)
        client_id = (await _register(http)).json()["client_id"]
        request_id = _request_id(await _authorize(http, client_id, _pkce()[1]))
        r = await http.post(
            f"/graphlagoon/api/oauth/requests/{request_id}/approve",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_a_token_for_another_server_is_refused_at_authorize(app):
    async with _http(app) as http:
        client_id = (await _register(http)).json()["client_id"]
        r = await _authorize(http, client_id, _pkce()[1], resource="https://other.example/mcp")
        assert r.status_code == 302
        assert "error=invalid_target" in r.headers["location"]


@pytest.mark.asyncio
async def test_a_token_bound_elsewhere_is_refused_on_mcp(app):
    async with mcp_lifespan(app), _http(app) as http:
        _, tokens = await _connect(http)
        for token in get_memory_store().agent_tokens.values():
            token.resource = "https://other.example/mcp"
        r = await http.post("/graphlagoon/mcp", json={}, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert r.status_code == 401


# ---------------------------------------------------------------------------
# CIMD
# ---------------------------------------------------------------------------


def _cimd(monkeypatch, document):
    async def fetch(url):
        assert url == CIMD_ID
        return json.dumps(document).encode()

    monkeypatch.setattr(mcp_oauth, "_fetch_document", fetch)


@pytest.mark.asyncio
async def test_a_cimd_client_needs_no_registration(app, monkeypatch):
    _cimd(monkeypatch, {"client_id": CIMD_ID, "client_name": "Example", "redirect_uris": [REDIRECT]})
    async with mcp_lifespan(app), _http(app) as http:
        verifier, challenge = _pkce()
        request_id = _request_id(await _authorize(http, CIMD_ID, challenge))
        shown = (await http.get(f"/graphlagoon/api/oauth/requests/{request_id}", headers={"X-Forwarded-Email": OWNER})).json()
        assert shown["registration"] == "cimd" and shown["client_label"] == "Example (client.example.com)"
        code = parse_qs(urlparse((await _approve(http, request_id)).json()["redirect_to"]).query)["code"][0]
        assert (await _token(http, CIMD_ID, code, verifier)).status_code == 200


@pytest.mark.parametrize(
    "document",
    [
        {"client_id": "https://impostor.example/meta.json", "redirect_uris": [REDIRECT]},
        {"client_id": CIMD_ID, "redirect_uris": ["https://evil.example/cb"]},
        {"client_id": CIMD_ID, "redirect_uris": [REDIRECT], "token_endpoint_auth_method": "private_key_jwt"},
    ],
    ids=["client_id-not-its-url", "redirect-outside-allow-list", "confidential-client"],
)
@pytest.mark.asyncio
async def test_a_bad_cimd_document_is_refused(app, monkeypatch, document):
    _cimd(monkeypatch, document)
    async with _http(app) as http:
        r = await _authorize(http, CIMD_ID, _pkce()[1])
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_cimd_can_be_switched_off(app, monkeypatch):
    _cimd(monkeypatch, {"client_id": CIMD_ID, "redirect_uris": [REDIRECT]})
    monkeypatch.setenv("GRAPH_LAGOON_MCP_OAUTH_CIMD_ENABLED", "false")
    get_settings.cache_clear()
    async with _http(app) as http:
        assert (await _authorize(http, CIMD_ID, _pkce()[1])).status_code == 400


def test_private_addresses_are_never_fetched():
    assert mcp_oauth._private_address("127.0.0.1")
    assert mcp_oauth._private_address("10.0.0.8")
    assert mcp_oauth._private_address("169.254.169.254")


def test_redirect_hosts():
    assert mcp_oauth.redirect_uri_allowed("http://127.0.0.1:5555/cb")
    assert mcp_oauth.redirect_uri_allowed("http://localhost/cb")
    assert not mcp_oauth.redirect_uri_allowed("https://evil.example/cb")
    assert not mcp_oauth.redirect_uri_allowed("myapp://cb")


def test_the_issuer_must_be_https_outside_dev(monkeypatch):
    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "false")
    monkeypatch.setenv("GRAPH_LAGOON_MCP_OAUTH_ISSUER_URL", "http://graphs.example.com/graphlagoon")
    get_settings.cache_clear()
    with pytest.raises(ValueError):
        mcp_oauth.validate_issuer(get_settings())
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Hardening: the paths an OAuth token or a public path may reach, replay,
# CIMD refusals, registration volume
# ---------------------------------------------------------------------------


def test_public_and_mcp_paths_never_match_an_api_route(app):
    assert auth.is_oauth_public_path("/graphlagoon/.well-known/oauth-protected-resource/mcp")
    assert auth.is_oauth_public_path("/.well-known/oauth-authorization-server/graphlagoon")
    assert auth.is_oauth_public_path("/graphlagoon/token")
    assert not auth.is_oauth_public_path("/graphlagoon/api/admin/drafts/.well-known/publish")
    assert not auth.is_oauth_public_path("/graphlagoon/.well-known/anything-else")
    assert not auth.is_oauth_public_path("/graphlagoon/api/org/library/token")
    assert auth.is_mcp_path("/graphlagoon/mcp")
    assert not auth.is_mcp_path("/graphlagoon/api/org/library/mcp")
    assert not auth.is_mcp_path("/graphlagoon/api/graph-contexts/c1/style-presets/mcp")


@pytest.mark.asyncio
async def test_an_oauth_token_cannot_reach_an_api_route_named_mcp(app):
    async with mcp_lifespan(app), _http(app) as http:
        _, tokens = await _connect(http)
        r = await http.get(
            "/graphlagoon/api/org/library/mcp", headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )
        assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "AGENT_FORBIDDEN"


@pytest.mark.asyncio
async def test_a_refresh_secret_rotates_only_once(app):
    from graphlagoon.services import agent_tokens

    async with mcp_lifespan(app), _http(app) as http:
        _, tokens = await _connect(http)
        token = await agent_tokens.find_by_refresh(tokens["refresh_token"])
        # two refreshes that both looked the connection up with the same secret: one wins
        first = await agent_tokens.rotate_oauth(token["id"], 60, tokens["refresh_token"])
        second = await agent_tokens.rotate_oauth(token["id"], 60, tokens["refresh_token"])
        assert first is not None and second is None


@pytest.mark.asyncio
async def test_a_refused_cimd_document_is_not_fetched_again_at_once(app, monkeypatch):
    calls = []

    async def fetch(url):
        calls.append(url)
        raise ValueError("unreachable")

    monkeypatch.setattr(mcp_oauth, "_fetch_document", fetch)
    async with _http(app) as http:
        for _ in range(3):
            assert (await _authorize(http, CIMD_ID, _pkce()[1])).status_code == 400
    assert calls == [CIMD_ID]


def test_shared_address_space_is_never_fetched(monkeypatch):
    monkeypatch.setattr(
        mcp_oauth.socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("100.64.1.1", 443))]
    )
    assert mcp_oauth._private_address("cgnat.example")


@pytest.mark.asyncio
async def test_registrations_are_throttled_per_address(app):
    from graphlagoon.mcp.server import _RegisterThrottle

    async with _http(app) as http:
        codes = [(await _register(http)).status_code for _ in range(_RegisterThrottle.REGISTER_PER_HOUR + 1)]
    assert codes[:-1] == [201] * _RegisterThrottle.REGISTER_PER_HOUR
    assert codes[-1] == 429


# ---------------------------------------------------------------------------
# Mounted inside another app at /viz, next to the host's own /mcp
# ---------------------------------------------------------------------------


@pytest.fixture
def host(monkeypatch):
    """A host with its own /mcp at the root that mounts graphlagoon at /viz;
    no issuer URL set, so the dev default must follow the mount."""
    from graphlagoon.app import create_mountable_app
    from graphlagoon.mcp.server import add_mcp_oauth_routes

    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    monkeypatch.setenv("GRAPH_LAGOON_AGENTS_ENABLED", "true")
    monkeypatch.setenv("GRAPH_LAGOON_MCP_OAUTH_ENABLED", "true")
    monkeypatch.delenv("GRAPH_LAGOON_MCP_OAUTH_ISSUER_URL", raising=False)
    monkeypatch.setenv("GRAPH_LAGOON_PORT", "8000")
    get_settings.cache_clear()
    InMemoryStore.reset()
    host = FastAPI()

    @host.post("/mcp")
    async def host_mcp():
        return {"host": True}

    add_mcp_oauth_routes(host, "/viz")
    sub = create_mountable_app(mount_prefix="/viz", include_frontend=False)
    host.mount("/viz", sub)
    yield host, sub
    mcp_oauth.set_public_prefix("/graphlagoon")
    InMemoryStore.reset()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_mounted_at_viz_beside_the_hosts_own_mcp(host):
    host_app, sub = host
    viz = "http://localhost:8000/viz"
    async with mcp_lifespan(sub), _http(host_app) as http:
        # the host's /mcp is untouched by graphlagoon's auth
        assert (await http.post("/mcp")).json() == {"host": True}

        # graphlagoon's /viz/mcp challenges, pointing under /viz
        r = await http.post("/viz/mcp", json={})
        assert r.status_code == 401
        assert f'resource_metadata="{viz}/.well-known/oauth-protected-resource"' in r.headers["www-authenticate"]

        # discovery at the host root (path-inserted) and under the mount agree
        root = (await http.get("/.well-known/oauth-protected-resource/viz/mcp")).json()
        under = (await http.get("/viz/.well-known/oauth-protected-resource/mcp")).json()
        assert root == under and root["resource"] == f"{viz}/mcp"
        meta = (await http.get("/.well-known/oauth-authorization-server/viz")).json()
        assert meta["issuer"] == viz and meta["token_endpoint"] == f"{viz}/token"

        # the whole flow under /viz
        client_id = (
            await http.post(
                "/viz/register",
                json={"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none", "client_name": "C"},
            )
        ).json()["client_id"]
        verifier, challenge = _pkce()
        r = await http.get(
            "/viz/authorize",
            params={"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
                    "code_challenge": challenge, "code_challenge_method": "S256", "state": "s"},
        )
        assert r.status_code == 302 and r.headers["location"].startswith(f"{viz}/oauth/consent?request=")
        assert "Path=/viz" in r.headers["set-cookie"]
        request_id = parse_qs(urlparse(r.headers["location"]).query)["request"][0]
        redirect = (
            await http.post(f"/viz/api/oauth/requests/{request_id}/approve", headers={"X-Forwarded-Email": OWNER})
        ).json()["redirect_to"]
        code = parse_qs(urlparse(redirect).query)["code"][0]
        tokens = (
            await http.post(
                "/viz/token",
                data={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
                      "client_id": client_id, "code_verifier": verifier},
            )
        ).json()
        ok = await http.post(
            "/viz/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": f"Bearer {tokens['access_token']}", "Accept": "application/json, text/event-stream"},
        )
        assert ok.status_code == 200 and "list_cases" in ok.text


async def _refresh(http, client_id, tokens):
    r = await http.post("/graphlagoon/token", data={
        "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id})
    assert r.status_code == 200, r.text
    return r.json()


async def _me(app, token, **args):
    async with _mcp(app, token) as client:
        result = await client.call_tool("whoami", args)
        return json.loads(result.content[0].text)["untrusted_data"]["agent"]["name"]


async def _agents(http):
    listed = (await http.get("/graphlagoon/api/agent-tokens", headers={"X-Forwarded-Email": OWNER})).json()
    return {t["id"]: (t["name"], t["program"]) for t in listed if t["active"]}


@pytest.mark.asyncio
async def test_a_dcr_client_without_a_name_is_what_it_always_was(app):
    """The page sent no body before names existed, and an old open tab still does."""
    async with mcp_lifespan(app), _http(app) as http:
        seen = {}
        client_id, tokens = await _connect(http, seen=seen)
        assert seen == {"suggested": "Claude Code", "in_use": []}
        assert await _me(app, tokens["access_token"]) == "Claude Code"
        assert await _me(app, (await _refresh(http, client_id, tokens))["access_token"]) == "Claude Code"
        assert list((await _agents(http)).values()) == [("Claude Code", "Claude Code")]


@pytest.mark.asyncio
async def test_two_dcr_connections_of_one_program_are_two_agents(app):
    async with mcp_lifespan(app), _http(app) as http:
        a_id, a = await _connect(http, name="  extractor ")
        seen = {}
        b_id, b = await _connect(http, name="reviewer", seen=seen)
        assert seen == {"suggested": "Claude Code", "in_use": ["extractor"]}
        assert await _me(app, a["access_token"]) == "extractor" and await _me(app, b["access_token"]) == "reviewer"
        renewed = await _refresh(http, a_id, a)  # the name lives on the connection, not on the secret
        assert await _me(app, renewed["access_token"]) == "extractor"
        agents = await _agents(http)
        assert sorted(agents.values()) == [("extractor", "Claude Code"), ("reviewer", "Claude Code")]
        # Its connection ended; the program registers anew (another client_id) and is offered its name back.
        gone = next(i for i, (n, _) in agents.items() if n == "extractor")
        await http.delete(f"/graphlagoon/api/agent-tokens/{gone}", headers={"X-Forwarded-Email": OWNER})
        seen = {}
        await _connect(http, seen=seen)
        assert seen == {"suggested": "extractor", "in_use": ["reviewer"]}
