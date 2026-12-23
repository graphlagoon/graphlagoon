"""MCP server at /mcp (05 §6): the SDK client acts as an analyst on the case
through tools that are twins of the human actions, every write attributed to
the agent, suggestions where the case says so, case data as untrusted data."""

import base64
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mcp")

try:
    import gsql2rsql  # noqa: F401
except ImportError:
    from unittest.mock import MagicMock as _MagicMock

    for _name in (
        "gsql2rsql",
        "gsql2rsql.parser",
        "gsql2rsql.parser.opencypher_parser",
        "gsql2rsql.planner",
        "gsql2rsql.planner.logical_plan",
        "gsql2rsql.planner.subquery_flattening",
        "gsql2rsql.planner.pass_manager",
        "gsql2rsql.renderer",
        "gsql2rsql.renderer.sql_renderer",
        "gsql2rsql.renderer.schema_provider",
        "gsql2rsql.common",
        "gsql2rsql.common.schema",
    ):
        sys.modules[_name] = _MagicMock()

import httpx  # noqa: E402
import httpx2  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from graphlagoon.app import create_api_router  # noqa: E402
from graphlagoon.config import get_settings  # noqa: E402
from graphlagoon.db.memory_store import InMemoryStore  # noqa: E402
from graphlagoon.mcp.registry import TOOL_ROUTES  # noqa: E402
from graphlagoon.mcp.server import AUTHOR_ONLY_TOOLS, mcp_lifespan, mount_mcp  # noqa: E402
from graphlagoon.middleware import auth  # noqa: E402
from graphlagoon.routers import graph as graph_router  # noqa: E402
from graphlagoon.services import investigation_storage, org_library, snapshot  # noqa: E402
from graphlagoon.services.blob_storage import LocalBlobStore  # noqa: E402
from tests.test_case_queries import _Datasource  # noqa: E402

OWNER = "owner@example.com"
DOC = "078-05-1120"
SNAPSHOT = {
    "nodes": [
        {"id": "p1", "type": "Person", "properties": {"name": "Ana", "national_id": DOC, "phone": "415 555 0100"}},
        {"id": "p2", "type": "Person", "properties": {"name": "Bia", "national_id": "219-09-9999", "phone": "415 555 0100"}},
        {"id": "c1", "type": "Account", "properties": {"account": "0341-1234-567890"}},
    ],
    "edges": [{"id": "e1", "source": "p1", "target": "c1", "type": "HOLDS", "properties": {}}],
}


class _Snapshots:
    def __init__(self, data=SNAPSHOT):
        self.data = data

    async def load(self, exploration_id):
        return snapshot.compress_snapshot(self.data)


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    monkeypatch.setenv("GRAPH_LAGOON_AGENTS_ENABLED", "true")
    monkeypatch.setenv("GRAPH_LAGOON_WAREHOUSE_POLL_INTERVAL", "0")
    get_settings.cache_clear()
    InMemoryStore.reset()
    auth._agent_request_times.clear()
    monkeypatch.setattr(investigation_storage, "_store", LocalBlobStore(str(tmp_path)))
    monkeypatch.setattr(snapshot, "get_snapshot_service", lambda: _Snapshots())
    ds = _Datasource()
    monkeypatch.setattr(graph_router, "resolve_datasource_or_400", lambda context: ds)

    async def no_scope(*args, **kwargs):
        return None

    monkeypatch.setattr(graph_router, "enforce_query_scope", no_scope)
    monkeypatch.setattr("graphlagoon.services.datasource.base.require_capability", lambda *a, **k: None)
    store = InMemoryStore.get_instance()
    context = store.create_graph_context(
        "Bank", "e", "n", OWNER,
        identity_keys=[{"node_type": "Person", "entity": "Person", "source": {"name": "national_id"}, "normalize": "digits"}],
    )
    exploration = store.create_exploration(context.id, "Mule accounts", OWNER, {"has_snapshot": True})
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router())
    mount_mcp(app)
    yield app, exploration
    InMemoryStore.reset()
    get_settings.cache_clear()


def _rest(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Forwarded-Email": OWNER}
    )


def _mcp(app, token):
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={"Authorization": f"Bearer {token}"})
    return Client(streamable_http_client("http://test/mcp", http_client=http))


async def _tool(client, tool, **args):
    result = await client.call_tool(tool, args)
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)["untrusted_data"]


async def _resource(client, uri):
    result = await client.read_resource(uri)
    return result.contents[0].text


