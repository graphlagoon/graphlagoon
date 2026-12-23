"""Claims from an identity layer in front of graphlagoon (Entra ID, Okta…)
handed over by the host's user_provider as an ExternalIdentity, and the
``idp_claim`` group member kind they feed. In-memory store throughout."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from graphlagoon import ExternalIdentity
from graphlagoon.app import create_api_router
from graphlagoon.config import get_settings
from graphlagoon.db.memory_store import InMemoryStore, get_memory_store
from graphlagoon.middleware import auth
from graphlagoon.middleware.auth import normalize_claims
from graphlagoon.services.groups import InvalidMember, normalize_members
from graphlagoon.services.permissions import (
    check_permission,
    inspect_user,
    resolve_idp_claims,
)
from graphlagoon.services.users import touch_user

ANA = "ana@corp.com"
PERM = "context.create"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "false")
    monkeypatch.delenv("GRAPH_LAGOON_SUPERUSER_EMAILS", raising=False)
    get_settings.cache_clear()
    InMemoryStore.reset()
    yield monkeypatch
    auth.configure_auth(None)
    InMemoryStore.reset()
    get_settings.cache_clear()


@pytest.fixture
def analysts_only():
    """context.create restricted to a group whose only member is an IdP role."""
    store = get_memory_store()
    group = store.create_group(
        "analysts", members=[{"kind": "idp_claim", "value": "roles:graph.analyst"}]
    )
    store.set_permission(PERM, "restricted", [{"group_id": group.id, "effect": "allow"}])
    return group


def _client():
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router())
    return TestClient(app)


def _permissions(client):
    r = client.get("/api/config")
    assert r.status_code == 200, r.text
    return r.json()["permissions"]


class TestNormalize:
    def test_claims_are_lowercased_prefixed_and_deduplicated(self):
        claims = normalize_claims(
            {"Roles": ["Graph.Analyst", " graph.analyst ", ""], "groups": "OID-1"}
        )
        assert claims == frozenset({"roles:graph.analyst", "groups:oid-1"})

    def test_scalar_claim_values_are_accepted(self):
        assert normalize_claims({"tier": 3}) == frozenset({"tier:3"})

    def test_claims_are_capped(self):
        assert len(normalize_claims({"groups": [str(i) for i in range(2000)]})) == 500

    def test_member_value_must_be_claim_colon_value(self):
        assert normalize_members([{"kind": "idp_claim", "value": " Roles : Graph.Analyst "}]) == [
            {"kind": "idp_claim", "value": "roles:graph.analyst"}
        ]
        for bad in ("graph.analyst", "roles:", ":x"):
            with pytest.raises(InvalidMember):
                normalize_members([{"kind": "idp_claim", "value": bad}])


class TestMiddleware:
    def test_bare_email_provider_is_unchanged(self, analysts_only):
        auth.configure_auth(lambda request: ANA)
        assert PERM not in _permissions(_client())

    def test_role_on_the_request_grants_the_group(self, analysts_only):
        auth.configure_auth(
            lambda request: ExternalIdentity(ANA, claims={"roles": ["Graph.Analyst"]})
        )
        assert PERM in _permissions(_client())

    def test_without_the_role_the_restricted_permission_is_denied(self, analysts_only):
        auth.configure_auth(
            lambda request: ExternalIdentity(ANA, claims={"roles": ["Viewer"]})
        )
        assert PERM not in _permissions(_client())

    def test_async_provider(self, analysts_only):
        async def provider(request):
            return ExternalIdentity(ANA, claims={"roles": ["graph.analyst"]})

        auth.configure_auth(provider)
        assert PERM in _permissions(_client())

    def test_idp_session_of_another_person_is_rejected(self):
        auth.configure_auth(
            lambda request: ExternalIdentity(ANA, claims={}, idp_email="bob@corp.com")
        )
        r = _client().get("/api/config")
        assert r.status_code == 401
        assert r.json()["detail"]["error"]["code"] == "IDENTITY_MISMATCH"

    def test_same_person_any_case_passes(self):
        auth.configure_auth(lambda request: ExternalIdentity(ANA, idp_email="Ana@Corp.com"))
        assert _client().get("/api/config").status_code == 200

    def test_match_check_can_be_turned_off(self, env):
        env.setenv("GRAPH_LAGOON_AUTH_IDP_EMAIL_MUST_MATCH", "false")
        get_settings.cache_clear()
        auth.configure_auth(
            lambda request: ExternalIdentity(ANA, idp_email="ana.upn@corp.onmicrosoft.com")
        )
        assert _client().get("/api/config").status_code == 200

    def test_claims_are_persisted_for_later(self, analysts_only):
        auth.configure_auth(
            lambda request: ExternalIdentity(ANA, claims={"roles": ["graph.analyst"]})
        )
        _client().get("/api/config")
        user = get_memory_store().users[ANA]
        assert user.idp_claims == ["roles:graph.analyst"]
        assert user.idp_claims_at is not None

    def test_claims_do_not_leak_to_the_next_request(self, analysts_only):
        identities = iter(
            [
                ExternalIdentity(ANA, claims={"roles": ["graph.analyst"]}),
                ExternalIdentity("bob@corp.com", claims={}),
            ]
        )
        auth.configure_auth(lambda request: next(identities))
        client = _client()
        assert PERM in _permissions(client)
        assert PERM not in _permissions(client)


def test_claims_without_auth_middleware_fail_loudly():
    """Without AuthMiddleware the claims could be neither scoped nor
    persisted; ignoring them silently would skip deny rules."""
    app = FastAPI()
    app.include_router(create_api_router())
    auth.configure_auth(lambda request: ExternalIdentity(ANA, claims={"roles": ["x"]}))
    r = TestClient(app).get("/api/config")
    assert r.status_code == 500
    assert r.json()["detail"]["error"]["code"] == "AUTH_MISCONFIGURED"


class TestOffline:
    """Checks made while the user is not on the request (agent tokens,
    the admin inspector) use the persisted claims while they are fresh."""

    def test_fresh_persisted_claims_count(self, analysts_only):
        asyncio.run(touch_user(ANA, idp_claims=frozenset({"roles:graph.analyst"})))
        resolved = asyncio.run(resolve_idp_claims(ANA))
        assert resolved.source == "persisted"
        assert asyncio.run(check_permission(ANA, PERM)).allowed

    def test_expired_claims_count_as_none(self, analysts_only):
        asyncio.run(touch_user(ANA, idp_claims=frozenset({"roles:graph.analyst"})))
        get_memory_store().users[ANA].idp_claims_at = datetime.now(timezone.utc) - timedelta(
            seconds=get_settings().auth_idp_claims_max_age_seconds + 60
        )
        assert asyncio.run(resolve_idp_claims(ANA)).source == "expired"
        assert not asyncio.run(check_permission(ANA, PERM)).allowed

    def test_never_seen_user_has_no_claims(self, analysts_only):
        assert asyncio.run(resolve_idp_claims(ANA)).source == "none"
        assert not asyncio.run(check_permission(ANA, PERM)).allowed

    def test_touch_without_claims_keeps_the_stored_ones(self):
        asyncio.run(touch_user(ANA, idp_claims=frozenset({"roles:a"})))
        asyncio.run(touch_user(ANA))
        assert get_memory_store().users[ANA].idp_claims == ["roles:a"]

    def test_two_casings_of_one_user_use_the_newest_claims(self):
        asyncio.run(touch_user("Ana@corp.com", idp_claims=frozenset({"roles:admin"})))
        store = get_memory_store()
        store.users["Ana@corp.com"].idp_claims_at -= timedelta(hours=1)
        asyncio.run(touch_user(ANA, idp_claims=frozenset()))
        resolved = asyncio.run(resolve_idp_claims(ANA))
        assert resolved.claims == frozenset()

    def test_inspector_shows_via_and_provenance(self, analysts_only):
        asyncio.run(touch_user(ANA, idp_claims=frozenset({"roles:graph.analyst"})))
        report = asyncio.run(inspect_user(ANA))
        assert report["idp_claims"] == ["roles:graph.analyst"]
        assert report["idp_claims_source"] == "persisted"
        assert report["group_memberships"][0]["via"] == "idp:roles:graph.analyst"
        entry = next(p for p in report["permissions"] if p["id"] == PERM)
        assert entry["allowed"] is True
