"""Phase 3 of the agentic-first plan: an agent configures the platform.

An author-scoped token (minted only by someone an admin allowed, through a
group; being a superuser does not grant it) creates graph contexts that stay
private to the person, with any code it writes held until a person turns it on,
and proposes case types and library docs as drafts a superuser publishes."""

import json
from uuid import UUID

import pytest

pytest.importorskip("mcp")

from fastapi import FastAPI  # noqa: E402

from graphlagoon.app import create_api_router  # noqa: E402
from graphlagoon.config import get_settings  # noqa: E402
from graphlagoon.db.memory_store import InMemoryStore  # noqa: E402
from graphlagoon.mcp.server import mcp_lifespan, mount_mcp  # noqa: E402
from graphlagoon.middleware import auth  # noqa: E402
from graphlagoon.routers import graph_contexts  # noqa: E402
from tests.test_mcp_server import OWNER, _mcp, _rest  # noqa: E402

ADMIN = "admin@example.com"
CONTEXT = {
    "title": "Merchant risk · onboarding",
    "description": "Merchants (node_type Merchant) and the people behind them; OWNS points from a person to a merchant.",
    "edge_table_name": "main.graphs.edges",
    "node_table_name": "main.graphs.nodes",
    "node_types": ["Merchant", "Person"],
    "relationship_types": ["OWNS"],
    "context_menu_actions": [
        {"id": "crm", "kind": "open-url", "label": "Open in CRM", "target": "node", "enabled": True,
         "urlTemplate": "https://crm.example/{node_id}"},
        {"id": "deg", "kind": "show-table", "label": "Partners", "target": "node", "enabled": True,
         "source": {"type": "program", "code": "return []"}},
        {"id": "same", "kind": "show-same-value", "label": "Same city", "target": "node", "enabled": True,
         "property": "city"},
    ],
}
CASE_TYPE = {
    "label": "Merchant onboarding fraud",
    "outcomes": [{"id": "confirmed_fraud", "label": "Confirmed fraud", "closes_case": True},
                 {"id": "false_positive", "label": "False positive", "closes_case": True},
                 {"id": "needs_documents", "label": "Needs documents", "closes_case": False}],
    "stages": ["Triage", "Documents"],
    "fields": [{"id": "merchant_id", "label": "Merchant", "type": "text", "required": True}],
}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    monkeypatch.setenv("GRAPH_LAGOON_AGENTS_ENABLED", "true")
    monkeypatch.setenv("GRAPH_LAGOON_SUPERUSER_EMAILS", ADMIN)
    get_settings.cache_clear()
    InMemoryStore.reset()
    auth._agent_request_times.clear()

    async def no_check(*args, **kwargs):
        return None

    # The warehouse is not under test: the table and datasource checks pass.
    monkeypatch.setattr(graph_contexts, "_validate_or_400", no_check)
    monkeypatch.setattr(graph_contexts, "_validate_datasource_or_400", no_check)
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router())
    mount_mcp(app)
    yield app
    InMemoryStore.reset()
    get_settings.cache_clear()


async def _call(client, tool, **args):
    result = await client.call_tool(tool, args)
    text = result.content[0].text
    return (json.loads(text)["untrusted_data"] if not result.is_error else None), text


async def _grant_authoring(rest, email):
    admin = {"X-Forwarded-Email": ADMIN}
    group = (await rest.post("/api/admin/groups", json={"name": "Platform admins", "members": [
        {"kind": "email", "value": email}]}, headers=admin)).json()
    r = await rest.put("/api/admin/permissions/agent.author", json={
        "mode": "restricted", "rules": [{"group_id": group["id"], "effect": "allow"}]}, headers=admin)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_only_a_group_grant_mints_an_author_token_and_its_loss_stops_the_token(env):
    async with mcp_lifespan(env), _rest(env) as rest:
        denied = await rest.post("/api/agent-tokens", json={"name": "a", "scope": "author"})
        assert denied.status_code == 403 and "agent.author" in denied.json()["detail"]["error"]["message"]
        # A superuser holds every other permission, not this one.
        admin = {"X-Forwarded-Email": ADMIN}
        assert (await rest.post("/api/agent-tokens", json={"name": "a", "scope": "author"}, headers=admin)).status_code == 403
        permissions = (await rest.get("/api/admin/permissions", headers=admin)).json()["items"]
        assert next(p for p in permissions if p["id"] == "agent.author")["mode"] == "restricted"

        await _grant_authoring(rest, OWNER)
        created = await rest.post("/api/agent-tokens", json={"name": "setup", "scope": "author"})
        assert created.status_code == 201 and created.json()["scope"] == "author"
        token = {"Authorization": f"Bearer {created.json()['token']}"}
        assert (await rest.get("/api/org/agent-profile", headers=token)).json()["agent"]["scope"] == "author"

        await rest.put("/api/admin/permissions/agent.author", json={"mode": "restricted", "rules": []}, headers=admin)
        revoked = await rest.get("/api/org/agent-profile", headers=token)
        assert revoked.status_code == 403 and revoked.json()["detail"]["error"]["code"] == "AGENT_PERMISSION_REVOKED"