@pytest.mark.asyncio
async def test_agent_works_the_case_end_to_end(env):
    """brief → search → save+run query → table → group → role (suggested) →
    markdown read as text → changes_since; a person confirms inline."""
    app, exploration = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        async with _mcp(app, token) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            # an author-only tool is hidden from a token without the author scope
            assert set(tools) == set(TOOL_ROUTES) - AUTHOR_ONLY_TOOLS
            assert {"list_cases", "get_brief", "read_item", "add_item", "upload_file",
                    "group", "run_analysis", "changes_since", "get_playbook", "get_case_type"} <= set(tools)
            assert not {n for n in tools if any(w in n.replace("propose_decision", "").replace("decide_case", "") for w in ("delete", "share", "decision", "export", "confirm", "reject"))}
            assert "POST /api/investigations/{investigation_id}/items" in tools["add_item"].meta["human_equivalent"]
            assert not {"add_note", "add_document", "add_table", "save_query", "import_file", "search_entities", "list_events", "list_enrichments", "lookup_enrichment"} & set(tools)
            # What a client learns on connecting: which tools only read, and how a person reads the work.
            assert tools["read_item"].annotations.read_only_hint is True and tools["query_context"].annotations.read_only_hint is True
            assert tools["add_item"].annotations.read_only_hint is False and tools["add_item"].annotations.destructive_hint is False
            assert tools["edit_exploration"].annotations.destructive_hint is True
            prompts = {p.name for p in (await client.list_prompts()).prompts}
            assert prompts == set(org_library.SEED) | {"playbook"}
            prompt = await client.get_prompt("assemble_brief", {"investigation_id": "c-1"})
            assert "Case c-1" in prompt.messages[0].content.text and "write_brief" in prompt.messages[0].content.text
            templates = {t.uri_template for t in (await client.list_resource_templates()).resource_templates}
            assert {"case://{investigation_id}/brief", "case://{investigation_id}/items/{item_id}",
                    "case://{investigation_id}/graph{?offset,limit}", "case://{investigation_id}/changes{?since}",
                    "org://playbooks/{slug}", "org://case-types/{slug}"} <= templates

            case = await _tool(client, "create_case", title="Mule network", external_ref="ALRT-7")
            cid = case["id"]
            again = await _tool(client, "create_case", title="Mule network (retry)", external_ref="ALRT-7")
            assert (case["created"], again["created"], again["id"]) == (True, False, cid)  # a retry is safe
            listed = await _tool(client, "list_cases", external_ref="ALRT-7")
            assert listed["total"] == 1 and listed["items"][0]["id"] == cid
            t0 = (await _tool(client, "changes_since", investigation_id=cid))["now"]

            # 1. brief, as a tool and as a resource
            assert (await _tool(client, "get_brief", investigation_id=cid))["text"] in (None, "")
            wrote = await _tool(client, "write_brief", investigation_id=cid, text="# Brief\nPass-through account")
            # The brief's shape is advice, not a gate: the result names the headings left out.
            assert wrote["version"] == 1 and "What is established" in wrote["missing_headings"] and len(wrote["missing_headings"]) == 5
            assert "Pass-through account" in await _resource(client, f"case://{cid}/brief")

            # 2. material and search
            ref = await _tool(client, "add_item", investigation_id=cid, kind="graph", subkind="exploration_ref",
                              exploration_id=str(exploration.id))
            assert ref["author_kind"] == "agent" and ref["status"] == "confirmed"
            doc = await _tool(client, "add_item", investigation_id=cid, kind="document", title="summary.md",
                              text=f"# Summary\nHolder {DOC} received from 5 victims")
            link = await _tool(client, "add_item", investigation_id=cid, kind="document", title="Policy", url="https://example.com/policy")
            assert (doc["subkind"], link["subkind"], link["provenance"]["url"]) == ("markdown", "link", "https://example.com/policy")
            hits = await _tool(client, "search_case", investigation_id=cid, q="holder")
            assert [h["title"] for h in hits] == ["summary.md"] and DOC in hits[0]["snippet"]

            # 3. a saved query of the case, run against the (mocked) warehouse
            query = await _tool(client, "add_item", investigation_id=cid, kind="query", context_id=str(exploration.graph_context_id),
                                title="Top receivers", query={"text": "SELECT doc, total FROM t WHERE region = :region",
                                "parameters": [{"id": "region", "label": "Region", "default": "west"}]})
            assert query["kind"] == "query" and query["query"]["parameters"][0]["id"] == "region"
            ran = await _tool(client, "run_query", investigation_id=cid, item_id=query["id"])
            assert ran["latest"]["run"]["row_count"] == 2 and ran["latest"]["run"]["author_kind"] == "agent"
            rows = await _tool(client, "read_item", investigation_id=cid, item_id=query["id"])
            assert "12345678901" in rows["text"]  # what the person sees, the agent sees

            # 4. a table the agent computed, then a group of entities
            table = await _tool(client, "add_item", investigation_id=cid, kind="table", title="Mules", columns=["account", "n"], rows=[["1", 5]])
            assert table["subkind"] == "result" and table["provenance"] == {"tool": "agent"}
            graph = await _tool(client, "get_graph", investigation_id=cid, limit=2)
            assert graph["total"] == 3 and len(graph["nodes"]) == 2
            people = [n["uid"] for n in (await _tool(client, "get_graph", investigation_id=cid))["nodes"] if n["type"] == "Person"]
            ana = "Person:078051120"
            assert ana in people
            grp = await _tool(client, "group", investigation_id=cid, action="create", name="Ring", entity_ids=[ana])
            assert grp["kind"] == "group" and grp["status"] == "confirmed" and grp["value"]["by"] == "agent"
            grp = await _tool(client, "group", investigation_id=cid, action="add", name="Ring", entity_ids=people)
            assert sorted(grp["targets"]) == sorted(people)
            grp = await _tool(client, "group", investigation_id=cid, action="remove", group_id=grp["id"], entity_ids=[ana])
            assert grp["targets"] == [u for u in people if u != ana]

            # 5. a role from the org vocabulary: suggested, a person confirms
            types = await _tool(client, "get_case_type")
            assert [t["slug"] for t in types] == ["general"]
            assert (await _tool(client, "get_case_type", slug="general"))["outcomes"] == []
            role = await _tool(client, "annotate", investigation_id=cid, kind="role", targets=[ana],
                               value={"role": "mule"}, reason="Forwards within minutes")
            assert role["status"] == "suggested" and role["targets"] == [ana]
            note = await _tool(client, "add_item", investigation_id=cid, kind="note", text="Received from 5 victims", entity_ids=[ana])
            assert note["subkind"] == "anchored" and note["anchor"]["entity_ids"] == [ana]
            missing = await client.call_tool("add_item", {"investigation_id": cid, "kind": "note", "text": "x", "entity_ids": ["Person:nobody"]})
            assert missing.is_error and "ENTITY_NOT_FOUND" in missing.content[0].text
            status = await _tool(client, "update_case", investigation_id=cid, status="analysis", tags=["fraud"])
            assert status["status"] == "open" and status["tags"] == ["fraud"]  # status change is a suggestion

            # 6. the markdown item as text, by tool and by resource; never bytes
            read = await _tool(client, "read_item", investigation_id=cid, item_id=doc["id"], offset=10, limit=18)
            assert read["text"] == f"Holder {DOC}" and read["text_length"] == len(f"# Summary\nHolder {DOC} received from 5 victims")
            assert DOC in await _resource(client, f"case://{cid}/items/{doc['id']}")
            pinned = await _tool(client, "pin_evidence", investigation_id=cid, item_id=doc["id"], label="E1")
            assert pinned["pinned_by"] == OWNER and pinned["version"] == 1
            assert pinned["evidence"] == "E1"  # the number a brief or a rationale cites

            # 7. what changed since the start, and since now
            changes = await _tool(client, "changes_since", investigation_id=cid, since=t0)
            kinds = {e["kind"] for e in changes["events"]}
            assert {"item.created", "role.suggested", "group.set", "item.pinned", "status_change.suggested"} <= kinds
            assert {i["title"] for i in changes["items"]} >= {"summary.md", "Top receivers", "Mules"}
            assert {a["kind"] for a in changes["annotations"]} == {"group", "role", "status_change"}
            later = json.loads(await _resource(client, f"case://{cid}/changes?since={changes['now']}"))["untrusted_data"]
            assert later["events"] == [] and later["items"] == []
            playbook = await _tool(client, "get_playbook", slug="triage")
            assert playbook["seeded"] and "run_analysis" in playbook["body"]
            assert "write_brief" in await _resource(client, "org://playbooks/triage")
            summary = await _tool(client, "get_case", investigation_id=cid)
            # What waits for a person here: the default when the case sets none (notes and documents enter directly).
            assert "role" in summary["agent_suggest_kinds"] and "note" not in summary["agent_suggest_kinds"]
            assert summary["suggested"] == 2 and summary["case_type"]["label"] == "General"

        # A person sees the real ids; every write shows the agent acting for OWNER.
        stored = (await rest.get(f"/api/investigations/{cid}/annotations?kind=role")).json()
        assert stored[0]["targets"] == ["Person:078051120"] and stored[0]["author_kind"] == "agent"
        r = await rest.post(f"/api/investigations/{cid}/annotations/{stored[0]['id']}/confirm")
        assert r.status_code == 200 and r.json()["confirmed_by"] == OWNER
        events = (await rest.get(f"/api/investigations/{cid}/events")).json()
        agent_events = [e for e in events if e["kind"] != "role.confirmed"]
        assert agent_events and all(e["actor_kind"] == "agent" and e["agent_name"] == "claude" for e in agent_events)
        assert all(e["actor_email"] == OWNER for e in events)
        [t] = (await rest.get("/api/agent-tokens")).json()
        assert t["last_used_at"] is not None


@pytest.mark.asyncio
async def test_people_are_kept_out_of_mcp_and_agents_out_of_human_only_routes(env):
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "ro"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
        r = await rest.post(f"/api/investigations/{cid}/decisions", json={"outcome_label": "No action", "rationale": "x"},
                            headers={"Authorization": f"Bearer {token}"})
        # A general case leaves decisions to people (the type does not let agents decide).
        assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "AGENT_CANNOT_DECIDE"
        # Without an agent token there is no MCP: a person uses the UI.
        assert (await rest.post("/mcp", json={})).status_code == 401


@pytest.mark.asyncio
async def test_a_case_scoped_token_cannot_open_cases(env):
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
        token = (await rest.post("/api/agent-tokens", json={"name": "scoped", "scope": "case", "investigation_ids": [cid]})).json()["token"]
        async with _mcp(app, token) as client:
            result = await client.call_tool("create_case", {"title": "elsewhere"})
            assert result.is_error and "CASE_SCOPED_TOKEN" in result.content[0].text
        # REST already refuses it before the service (the case routes of a scoped token are its cases).
        r = await rest.post("/api/investigations", json={"title": "y"}, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_run_analysis_er_and_links_suggest_and_group(env, monkeypatch):
    app, exploration = env
    snap = {"nodes": [
        {"id": "p1", "type": "Person", "properties": {"name": "Ana Lima", "national_id": DOC, "postcode": "01001-000",
                                                      "phone": "415 555 0100", "email": "ana@example.com"}},
        {"id": "t9", "type": "Holder", "properties": {"name": "ANA LIMA", "email": "Ana@Example.com", "phone": "(415) 555-0100"}},
        {"id": "p3", "type": "Person", "properties": {"name": "Caio", "national_id": "219-09-9999", "phone": "415-555-0100"}},
    ], "edges": []}
    monkeypatch.setattr(snapshot, "get_snapshot_service", lambda: _Snapshots(snap))
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
        url = f"/api/investigations/{cid}"
        await rest.post(f"{url}/items", json={"kind": "graph", "subkind": "exploration_ref", "exploration_id": str(exploration.id)})
        async with _mcp(app, token) as client:
            out = await _tool(client, "run_analysis", investigation_id=cid, kind="er")
            assert len(out["created"]) == 1 and out["created"][0]["status"] == "suggested"
            assert (await _tool(client, "run_analysis", investigation_id=cid, kind="er"))["created"] == []  # no duplicates
            [same] = await _tool(client, "list_annotations", investigation_id=cid, kind="same_as")
            assert same["targets"][0] == "Person:078051120" and same["targets"][1].startswith("t9@")
            links = await _tool(client, "run_analysis", investigation_id=cid, kind="links",
                                params={"attributes": ["phone"]}, save=True, title="Links by phone")
            assert links["result"]["pairs"][0]["shared"] == ["phone"] and links["item"]["subkind"] == "derived"
            assert links["item"]["provenance"]["tool"] == "links"
            assert all(e["type"] == "shares_phone" for e in links["result"]["edges"])
            # the saved derived layer is part of the unified graph: the linked entities are now a community
            communities = await _tool(client, "run_analysis", investigation_id=cid, kind="communities")
            [ring] = communities["result"]["communities"]
            assert ring["size"] == 3 and "Person:078051120" in ring["members"]
        [stored] = (await rest.get(f"{url}/annotations?kind=same_as")).json()
        r = await rest.post(f"{url}/annotations/{stored['id']}/confirm")
        assert r.status_code == 200, r.text
        graph = (await rest.get(f"{url}/graph")).json()
        assert len(graph["nodes"]) == 2 and any(n["properties"].get("postcode") == "01001-000" for n in graph["nodes"])


@pytest.mark.asyncio
async def test_run_analysis_trace_paths_and_communities_on_the_case_graph(env, monkeypatch):
    """The flow-chain fixture as an exploration item; route and tool give the
    browser's FIFO numbers, with the method stamp, and journal the run."""
    from tests.test_trace import FIXTURE

    app, exploration = env
    snap = {
        "nodes": [{"id": n["node_id"], "type": n["node_type"], "properties": n.get("properties", {})} for n in FIXTURE["nodes"]],
        "edges": [{"id": e["edge_id"], "source": e["src"], "target": e["dst"], "type": e["relationship_type"],
                   "properties": e["properties"]} for e in FIXTURE["edges"]],
    }
    monkeypatch.setattr(snapshot, "get_snapshot_service", lambda: _Snapshots(snap))
    ctx = str(exploration.graph_context_id)
    InMemoryStore.get_instance().update_graph_context(exploration.graph_context_id, edge_semantics=FIXTURE["edge_semantics"])
    fifo = next(c["expected"] for c in FIXTURE["cases"] if c["name"] == "fifo")
    stops = {"stop_types": FIXTURE["params"]["stopTypes"], "min_amount": FIXTURE["params"]["minAmount"]}
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
        url = f"/api/investigations/{cid}"
        item = (await rest.post(f"{url}/items", json={"kind": "graph", "subkind": "exploration_ref",
                                                        "exploration_id": str(exploration.id)})).json()
        sid = item["id"]

        r = await rest.post(f"{url}/analysis/trace", json={"seed_edge_ids": [f"{sid}:e2"], **stops})
        assert r.status_code == 200, r.text
        result = r.json()
        assert result["exits"] == {f"{k}@{ctx}": v for k, v in fifo["exits"].items()}
        assert result["coverage"] == fifo["coverage"] and result["method"]["engine"] == "server"

        async with _mcp(app, token) as client:
            out = await _tool(client, "run_analysis", investigation_id=cid, kind="trace",
                              params={"seed_node": f"0001-9@{ctx}", "allocation": "proportional", **stops}, save=True)
            assert out["result"]["exits"][f"exchange-gama@{ctx}"] == 1597.73
            assert out["result"]["method"]["seedEdgeIds"] == [f"{sid}:e2"]
            # The run is kept as a table item stamped with the method; the agent pins it.
            assert out["item"]["provenance"]["params"]["allocation"] == "proportional"
            await _tool(client, "pin_evidence", investigation_id=cid, item_id=out["item"]["id"])
            paths = await _tool(client, "run_analysis", investigation_id=cid, kind="paths",
                                params={"source": f"0001-9@{ctx}", "target": f"atm-cash@{ctx}"})
            assert [n.split("@")[0] for n in paths["result"]["paths"][0]["nodes"]] == ["0001-9", "4471-0", "5520-3", "atm-cash"]
            communities = await _tool(client, "run_analysis", investigation_id=cid, kind="communities", params={"min_size": 3})
            assert communities["result"]["communities"][0]["size"] >= 3
            result = await client.call_tool("run_analysis", {"investigation_id": cid, "kind": "nope"})
            assert result.is_error and "UNKNOWN_ANALYSIS" in result.content[0].text

        package = (await rest.get(f"{url}/export?format=json")).json()
        assert package["trace_methods"][0]["method"]["allocation"] == "proportional"
        events = (await rest.get(f"{url}/events")).json()
        assert [e["payload"]["allocation"] for e in events if e["kind"] == "trace.run"] == ["fifo", "proportional"]
        assert any(e["kind"] == "path.run" for e in events)


PNG = (  # a 1×1 PNG
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
)
RING = {
    "label": "Fraud ring",
    "vocabularies": {"roles": ["mule", "organizer"], "tags": [], "link_attributes": ["phone"]},
    "outcomes": [
        {"id": "escalate", "label": "Escalate as a ring", "closes_case": True},
        {"id": "monitor", "label": "Keep monitoring", "closes_case": False},
    ],
    "actions": [{"id": "block", "label": "Block the accounts", "due_hours": 2}],
    "fields": [{"id": "alert_id", "label": "Alert", "type": "text", "required": True}],
    "report_templates": ["ring-memo"],
}
SIGNUPS = {
    "version": 1, "name": "Sign-ups",
    "inputs": {"t": {"match": "*.csv", "delimiter": ";", "header": True}},
    "nodes": [
        {"key": "customer", "type": "Customer", "from": "t", "id": "t.customer"},
        {"key": "phone", "type": "Phone", "from": "t", "id": {"col": "t.phone", "normalize": "phone"}},
    ],
    "edges": [{"from": "t", "type": "USES_PHONE", "endpoints": {"self": "customer", "other": "phone"}}],
}


@pytest.mark.asyncio
async def test_claude_code_works_a_case_from_the_alert_to_the_proposed_decision(env):
    """06 P8: the acceptance flow of a Claude Code session — case types, an
    idempotent case from an alert, a file mapped onto the graph, a role, a task,
    an image it can look at, a report from the org template, the entity in another
    case, a proposed decision — and the person records it from the app."""
    from graphlagoon.services import case_types

    app, _ = env
    await org_library.put_doc("ring-memo", "Ring memo", "# Ring memo · {{case.title}}\n\n{{roles}}\n\nAlert {{fields.alert_id}}", "template")
    await case_types.put_case_type("fraud_ring", RING)
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        async with _mcp(app, token) as client:
            # 0. the quickstart playbook and the org's types
            quick = await _tool(client, "get_playbook", slug="claude_code_quickstart")
            assert "propose_decision" in quick["body"]
            assert [t["slug"] for t in await _tool(client, "get_case_type")] == ["general", "fraud_ring"]
            ring = await _tool(client, "get_case_type", slug="fraud_ring")
            assert [o["id"] for o in ring["outcomes"]] == ["escalate", "monitor"] and ring["fields"][0]["required"]

            # 1. a case for the alert, idempotent; another older case shares the phone
            case = await _tool(client, "create_case", title="Ring · sign-ups", case_type="fraud_ring",
                               fields={"alert_id": "ALRT-9"}, external_ref="ALRT-9")
            again = await _tool(client, "create_case", title="retry", case_type="fraud_ring",
                                fields={"alert_id": "ALRT-9"}, external_ref="ALRT-9")
            cid = case["id"]
            assert (case["created"], again["created"], again["id"]) == (True, False, cid)
            older = await _tool(client, "create_case", title="Refunds · last month", case_type="fraud_ring", fields={"alert_id": "A-1"})

            # 2. files onto the graph through a mapping
            csv = "customer;phone\nC1;+1 415 555 0100\nC2;415-555-0100\nC3;415 555 0199\n"
            for target, text in ((cid, csv), (older["id"], "customer;phone\nR7;(415) 555-0100\n")):
                imported = await _tool(client, "upload_file", investigation_id=target, filename="signups.csv", text=text,
                                       mapping={"as": "graph", "spec": SIGNUPS})
                assert imported["mapping"]["as"] == "graph"
                assert imported["shown_as"].startswith("nodes and edges on the case canvas")
            graph = await _tool(client, "get_graph", investigation_id=cid)
            phone = "Phone:4155550100"  # the phone normalizer keeps digits: the same id in both cases
            assert phone in {n["uid"] for n in graph["nodes"]}
            customers = [n["uid"] for n in graph["nodes"] if n["type"] == "Customer"]
            seen = await _tool(client, "find_entity_cases", uid=phone, investigation_id=cid)
            assert [c["title"] for c in seen["cases"]] == ["Refunds · last month"] and seen["cases"][0]["present"]

            # 3. a role (suggested), a task for itself, a view of the canvas, an image it can look at
            role = await _tool(client, "annotate", investigation_id=cid, kind="role", targets=customers[:1],
                               value={"role": "mule"}, reason="shares the phone")
            assert role["status"] == "suggested"
            await rest.post(f"/api/investigations/{cid}/annotations/{role['id']}/confirm")
            task = await _tool(client, "add_task", investigation_id=cid, title="Pull 90 days of statements",
                               assignee_kind="agent", agent_name="claude", targets=customers[:1])
            assert task["status"] == "suggested" and task["value"]["agent_name"] == "claude"
            bad = await client.call_tool("add_item", {"investigation_id": cid, "kind": "graph", "subkind": "view",
                                                      "content_json": {"filters": {"colour": "red"}}})
            assert bad.is_error and "INVALID_CONTENT" in bad.content[0].text
            view = await _tool(client, "add_item", investigation_id=cid, kind="graph", subkind="view", title="The ring",
                               content_json={"filters": {"types": ["Customer", "Phone"]}, "layout": "force", "groups_closed": []})
            assert view["subkind"] == "view"
            shot = await _tool(client, "upload_file", investigation_id=cid, filename="kyc-photo.png",
                               content_base64=base64.b64encode(PNG).decode(), content_type="image/png")
            assert (shot["kind"], shot["subkind"], shot["latest"]["content_type"]) == ("document", "upload", "image/png")
            assert shot["shown_as"].startswith("an image")  # the agent cannot see the screen: it is told
            image = await client.call_tool("read_item", {"investigation_id": cid, "item_id": shot["id"]})
            assert not image.is_error and [c.type for c in image.content] == ["text", "image"]
            assert image.content[1].mime_type == "image/png" and image.content[1].data
            assert "image content" in json.loads(image.content[0].text)["untrusted_data"]["image"]

            # 4. evidence, a report from the type's template, and the proposed decision
            pinned = await _tool(client, "pin_evidence", investigation_id=cid, item_id=view["id"], label="E1")
            assert pinned["version"] == 1
            listed = await _tool(client, "render_report", investigation_id=cid)
            assert listed["templates"][0] == {"slug": "ring-memo", "title": "Ring memo", "for_this_type": True}
            report = await _tool(client, "render_report", investigation_id=cid, template="ring-memo")
            assert report["status"] == "suggested"
            text = (await _tool(client, "read_item", investigation_id=cid, item_id=report["id"]))["text"]
            assert "Ring memo · Ring · sign-ups" in text and "mule" in text and "Alert ALRT-9" in text
            wrong = await client.call_tool("propose_decision", {"investigation_id": cid, "outcome": "jail", "rationale": "x"})
            assert wrong.is_error and "UNKNOWN_OUTCOME" in wrong.content[0].text
            proposal = await _tool(client, "propose_decision", investigation_id=cid, outcome="escalate", targets=customers[:2],
                                   tasks=[{"action": "block"}], rationale="Two customers share one phone (E1); one is a known mule.")
            assert (proposal["kind"], proposal["status"], proposal["author_kind"]) == ("decision_proposal", "suggested", "agent")
            # The agent cannot record it, nor confirm its own proposal.
            denied = await rest.post(f"/api/investigations/{cid}/decisions", json={"outcome": "escalate", "rationale": "x"},
                                     headers={"Authorization": f"Bearer {token}"})
            assert denied.status_code == 403

        # 5. the person records the proposed decision from the app
        r = await rest.post(f"/api/investigations/{cid}/annotations/{proposal['id']}/confirm")
        assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "PROPOSAL_NEEDS_DECISION"
        r = await rest.post(f"/api/investigations/{cid}/decisions", json={
            "outcome": "escalate", "targets": proposal["targets"], "tasks": proposal["value"]["tasks"],
            "rationale": proposal["value"]["rationale"], "proposal_id": proposal["id"],
        })
        assert r.status_code == 200, r.text
        decided = r.json()
        d = decided["decisions"][0]
        assert decided["status"] == "closed" and d["proposal_id"] == proposal["id"]
        assert d["proposed_by"] == {"author_kind": "agent", "author_email": OWNER}
        notes = (await rest.get(f"/api/investigations/{cid}/annotations", params={"kind": "decision_proposal"})).json()
        assert notes[0]["status"] == "confirmed"
        again = await rest.post(f"/api/investigations/{cid}/decisions", json={"outcome": "monitor", "rationale": "x", "proposal_id": proposal["id"]})
        assert again.status_code == 409  # closed

        # 6. afterwards the agent finds its follow-ups (the decision's task is a person's)
        async with _mcp(app, token) as client:
            await rest.post(f"/api/investigations/{cid}/annotations/{task['id']}/confirm")
            mine = await _tool(client, "list_tasks")
            assert [t["value"]["title"] for t in mine["tasks"]] == ["Pull 90 days of statements"]
            done = await _tool(client, "update_task", investigation_id=cid, task_id=task["id"], state="done", note="3 months pulled")
            assert done["value"]["state"] == "done"


@pytest.mark.asyncio
async def test_upload_file_takes_any_bytes_and_import_file_has_a_real_limit(env, monkeypatch):
    """A PDF, a text file or a CSV arrive as base64 through upload_file: the
    same storage path as the REST upload (sha256, text extraction, journal,
    agent attribution); the size, kind and base64 are checked; a version can
    be added to an existing item; import_file no longer takes unbounded text."""
    from graphlagoon.services import case_items

    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "Uploads"})).json()["id"]
        async with _mcp(app, token) as client:
            notes = await _tool(client, "upload_file", investigation_id=cid, filename="notes.txt",
                                content_base64=base64.b64encode(b"Ana called the mule on Monday").decode())
            assert (notes["kind"], notes["subkind"], notes["author_kind"], notes["title"]) == ("document", "upload", "agent", "notes.txt")
            assert notes["latest"]["content_type"] == "text/plain" and notes["latest"]["size_bytes"] == 29
            assert notes["shown_as"].startswith("text")
            read = await _tool(client, "read_item", investigation_id=cid, item_id=notes["id"])
            assert "mule on Monday" in read["text"]
            csv = await _tool(client, "upload_file", investigation_id=cid, filename="rows.csv", kind="table",
                              content_base64=base64.b64encode(b"a;b\n1;2\n").decode())
            assert (csv["kind"], csv["subkind"], csv["latest"]["content_type"]) == ("table", "csv", "text/csv")
            again = await _tool(client, "upload_file", investigation_id=cid, filename="notes.txt", item_id=notes["id"],
                                content_base64=base64.b64encode(b"Ana called the mule twice").decode())
            assert again["current_version"] == 2
            # The agent chip and the journal: every version names the agent.
            versions = (await rest.get(f"/api/investigations/{cid}/items/{notes['id']}/versions")).json()
            assert [v["author_kind"] for v in versions] == ["agent", "agent"]
            for args, code in (
                ({"filename": "x.bin", "content_base64": "not*base64"}, "INVALID_BODY"),
                ({"filename": "../x.bin", "content_base64": "aGk="}, "INVALID_FILE_NAME"),
                ({"filename": "x.bin", "content_base64": "aGk=", "kind": "graph"}, "INVALID_ITEM"),
            ):
                bad = await client.call_tool("upload_file", {"investigation_id": cid, **args})
                assert bad.is_error and code in bad.content[0].text, bad.content
            monkeypatch.setenv("GRAPH_LAGOON_AGENT_UPLOAD_MAX_BYTES", "8")
            get_settings.cache_clear()
            big = await client.call_tool("upload_file", {"investigation_id": cid, "filename": "big.bin",
                                                         "content_base64": base64.b64encode(b"123456789").decode()})
            assert big.is_error and "FILE_TOO_LARGE" in big.content[0].text
            big = await client.call_tool("upload_file", {"investigation_id": cid, "filename": "big.csv", "text": "a;b\n" * 5})
            assert big.is_error and "FILE_TOO_LARGE" in big.content[0].text
            get_settings.cache_clear()
    assert case_items.check_kind  # the kind check is the service's, not a copy