@pytest.mark.asyncio
async def test_an_author_agent_creates_a_private_context_with_its_code_held(env):
    async with mcp_lifespan(env), _rest(env) as rest:
        await _grant_authoring(rest, OWNER)
        plain = (await rest.post("/api/agent-tokens", json={"name": "plain"})).json()["token"]
        author = (await rest.post("/api/agent-tokens", json={"name": "setup", "scope": "author"})).json()["token"]

        async with _mcp(env, plain) as client:
            schema, _ = await _call(client, "describe_config", kind="context")
            assert "title" in schema["schema"]["properties"] and "private" in schema["apply"]
            dry, _ = await _call(client, "validate_config", kind="context", document=CONTEXT)
            assert dry["valid"] and dry["action"] == "create" and len(dry["held_for_review"]) == 2
            bad, _ = await _call(client, "validate_config", kind="context", document={**CONTEXT, "node_types": "Merchant"})
            assert not bad["valid"] and any(p.startswith("node_types") for p in bad["problems"])
            unsafe, _ = await _call(client, "validate_config", kind="context", document={
                **CONTEXT, "context_menu_actions": [{"id": "x", "kind": "open-url", "urlTemplate": "javascript:alert(1)"}]})
            assert not unsafe["valid"] and "javascript" in " ".join(unsafe["problems"])
            _, refused = await _call(client, "apply_config", kind="context", document=CONTEXT)
            assert "AUTHOR_SCOPE_REQUIRED" in refused
            assert (await rest.get("/api/graph-contexts")).json() == []  # the dry runs wrote nothing

        async with _mcp(env, author) as client:
            out, text = await _call(client, "apply_config", kind="context", document=CONTEXT)
            assert out is not None, text
            ctx = out["context"]
            assert out["action"] == "created" and ctx["owner_email"] == OWNER and ctx["shared_with"] == []
            enabled = {a["id"]: a["enabled"] for a in ctx["context_menu_actions"]}
            assert enabled == {"crm": False, "deg": False, "same": True}
            assert len(out["held_for_review"]) == 2 and out["url"] == f"/graph/{ctx['id']}"

            metric = {"id": "m1", "name": "Partners", "target": "node", "value_type": "number",
                      "code": "return 1", "auto_run": True}
            coded, text = await _call(client, "apply_config", kind="context", document={
                **CONTEXT, "title": "With a program", "context_menu_actions": [],
                "cluster_programs": [{"program_id": "p", "program_name": "Hubs", "code": "return []"}],
                "metric_definitions": [metric]})
            assert coded, text
            held = coded["context"]
            assert held["cluster_programs"][0]["pending_review"] is True
            assert held["metric_definitions"][0]["pending_review"] is True and held["metric_definitions"][0]["auto_run"] is False
            assert len(coded["held_for_review"]) == 2
            # A person turns the program on; the agent saving it back unchanged keeps it on.
            on = [{k: v for k, v in held["cluster_programs"][0].items() if k != "pending_review"}]
            await rest.put(f"/api/graph-contexts/{held['id']}", json={"cluster_programs": on})
            kept, _ = await _call(client, "apply_config", kind="context", target=held["id"], document={"cluster_programs": on})
            assert "pending_review" not in kept["context"]["cluster_programs"][0] and kept["held_for_review"] == []
            # A metric a person turned on, echoed back by the agent in its minimal form, stays on.
            m_on = {**metric, "auto_run": False}
            await rest.put(f"/api/graph-contexts/{held['id']}", json={"metric_definitions": [m_on]})
            echo, _ = await _call(client, "apply_config", kind="context", target=held["id"],
                                  document={"metric_definitions": [{k: metric[k] for k in ("id", "name", "target", "code")}]})
            assert echo["context"]["metric_definitions"][0]["pending_review"] is False, echo["held_for_review"]
            changed = [{**on[0], "code": "return [{cluster_id: 'x'}]"}]
            again, _ = await _call(client, "apply_config", kind="context", target=held["id"], document={"cluster_programs": changed})
            assert again["context"]["cluster_programs"][0]["pending_review"] is True

            edit, text = await _call(client, "apply_config", kind="context", target=ctx["id"],
                                     document={"description": "Card-not-present merchants only."})
            assert edit and edit["action"] == "updated" and edit["changed"] == ["description"], text

            # A person turns the program on; the agent's next unrelated edit keeps it on.
            actions = [{**a, "enabled": True} for a in ctx["context_menu_actions"]]
            await rest.put(f"/api/graph-contexts/{ctx['id']}", json={"context_menu_actions": actions})
            again, _ = await _call(client, "apply_config", kind="context", target=ctx["id"],
                                   document={"context_menu_actions": actions})
            assert all(a["enabled"] for a in again["context"]["context_menu_actions"])
            changed = [{**actions[1], "source": {"type": "program", "code": "return [{a: 1}]"}}]
            rewritten, _ = await _call(client, "apply_config", kind="context", target=ctx["id"],
                                       document={"context_menu_actions": changed})
            assert rewritten["context"]["context_menu_actions"][0]["enabled"] is False  # new code: held again

            # A null list leaves the actions alone; a wrong shape is a problem, not a crash.
            kept, _ = await _call(client, "apply_config", kind="context", target=ctx["id"],
                                  document={"context_menu_actions": None, "description": "Kept actions."})
            assert len(kept["context"]["context_menu_actions"]) == 1
            broken, _ = await _call(client, "validate_config", kind="context", target=ctx["id"],
                                    document={"context_menu_actions": ["x"]})
            assert broken["valid"] is False
            _, bad_target = await _call(client, "apply_config", kind="context", target="not-an-id", document={})
            assert "INVALID_TARGET" in bad_target

            # A shared exploration of it lets others read the context: then it is a person's to edit too.
            from graphlagoon.db.memory_store import get_memory_store
            exploration = get_memory_store().create_exploration(UUID(ctx["id"]), "View", OWNER, {})
            await rest.post(f"/api/explorations/{exploration.id}/share", json={"email": "bia@example.com", "permission": "read"})
            _, refused = await _call(client, "apply_config", kind="context", target=ctx["id"], document={"description": "x"})
            assert "CONTEXT_SHARED" in refused
            get_memory_store().delete_exploration(exploration.id)

            # Once shared, the context is a person's to edit.
            await rest.post(f"/api/graph-contexts/{ctx['id']}/share", json={"email": "bia@example.com", "permission": "read"})
            _, refused = await _call(client, "apply_config", kind="context", target=ctx["id"], document={"description": "x"})
            assert "CONTEXT_SHARED" in refused

        audit = (await rest.get("/api/admin/audit", params={"action": "context.create"},
                                headers={"X-Forwarded-Email": ADMIN})).json()["items"]
        assert audit and audit[0]["metadata"]["agent"]["name"] == "setup"