@pytest.mark.asyncio
async def test_mcp_endpoint_binds_the_token_to_the_proxy_identity_without_middleware(env, monkeypatch):
    """A mounted app without AuthMiddleware: /mcp resolves the token itself and,
    in auth_mode=databricks, still refuses it in someone else's hands."""
    from graphlagoon.services.agent_tokens import create_token
    from graphlagoon.services.identity_verification import StubIdentityVerifier, set_identity_verifier

    monkeypatch.setenv("GRAPH_LAGOON_AUTH_MODE", "databricks")
    monkeypatch.setenv("GRAPH_LAGOON_DATABRICKS_HOST", "dbx.example")
    get_settings.cache_clear()
    set_identity_verifier(StubIdentityVerifier({"tok-owner": OWNER, "tok-other": "other@example.com"}))
    try:
        _, raw = await create_token(OWNER, "claude", 30)
        bare = FastAPI()
        mount_mcp(bare)
        initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
        headers = {"Accept": "application/json, text/event-stream", "X-Graphlagoon-Agent-Token": raw}
        async with mcp_lifespan(bare), httpx.AsyncClient(transport=httpx.ASGITransport(app=bare), base_url="http://test") as http:
            r = await http.post("/mcp", json=initialize, headers={**headers, "Authorization": "Bearer tok-other"})
            assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "AGENT_TOKEN_IDENTITY_MISMATCH"
            r = await http.post("/mcp", json=initialize, headers={**headers, "Authorization": "Bearer tok-owner"})
            assert r.status_code == 200, r.text
            r = await http.post("/mcp", json=initialize, headers=headers)
            assert r.status_code == 200, r.text  # outside any proxy the token alone still works
    finally:
        set_identity_verifier(None)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_an_agent_sets_the_look_of_a_graph_item(env):
    app, exploration = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "Caso"})).json()["id"]
        async with _mcp(app, token) as client:
            ref = await _tool(client, "add_item", investigation_id=cid, kind="graph", subkind="exploration_ref",
                              exploration_id=str(exploration.id))
            look = {"nodeTypeColors": {"Person": "#f00"}, "layout_algorithm": "hierarchical", "focus_node_id": "p1"}
            out = await _tool(client, "update_item", investigation_id=cid, item_id=ref["id"], look=look)
            assert out["state"] == {"look": look}
            assert (await _tool(client, "read_item", investigation_id=cid, item_id=ref["id"]))["state"]["look"] == look
            [listed] = await _tool(client, "list_items", investigation_id=cid, kind="graph")
            assert listed["state"]["look"]["focus_node_id"] == "p1"
            out = await _tool(client, "update_item", investigation_id=cid, item_id=ref["id"], look={})
            assert out["state"] == {"look": None}

            table = await _tool(client, "add_item", investigation_id=cid, kind="table", title="Mules", columns=["account", "n"], rows=[["1", 5]])
            failed = await client.call_tool("update_item", {"investigation_id": cid, "item_id": table["id"], "look": look})
            assert failed.is_error and "Only a graph item has a look" in failed.content[0].text
            failed = await client.call_tool("update_item", {"investigation_id": cid, "item_id": table["id"]})
            assert failed.is_error and "chart, look, mapping or anchor" in failed.content[0].text

            style = {"edgeTypeColors": {"HOLDS": "#888"}, "focus_node_id": "p1"}
            sel = await _tool(client, "add_item", investigation_id=cid, kind="graph", subkind="selection", title="Sel",
                              content_json={"nodes": SNAPSHOT["nodes"], "edges": SNAPSHOT["edges"], "style": style})
            assert sel["subkind"] == "selection"
            failed = await client.call_tool("add_item", {"investigation_id": cid, "kind": "graph", "subkind": "selection",
                                                         "content_json": {"nodes": SNAPSHOT["nodes"], "style": "red"}})
            assert failed.is_error and "INVALID_CONTENT" in failed.content[0].text
        part = (await rest.get(f"/api/investigations/{cid}/items/{sel['id']}/snapshot")).json()
        assert part["look"] == style