@pytest.mark.asyncio
async def test_case_types_and_library_docs_arrive_as_drafts_a_superuser_publishes(env):
    admin = {"X-Forwarded-Email": ADMIN}
    async with mcp_lifespan(env), _rest(env) as rest:
        await _grant_authoring(rest, OWNER)
        author = (await rest.post("/api/agent-tokens", json={"name": "setup", "scope": "author"})).json()["token"]
        async with _mcp(env, author) as client:
            dry, _ = await _call(client, "validate_config", kind="case_type", target="merchant_onboarding_fraud", document=CASE_TYPE)
            assert dry == {"valid": True, "action": "draft", "replaces": False,
                           "draft": "draft-case-type-merchant_onboarding_fraud", "held_for_review": []}
            bad, _ = await _call(client, "validate_config", kind="case_type", target="Bad Slug", document=CASE_TYPE)
            assert not bad["valid"] and "INVALID_SLUG" in bad["problems"][0]
            missing, _ = await _call(client, "validate_config", kind="case_type", target="x",
                                     document={**CASE_TYPE, "playbook": "nope"})
            assert "UNKNOWN_PLAYBOOK" in missing["problems"][0]

            playbook = {"title": "Triage a merchant", "kind": "playbook", "body": "1. Read the merchant."}
            doc, _ = await _call(client, "apply_config", kind="library_doc", target="merchant_triage", document=playbook)
            assert doc["draft"] == "draft-library-doc-merchant_triage"
            # The type may name the playbook it proposed alongside.
            drafted, text = await _call(client, "apply_config", kind="case_type", target="merchant_onboarding_fraud",
                                        document={**CASE_TYPE, "playbook": "merchant_triage"})
            assert drafted and drafted["action"] == "drafted", text
            assert "merchant_onboarding_fraud" not in [t["slug"] for t in (await rest.get("/api/org/case-types")).json()]

        # A draft is a proposal: not listed or served as guidance, and nothing may name it.
        assert not any(d["kind"] == "draft" for d in (await rest.get("/api/org/library")).json())
        assert (await rest.get("/api/org/library/draft-library-doc-merchant_triage")).status_code == 404
        async with _mcp(env, author) as client:
            listed, _ = await _call(client, "get_playbook")
            assert not any(d["kind"] == "draft" for d in listed)
            sneaky, _ = await _call(client, "validate_config", kind="case_type", target="sneaky",
                                    document={**CASE_TYPE, "playbook": "draft-library-doc-merchant_triage"})
            assert "UNKNOWN_PLAYBOOK" in sneaky["problems"][0]
        await rest.post("/api/admin/library", json={"slug": "draft-case-type-taken", "title": "A real doc", "body": "x"},
                        headers=admin)
        async with _mcp(env, author) as client:
            _, taken = await _call(client, "apply_config", kind="case_type", target="taken", document=CASE_TYPE)
            assert "DRAFT_SLUG_TAKEN" in taken
        assert (await rest.get("/api/org/library/draft-case-type-taken")).json()["body"] == "x"
        drafts = (await rest.get("/api/org/library", params={"kind": "draft"})).json()
        assert {d["slug"] for d in drafts} == {"draft-case-type-merchant_onboarding_fraud", "draft-library-doc-merchant_triage"}
        assert json.loads(drafts[0]["body"])["proposed_by"]["agent"] == "setup"
        assert (await rest.post("/api/admin/drafts/draft-case-type-merchant_onboarding_fraud/publish")).status_code == 403
        early = await rest.post("/api/admin/drafts/draft-case-type-merchant_onboarding_fraud/publish", headers=admin)
        assert early.status_code == 409 and "publish the draft of that doc first" in early.json()["detail"]["error"]["message"]
        assert (await rest.post("/api/admin/drafts/draft-library-doc-merchant_triage/publish", headers=admin)).status_code == 200
        published = await rest.post("/api/admin/drafts/draft-case-type-merchant_onboarding_fraud/publish", headers=admin)
        assert published.status_code == 200, published.text
        got = (await rest.get("/api/org/case-types/merchant_onboarding_fraud")).json()
        assert got["label"] == "Merchant onboarding fraud" and len(got["outcomes"]) == 3 and got["playbook"] == "merchant_triage"
        assert (await rest.get("/api/org/library/merchant_triage")).json()["body"] == "1. Read the merchant."
        assert (await rest.get("/api/org/library", params={"kind": "draft"})).json() == []
        actions = [e["action"] for e in (await rest.get("/api/admin/audit", headers=admin)).json()["items"]]
        assert actions.count("draft.write") == 2 and actions.count("draft.publish") == 2