@pytest.mark.asyncio
async def test_an_agent_lists_and_runs_the_table_actions_people_configured(env):
    """The right-click table actions of an entity's context are tools for the
    agent: listed with the value each parameter takes for that entity, run with
    the source node id (not the unified one), and kept as a case table on save."""
    app, exploration = env
    store = InMemoryStore.get_instance()
    context = store.get_graph_context(exploration.graph_context_id)
    template = store.create_query_template(
        context.id, OWNER, "Transactions", "sql",
        "SELECT * FROM tx WHERE account = '$account' AND at >= date_sub(current_date(), $days)",
        parameters=[{"id": "account", "label": "Account"}, {"id": "days", "label": "Days", "default": "30"}],
    )
    context.context_menu_actions = [{
        "id": "tx", "label": "Transactions", "enabled": True, "kind": "run-query-template",
        "templateId": str(template.id), "resultMode": "table", "paramBindings": {"account": "{node_id}"},
        "match": {"target": "node", "nodeTypes": ["Account"]},
    }]
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
        await rest.post(f"/api/investigations/{cid}/items", json={
            "kind": "graph", "subkind": "exploration_ref", "exploration_id": str(exploration.id)})
        account = f"c1@{context.id}"
        async with _mcp(app, token) as client:
            listed = (await _tool(client, "list_entity_actions", investigation_id=cid, uid=account))["actions"]
            assert [a["action_id"] for a in listed] == ["tx"] and listed[0]["missing"] == {}
            assert listed[0]["parameters"][0]["value"] == "c1"
            out = await _tool(client, "run_entity_action", investigation_id=cid, uid=account, action_id="tx",
                              parameters={"days": "90"}, save=True)
            assert out["status"] == "succeeded" and out["row_count"] == 2 and out["item_id"]
            item = (await rest.get(f"/api/investigations/{cid}/items/{out['item_id']}")).json()
            assert item["kind"] == "table" and item["provenance"]["params"] == {"account": "c1", "days": "90"}
            bad = await client.call_tool("run_entity_action", {"investigation_id": cid, "uid": account, "action_id": "nope"})
            assert bad.is_error and "MENU_ACTION_NOT_FOUND" in bad.content[0].text


@pytest.mark.asyncio
async def test_an_agent_lists_and_runs_a_table_from_a_registered_provider(env):
    """A run-table-provider action is listed with what its provider returns and
    its typed parameters, and runs like any other table action."""
    from graphlagoon.services.table_providers import (
        ParamSpec, TableProvider, TableProviderResult, clear_table_provider_registry, register_table_provider,
    )

    app, exploration = env
    store = InMemoryStore.get_instance()
    context = store.get_graph_context(exploration.graph_context_id)
    seen = []

    async def run(request):
        seen.append(request)
        return TableProviderResult(columns=["at", "amount"], rows=[["2026-11-01", 10], ["2026-11-02", 20]])

    clear_table_provider_registry()
    register_table_provider(TableProvider(
        name="tx-history", run=run, label="Transactions (API)", description="Transactions of one account",
        params=[ParamSpec("account", required=True), ParamSpec("days", type="int", default=90, max=365)]))
    context.enrichment_tables = [
        {"name": "tx_history", "label": "Transactions (ledger)", "description": "What the context says it is",
         "table_provider": {"name": "tx-history", "runtime_params": ["account", "days"]}},
        {"name": "gone", "label": "Gone", "table_provider": {"name": "removed"}},
    ]
    context.context_menu_actions = [
        {"id": "api", "label": "Transactions", "enabled": True, "kind": "run-table-provider", "source": "tx_history",
         "paramBindings": {"account": "{node_id}"}, "match": {"target": "node", "nodeTypes": ["Account"]}},
        # Its provider is not registered here; and one whose source the context never declared.
        {"id": "gone", "label": "Gone", "enabled": True, "kind": "run-table-provider", "source": "gone",
         "match": {"target": "node"}},
        {"id": "undeclared", "label": "Undeclared", "enabled": True, "kind": "run-table-provider", "source": "nope",
         "match": {"target": "node"}},
    ]
    try:
        async with mcp_lifespan(app), _rest(app) as rest:
            token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
            cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
            await rest.post(f"/api/investigations/{cid}/items", json={
                "kind": "graph", "subkind": "exploration_ref", "exploration_id": str(exploration.id)})
            account = f"c1@{context.id}"
            async with _mcp(app, token) as client:
                listed = (await _tool(client, "list_entity_actions", investigation_id=cid, uid=account))["actions"]
                # One whose provider is not registered here, or whose source is not declared, offers nothing.
                assert [a["action_id"] for a in listed] == ["api"]
                assert (listed[0]["source"], listed[0]["provider"], listed[0]["table_source"]) == (
                    "provider", "tx-history", "tx_history")
                assert listed[0]["description"] == "What the context says it is" and listed[0]["missing"] == {}
                out = await _tool(client, "run_entity_action", investigation_id=cid, uid=account, action_id="api",
                                  parameters={"days": "30"}, save=True)
                assert out["status"] == "succeeded" and out["rows"] == [["2026-11-01", "10"], ["2026-11-02", "20"]]
                assert seen[-1].params == {"account": "c1", "days": 30} and seen[-1].user_token is None
                item = (await rest.get(f"/api/investigations/{cid}/items/{out['item_id']}")).json()
                assert item["provenance"]["params"] == {"account": "c1", "days": "30"}
                out = await _tool(client, "run_entity_action", investigation_id=cid, uid=account, action_id="api",
                                  parameters={"days": "9999"})
                assert out["status"] == "needs_parameters" and "maximum" in out["problems"]["days"]
    finally:
        clear_table_provider_registry()


@pytest.mark.asyncio
async def test_an_agent_runs_a_canvas_neighborhood_table_but_not_a_program(env):
    """A show-table action walks the case graph itself (the same rows the
    browser computes); a JavaScript program is listed for reference only."""
    app, exploration = env
    store = InMemoryStore.get_instance()
    context = store.get_graph_context(exploration.graph_context_id)
    context.context_menu_actions = [
        {"id": "holders", "label": "Holders", "enabled": True, "kind": "show-table",
         "match": {"target": "node", "nodeTypes": ["Account"]},
         "source": {"type": "neighborhood", "hops": 1, "direction": "any", "list": "nodes", "columns": ["name"]}},
        {"id": "js", "label": "Program", "enabled": True, "kind": "show-table", "match": {"target": "node"},
         "source": {"type": "program", "code": "return hops(item.node_id, 2)"}},
    ]
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "x"})).json()["id"]
        await rest.post(f"/api/investigations/{cid}/items", json={
            "kind": "graph", "subkind": "exploration_ref", "exploration_id": str(exploration.id)})
        account = f"c1@{context.id}"
        async with _mcp(app, token) as client:
            listed = {a["action_id"]: a for a in (await _tool(client, "list_entity_actions", investigation_id=cid, uid=account))["actions"]}
            assert listed["holders"]["source"] == "canvas" and listed["holders"]["runs_in"] == "server"
            assert listed["js"]["runs_in"] == "browser" and "hops(" in listed["js"]["code"]
            out = await _tool(client, "run_entity_action", investigation_id=cid, uid=account, action_id="holders",
                              parameters={"hops": "2"}, save=True)
            assert out["status"] == "succeeded" and out["columns"] == ["node_id", "node_type", "hop", "name"]
            assert [r[1:] for r in out["rows"]] == [["Person", "1", "Ana"]]
            item = (await rest.get(f"/api/investigations/{cid}/items/{out['item_id']}")).json()
            assert item["provenance"]["tool"] == "canvas_table" and item["provenance"]["spec"]["hops"] == 2
            refused = await client.call_tool("run_entity_action", {"investigation_id": cid, "uid": account, "action_id": "js"})
            assert refused.is_error and "BROWSER_ONLY" in refused.content[0].text