@pytest.mark.asyncio
async def test_a_dry_run_shows_the_graph_a_new_context_would_have(env, monkeypatch):
    from tests.test_context_sources import EDGES, NODES, _Tables

    monkeypatch.setattr(graph_contexts, "get_warehouse", lambda: _Tables(EDGES, NODES, "party_id"))
    document = {"title": "Payments", "edge_table_name": "main.pay.transfers", "node_table_name": "main.pay.parties"}
    async with mcp_lifespan(env), _rest(env) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "plain"})).json()["token"]
        async with _mcp(env, token) as client:
            out, _ = await _call(client, "validate_config", kind="context", document=document)
            seen = out["preview"]
            # Columns left out are guessed: what to write in the document comes back.
            assert seen["edge_structure"]["src_col"] == "payer_id" and seen["node_structure"]["node_id_col"] == "party_id"
            assert len(seen["edges"]) == 5 and seen["edges"][0]["src"]["name"] == "Party 0" and seen["match"]["payee_id"] == 1
            out, _ = await _call(client, "validate_config", kind="context", document={
                **document, "edge_structure": {"src_col": "payer_name"}})
            assert out["preview"]["suggestions"][0]["column"] == "payer_id"
            out, _ = await _call(client, "validate_config", kind="context", document={**document, "edge_table_name": "main.pay.gone"})
            assert "TABLE_UNREADABLE" in out["preview"]["problem"]
            out, _ = await _call(client, "validate_config", kind="context", document={"title": "N", "datasource_type": "neptune"})
            assert "preview" not in out
        # Rows of a table are for whoever may create a context over it, not for a token kept to some cases.
        case = (await rest.post("/api/investigations", json={"title": "Caso"})).json()["id"]
        scoped = (await rest.post("/api/agent-tokens", json={"name": "c", "scope": "case", "investigation_ids": [case]})).json()["token"]
        async with _mcp(env, scoped) as client:
            out, refused = await _call(client, "validate_config", kind="context", document=document)
            assert out is None or "preview" not in out, refused
        admin = {"X-Forwarded-Email": ADMIN}
        await rest.put("/api/admin/permissions/context.create", json={"mode": "restricted", "rules": []}, headers=admin)
        async with _mcp(env, token) as client:
            out, _ = await _call(client, "validate_config", kind="context", document=document)
            assert "preview" not in out