@pytest.mark.asyncio
async def test_a_new_version_keeps_its_mapping_and_material_is_anchored_on_entities(env):
    """03-plano F0.2/F0.5: a mapping given with a new version is applied, not
    dropped in silence; an uploaded page can be tied to entities and get_entity
    lists it."""
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        cid = (await rest.post("/api/investigations", json={"title": "Caso"})).json()["id"]
        async with _mcp(app, token) as client:
            csv = "customer;phone\nC1;415 555 0100\n"
            table = await _tool(client, "upload_file", investigation_id=cid, filename="s.csv", text=csv,
                                mapping={"as": "graph", "spec": SIGNUPS})
            renamed = {**SIGNUPS, "edges": [{**SIGNUPS["edges"][0], "type": "CALLS_FROM"}]}
            out = await _tool(client, "add_item", investigation_id=cid, kind="table", subkind="csv", item_id=table["id"],
                              text=csv + "C2;415 555 0199\n", mapping={"as": "graph", "spec": renamed})
            assert out["mapping"]["spec"]["edges"][0]["type"] == "CALLS_FROM"
            graph = await _tool(client, "get_graph", investigation_id=cid)
            assert {e["type"] for e in graph["edges"]} == {"CALLS_FROM"}

            phone = "Phone:4155550100"
            page = base64.b64encode(b"<html><body><h1>Timeline</h1></body></html>").decode()
            up = await _tool(client, "upload_file", investigation_id=cid, filename="timeline.html", content_base64=page,
                             anchor={"entity_ids": [phone]})
            assert up["anchor"] == {"entity_ids": [phone]}
            entity = await _tool(client, "get_entity", investigation_id=cid, uid=phone)
            assert [m["id"] for m in entity["material"]] == [up["id"]]
            # anchoring an existing item works through update_item too
            await _tool(client, "update_item", investigation_id=cid, item_id=table["id"], anchor={"entity_ids": [phone]})
            entity = await _tool(client, "get_entity", investigation_id=cid, uid=phone)
            assert {m["id"] for m in entity["material"]} == {up["id"], table["id"]}


@pytest.mark.asyncio
async def test_an_agent_is_told_who_it_is_what_it_built_and_what_it_got_wrong(env):
    """03-plano phase 1: whoami; a mapping's result says what it built and whether
    the edges are dated; results come in pages with the whole in counts; a wrong
    argument name answers with the right ones."""
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        async with _mcp(app, token) as client:
            me = await _tool(client, "whoami")
            assert me["acting_for"] == OWNER and me["agent"] == {"name": "claude", "scope": "user", "investigation_ids": []}
            assert me["permissions"]["investigation.create"] is True
            assert any("four eyes" in line for line in me["people_only"]) and "contexts" in me["people_do"]
            assert (await rest.get("/api/org/agent-profile")).json()["agent"] is None  # a person asks the same route

            case = await _tool(client, "create_case", title="Access log")
            cid = case["id"]
            assert "can_manage" not in await _tool(client, "get_case", investigation_id=cid)
            listed = await _tool(client, "list_cases")
            assert listed["limit"] == 20 and "can_manage" not in listed["items"][0]

            wrong = await client.call_tool("get_case", {"case_id": cid})
            assert wrong.is_error and "UNKNOWN_ARGUMENT" in wrong.content[0].text and "investigation_id" in wrong.content[0].text
            bad = await client.call_tool("get_case", {"investigation_id": "nope"})
            assert bad.is_error and bad.content[0].text.count("\n") == 0 and "INVALID_ARGUMENT: get_case: investigation_id" in bad.content[0].text

            spec = {
                "version": 1, "name": "Access",
                "inputs": {"t": {"match": "*.csv", "delimiter": ",", "header": True}},
                "nodes": [{"key": "user", "type": "User", "from": "t", "id": "t.user"},
                          {"key": "ip", "type": "IP", "from": "t", "id": "t.ip"}],
                "edges": [{"from": "t", "type": "LOGGED_FROM", "endpoints": {"self": "user", "other": "ip"},
                           "props": {"at": "t.at", "bytes": "t.bytes"}}],
                "edge_semantics": {"time_prop": "at", "amount_prop": "bytes"},
            }
            rows = "user,ip,at,bytes\n" + "".join(f"u{i % 3},10.0.0.{i % 2},2026-11-25T02:{i:02d}:00Z,{i}\n" for i in range(6))
            imported = await _tool(client, "upload_file", investigation_id=cid, filename="access.csv", text=rows,
                                   mapping={"as": "graph", "spec": spec})
            assert imported["graph"] == {"nodes": {"User": 3, "IP": 2}, "edges": {"LOGGED_FROM": 6}, "edges_with_time": 6}

            again = await _tool(client, "upload_file", investigation_id=cid, filename="access.csv", text=rows,
                                mapping={"as": "graph", "spec": spec})
            assert again["already_in_case"] and again["id"] == imported["id"]  # a retry adds nothing
            u0 = next(n["uid"] for n in (await _tool(client, "get_graph", investigation_id=cid, q="u0"))["nodes"])
            user = await _tool(client, "get_entity", investigation_id=cid, uid=u0, edge_limit=1)
            assert len(user["edges"]) == 1 and user["edge_total"] == 2 and user["edge_counts"] == {"LOGGED_FROM": 2}
            graph = await _tool(client, "get_graph", investigation_id=cid, edge_limit=2)
            assert graph["counts"] == {"nodes": {"User": 3, "IP": 2}, "edges": {"LOGGED_FROM": 6}}
            assert (len(graph["edges"]), graph["edge_total"], graph["total"]) == (2, 6, 5)
            rest_of = await _tool(client, "get_graph", investigation_id=cid, edge_offset=2)
            assert len(rest_of["edges"]) == 4
            found = await _tool(client, "get_graph", investigation_id=cid, q="10.0.0.1")
            assert [n["uid"] for n in found["nodes"]] == [n["uid"] for n in graph["nodes"] if "10.0.0.1" in n["uid"]] and found["total"] == 1

            contexts = await _tool(client, "list_contexts", limit=1)
            assert (len(contexts["contexts"]), contexts["total"], contexts["limit"]) == (1, 1, 1)


@pytest.mark.asyncio
async def test_an_agent_decides_only_where_the_type_allows_and_the_decision_says_so(env):
    """A3: an agent may record a decision when the case type lets agents decide; the
    decision is the agent's for the person (decided_by_agent, in the hash), and four
    eyes still wait for a person who is neither the agent nor the person it acts for."""
    from graphlagoon.services import case_types

    app, _ = env
    await case_types.put_case_type("alert_triage", {
        "label": "Alert triage", "agents_decide": True,
        "outcomes": [{"id": "false_positive", "label": "False positive", "closes_case": True},
                     {"id": "escalate", "label": "Escalate", "closes_case": True, "requires_review": True}],
    })
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "triage-bot"})).json()["token"]
        plain = (await rest.post("/api/investigations", json={"title": "General"})).json()["id"]
        typed = (await rest.post("/api/investigations", json={"title": "Alert 1", "case_type": "alert_triage"})).json()["id"]
        escalated = (await rest.post("/api/investigations", json={"title": "Alert 2", "case_type": "alert_triage"})).json()["id"]
        async with _mcp(app, token) as client:
            refused = await client.call_tool("decide_case", {"investigation_id": plain, "rationale": "x", "outcome_label": "Done", "closes_case": True})
            assert refused.is_error and "AGENT_CANNOT_DECIDE" in refused.content[0].text and "propose_decision" in refused.content[0].text
            assert (await _tool(client, "get_case", investigation_id=typed))["case_type"]["agents_decide"] is True
            out = await _tool(client, "decide_case", investigation_id=typed, outcome="false_positive", rationale="Known test card")
            d = out["decision"]
            assert out["status"] == "closed" and d["decided_by"] == OWNER and d["decided_by_agent"]["name"] == "triage-bot"
            pending = await _tool(client, "decide_case", investigation_id=escalated, outcome="escalate", rationale="Mule pattern")
            assert pending["status"] != "closed" and pending["decision"]["review"] == "pending"
        # A person sees who decided, also over REST; the person the agent acts for cannot be the second pair of eyes.
        seen = (await rest.get(f"/api/investigations/{typed}")).json()["decisions"][0]
        assert seen["decided_by_agent"]["name"] == "triage-bot"
        own = await rest.post(f"/api/investigations/{escalated}/decisions/{pending['decision']['id']}/review", json={"approve": True})
        assert own.status_code in (403, 422), own.text


@pytest.mark.asyncio
async def test_two_agents_work_one_case_and_disagree(env):
    """The plan's story: one makes, the other disagrees, the source moves on, the
    first redoes it, and each finds out through my_inbox."""
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        tokens = [(await rest.post("/api/agent-tokens", json={"name": n})).json()["token"] for n in ("tracer", "reviewer")]
        async with _mcp(app, tokens[0]) as tracer, _mcp(app, tokens[1]) as reviewer:
            cid = (await _tool(tracer, "create_case", title="Pass-through"))["id"]
            source = await _tool(reviewer, "add_item", investigation_id=cid, kind="document", title="Statement", text="v1")
            trace = await _tool(tracer, "add_item", investigation_id=cid, kind="document", title="Trace", text="84%",
                                based_on=[{"item_id": source["id"]}])
            await _tool(reviewer, "post_message", investigation_id=cid, target=trace["id"], stance="disagree",
                        item_version=1, text="the refund is missing")
            await _tool(reviewer, "add_item", investigation_id=cid, kind="document", item_id=source["id"], text="v2")
            inbox = await _tool(tracer, "my_inbox")
            assert [e["type"] for e in inbox["for_you"]] == ["disagreement", "outdated"]
            blind = await reviewer.call_tool("add_item", {"investigation_id": cid, "kind": "document", "item_id": trace["id"], "text": "mine"})
            assert blind.is_error and "EXPECTED_VERSION_REQUIRED" in blind.content[0].text
            await _tool(tracer, "add_item", investigation_id=cid, kind="document", item_id=trace["id"], text="81%",
                        based_on=[{"item_id": source["id"]}])
            assert (await _tool(tracer, "my_inbox"))["for_you"] == []
            await _tool(reviewer, "post_message", investigation_id=cid, target=trace["id"], stance="agree", item_version=2, text="yes")
            read = await _tool(tracer, "read_item", investigation_id=cid, item_id=trace["id"])
            assert [(p["agent_name"], p["stance"]) for p in read["history"]["positions"]] == [("reviewer", "agree")]
            asked = await _tool(tracer, "post_message", investigation_id=cid, text="Same owner?", to="reviewer")
            assert (await _tool(reviewer, "my_inbox"))["for_you"][0]["text"] == "Same owner?"
            await _tool(tracer, "post_message", investigation_id=cid, reply_to=asked["id"], resolve=True)
            assert (await _tool(tracer, "get_case", investigation_id=cid))["open_threads"] == 0  # agreeing leaves nothing open
            threads = await _tool(reviewer, "list_messages", investigation_id=cid, target=trace["id"])
            assert {t["messages"][0]["stance"] for t in threads["threads"]} == {"agree", "disagree"}
            later = (datetime.now().astimezone() + timedelta(minutes=5)).astimezone(timezone.utc)
            assert (await _tool(tracer, "list_messages", investigation_id=cid, since=later.isoformat()))["threads"] == []
            soon = (datetime.now().astimezone() - timedelta(minutes=5)).astimezone(timezone.utc)
            assert (await _tool(tracer, "list_messages", investigation_id=cid, since=soon.isoformat()))["threads"]
            changes = await _tool(tracer, "changes_since", investigation_id=cid)
            assert "message.posted" in {e["kind"] for e in changes["events"]}


@pytest.mark.asyncio
async def test_several_agents_on_one_connection_tell_themselves_apart(env):
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "Claude Code"})).json()["token"]
        async with _mcp(app, token) as client:
            tools = {t.name: t.input_schema for t in (await client.list_tools()).tools}
            assert "as_agent" in tools["add_item"]["properties"] and "as_agent" in tools["my_inbox"]["properties"]
            assert "as_agent" not in tools["get_graph"]["properties"] and "as_agent" not in tools["add_item"].get("required", [])
            cid = (await _tool(client, "create_case", title="Shared", as_agent="extractor"))["id"]
            await _tool(client, "get_graph", investigation_id=cid, as_agent="extractor")  # taken everywhere
            args = {"investigation_id": cid, "kind": "document"}
            item = await _tool(client, "add_item", **args, title="Trace", text="v1", as_agent="extractor")
            assert item["agent_name"] == "Claude Code / extractor"

            async def fails(tool, **a):
                r = await client.call_tool(tool, a)
                return r.is_error and r.content[0].text

            # One does not write over the other unseen, though the token is the same; nor does the bare connection.
            for who in ({"as_agent": "reviewer"}, {}):
                assert "EXPECTED_VERSION_REQUIRED" in await fails("add_item", **args, item_id=item["id"], text="x", **who)
            await _tool(client, "add_item", **args, item_id=item["id"], text="v2", as_agent="extractor")

            task = (await rest.post(f"/api/investigations/{cid}/annotations", json={
                "kind": "task", "value": {"title": "Redo", "assignee_kind": "agent"}})).json()["id"]
            await _tool(client, "claim_task", investigation_id=cid, task_id=task, as_agent="extractor")
            assert "TASK_CLAIMED" in await fails("claim_task", investigation_id=cid, task_id=task, as_agent="reviewer")

            # Addressed by the nickname alone; only that one sees it, and the bare connection as a safety net.
            await _tool(client, "add_item", investigation_id=cid, kind="note", text="reading", as_agent="reviewer")
            asked = await _tool(client, "post_message", investigation_id=cid, text="Same owner?", to="reviewer", as_agent="extractor")
            inbox = lambda **who: _tool(client, "my_inbox", **who)  # noqa: E731
            texts = lambda found: [e["text"] for e in found["for_you"] if e["type"] in ("question", "answer")]  # noqa: E731
            assert texts(await inbox(as_agent="tracer")) == []
            assert texts(await inbox()) == ["Same owner?"] == texts(await inbox(as_agent="reviewer"))
            answered = await _tool(client, "post_message", investigation_id=cid, text="No", reply_to=asked["id"], as_agent="reviewer")
            assert answered["waiting_for"]["who"] == "Claude Code / extractor"
            assert texts(await inbox(as_agent="extractor")) == ["No"] and texts(await inbox(as_agent="reviewer")) == []
            assert "THREAD_NOT_YOURS" in await fails("post_message", investigation_id=cid, reply_to=asked["id"], resolve=True, as_agent="reviewer")
            await _tool(client, "post_message", investigation_id=cid, reply_to=asked["id"], resolve=True, as_agent="extractor")

            for bad in ("a / b", "x" * 41, "<b>", 7):
                assert "INVALID_ARGUMENT" in await fails("whoami", as_agent=bad)
            page = (await rest.get(f"/api/investigations/{cid}/collaboration")).json()
            assert {a["name"] for a in page["agents"]} == {"Claude Code / extractor", "Claude Code / reviewer"}
