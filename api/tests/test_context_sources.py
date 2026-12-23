"""Finding a source by what it answers, asking it without reading the whole context,
trying one before it is added, how its last question went, and looking at a graph before
the context exists (docs/dev/plans/contexts-and-sources)."""

from datetime import datetime, timedelta, timezone

from types import SimpleNamespace as NS

import pytest

pytest.importorskip("mcp")

from tests.test_mcp_contexts import OWNER, STRANGER, _error, _token, env  # noqa: E402,F401
from tests.test_mcp_server import _mcp, _rest, _tool  # noqa: E402
from graphlagoon.db.memory_store import InMemoryStore  # noqa: E402
from graphlagoon.mcp.server import mcp_lifespan  # noqa: E402
from graphlagoon.services import context_catalog, context_preview, source_status  # noqa: E402
from graphlagoon.services.source_status import Origin  # noqa: E402
from graphlagoon.services.table_providers import (  # noqa: E402
    ParamSpec, TableProvider, TableProviderError, TableProviderResult, register_table_provider, validate_provider,
)


@pytest.fixture
def declines(env):  # noqa: F811
    """A source fed by a topic, added to the "Other" context, whose text says nothing about it."""
    app, context, other, *_ = env
    said = {"until": datetime.now(timezone.utc) - timedelta(minutes=5), "down": False}

    async def run(request):
        if said["down"]:
            raise TableProviderError("secret: account 4471 is locked")
        return TableProviderResult(columns=["at", "reason"], rows=[["today", f"no funds {request.params['party']}"]],
                                   data_until=said["until"])

    register_table_provider(TableProvider(
        name="declines", run=run, label="Recusas do cartão", description="The last declined payments of one party",
        params=[ParamSpec("party", required=True, description="Party id"), ParamSpec("days", type="int", default=30),
                ParamSpec("region", default="BR")],
        columns=("at", "reason"), about="party",
        origin=Origin("topic", "topic card.declines.v1, through a table", max_age_minutes=60)))
    entry = {"name": "card_declines", "label": "Card declines",
             "table_provider": {"name": "declines", "params": {}, "runtime_params": ["party", "days"]}}
    other.enrichment_tables = [entry]
    return app, context, other, entry, said


@pytest.mark.asyncio
async def test_an_agent_finds_a_source_by_what_it_answers_and_asks_it_at_once(declines):
    app, context, other, _, said = declines
    async with mcp_lifespan(app), _rest(app) as rest:
        async with _mcp(app, await _token(rest)) as client:
            for q in ("declined payment", "PAYMENTS declined", "card.declines.v1", "reason", "recusas cartao"):
                out = await _tool(client, "list_contexts", q=q)
                assert [c["title"] for c in out["contexts"]] == ["Other"] and "partial" not in out, q
            hit = out["contexts"][0]["matched_sources"][0]
            assert hit["answers"] == "The last declined payments of one party" and hit["returns"] == ["at", "reason"]
            assert hit["origin"].startswith("topic card.declines.v1") and hit["state"] == "not_asked"
            # What the context fixed (region) is not offered; the default of the rest is there.
            assert hit["ask_with"] == {"tool": "query_source", "args": {
                "context_id": str(other.id), "name": "card_declines", "params": {"party": "<node id>", "days": 30}}}
            args = {**hit["ask_with"]["args"], "params": {**hit["ask_with"]["args"]["params"], "party": "4471"}}
            rows = await _tool(client, "query_source", **args)
            assert rows["rows"] == [["today", "no funds 4471"]] and rows["data_until"] == said["until"].isoformat(timespec="seconds")
            assert rows["late"] is False
            said["until"] = datetime.now(timezone.utc) - timedelta(hours=3)
            assert (await _tool(client, "query_source", **args))["late"] is True
            moved = await _tool(client, "query_source", context_id=str(context.id), name="tx_history", params={"account": "1"})
            assert moved["units"] == {"amount": "BRL"} and "late" not in moved
            # The id alone is enough: the provider said which parameter takes it.
            out = await _tool(client, "query_source", context_id=str(other.id), name="card_declines", ids=["9"])
            assert out["rows"] == [["today", "no funds 9"]]
            # Words over a context and its source together, and the most words when none has them all.
            out = await _tool(client, "list_contexts", q="pix transactions amount")
            assert [c["title"] for c in out["contexts"]] == ["Pix"]
            assert out["contexts"][0]["matched_sources"][0]["name"] == "tx_history"
            out = await _tool(client, "list_contexts", q="declined payments yesterday")
            assert out["partial"] is True and out["contexts"][0]["title"] == "Other"
            assert (await _tool(client, "list_contexts", q="weather forecast lisbon"))["total"] == 0
            every = (await _tool(client, "list_contexts"))["contexts"]
            assert len(every) == 2 and all("matched_sources" not in c for c in every)
            # Before writing a context: what may be added, whether or not a context has it.
            known = (await _tool(client, "describe_config", kind="context"))["registered_sources"]
            assert {(k["name"], k["entry_field"]) for k in known} == {
                ("ledger", "table_provider"), ("declines", "table_provider"), ("kyc", "provider"), ("weight", "provider")}


@pytest.mark.asyncio
async def test_the_search_stays_inside_what_the_caller_reads(declines):
    app, context, other, entry, _ = declines
    foreign = next(c for c in InMemoryStore.get_instance().graph_contexts.values() if c.title == "Foreign")
    foreign.enrichment_tables = [entry]
    async with mcp_lifespan(app), _rest(app) as rest:
        found = (await rest.get("/api/graph-contexts/search", params={"q": "declines"})).json()
        assert [c["title"] for c in found["contexts"]] == ["Other"]
        found = await rest.get("/api/graph-contexts/search", params={"q": "declines"}, headers={"X-Forwarded-Email": STRANGER})
        assert [c["title"] for c in found.json()["contexts"]] == ["Foreign"]
        found = await rest.get("/api/graph-contexts/search", params={"q": "declines", "context_id": str(context.id)})
        assert found.json() == {"contexts": [], "total": 0, "partial": False}


@pytest.mark.asyncio
async def test_a_source_says_how_its_last_question_went(declines):
    app, context, other, _, said = declines
    async with mcp_lifespan(app), _rest(app) as rest:
        async def state():
            return (await rest.get(f"/api/graph-contexts/{other.id}/catalog")).json()["sources"][0]

        async def ask():
            return await rest.post(f"/api/graph-contexts/{other.id}/sources/try",
                                   json={"source": "card_declines", "target": {"id": "4471"}})

        assert (await state())["state"] == "not_asked"
        assert (await ask()).json()["status"] == "succeeded"
        assert ((await state())["state"], (await state())["last_failure"]) == ("answered", None)
        said["until"] = datetime.now(timezone.utc) - timedelta(hours=3)
        await ask()
        assert (await state())["state"] == "late"
        said["down"] = True
        r = (await ask()).json()
        assert r["status"] == "failed" and "4471" in r["error"]["message"]
        told = await state()
        # Whoever asked read the message; the others learn that it failed, not about whom.
        assert told["state"] == "last_failed" and told["last_failure"] == "TABLE_PROVIDER_FAILED" and "locked" not in str(told)

        # The admin sees it across contexts, and what is asked for but gone.
        context.enrichment_tables = [*context.enrichment_tables, {
            "name": "old", "label": "Old", "table_provider": {"name": "ledger-v1", "params": {}, "runtime_params": []}}]
        import os

        os.environ["GRAPH_LAGOON_SUPERUSER_EMAILS"] = OWNER
        from graphlagoon.config import get_settings

        get_settings.cache_clear()
        try:
            out = await context_catalog.server_sources()
        finally:
            del os.environ["GRAPH_LAGOON_SUPERUSER_EMAILS"]
            get_settings.cache_clear()
        by = {s["name"]: s for s in out["sources"]}
        assert by["declines"]["state"] == "last_failed" and [u["context"] for u in by["declines"]["used_by"]] == ["Other"]
        assert by["ledger"]["state"] == "not_asked" and out["missing"][0]["name"] == "ledger-v1"
        assert out["missing"][0]["used_by"][0]["state"] == "not_registered"


@pytest.mark.asyncio
async def test_a_source_is_tried_before_it_is_added_with_the_checks_of_saving(declines, monkeypatch):
    app, context, other, entry, _ = declines
    url = f"/api/graph-contexts/{context.id}/sources/try"
    async with mcp_lifespan(app), _rest(app) as rest:
        r = await rest.post(url, json={"source": entry, "target": {"id": "7"}, "parameters": {"days": "5"}})
        assert r.status_code == 200, r.text
        assert r.json()["rows"] == [["today", "no funds 7"]] and r.json()["data_until"]
        # Nothing kept: not the entry, not a status for it.
        assert "card_declines" not in [t["name"] for t in context.enrichment_tables]
        assert not InMemoryStore.get_instance().source_status
        assert (await rest.post(url, json={"source": entry})).json()["problems"] == {"party": "needs a value"}
        r = await rest.post(url, json={"source": {**entry, "table_provider": {"name": "nope"}}})
        assert r.status_code == 400 and "nope" in r.text
        r = await rest.post(url, json={"source": {"name": "x", "label": "X", "table": "main.hr.salaries",
                                                  "key_column": "id", "match_node_types": ["Conta"], "columns": ["pay"]}})
        assert r.status_code == 403 and "ENRICHMENT_SCOPE_DENIED" in r.text
        # The other kinds: values for one node, rows of a lookup.
        r = await rest.post(url, json={"source": "kyc", "target": {"id": "1"}})
        assert (r.json()["columns"], r.json()["rows"]) == (["kyc_tier"], [["tier-1"]])
        r = await rest.post(url, json={"source": "devices", "target": {"id": "1"}})
        assert r.json()["columns"] == ["device_id", "ip"] and len(r.json()["rows"]) == 2
        assert "target" in (await rest.post(url, json={"source": "kyc"})).json()["problems"]
        assert (await rest.post(url, json={"source": "gone"})).status_code == 404
        r = await rest.post(url, json={"source": entry}, headers={"X-Forwarded-Email": STRANGER})
        assert r.status_code in (403, 404)

        # A reader asks what the context has; a new entry is the author's.
        from graphlagoon.db.memory_store import get_memory_store

        get_memory_store().share_graph_context(context.id, "reader@example.com", "read")
        reader = {"X-Forwarded-Email": "reader@example.com"}
        assert (await rest.post(url, json={"source": "kyc", "target": {"id": "1"}}, headers=reader)).status_code == 200
        assert (await rest.post(url, json={"source": entry, "target": {"id": "1"}}, headers=reader)).status_code == 403


@pytest.mark.asyncio
async def test_a_try_asks_as_the_source_is_set(declines):
    """A value the context fixed is not overwritten by the item, a provider for edges is asked
    about an edge, and an entry that is both a lookup and a query is asked for either."""
    app, context, other, entry, _ = declines
    url = f"/api/graph-contexts/{context.id}/sources/try"
    fixed = {**entry, "table_provider": {"name": "declines", "params": {"party": "42"}, "runtime_params": ["days"]}}
    both = {"name": "both", "label": "Both", "table": "main.graphs.devices", "key_column": "account_id",
            "match_node_types": ["Conta"], "columns": ["ip"],
            "query": {"sql": "SELECT edge_id, 1 AS x FROM graph_edges", "target": "edges"}}
    async with mcp_lifespan(app), _rest(app) as rest:
        r = (await rest.post(url, json={"source": fixed, "target": {"id": "7"}})).json()
        assert r["rows"] == [["today", "no funds 42"]]
        assert (await rest.post(url, json={"source": both, "target": {"id": "1"}})).json()["columns"] == ["ip"]
        r = (await rest.post(url, json={"source": both, "target": {"id": "1"}, "how": "run"})).json()
        assert "two ends" in r["problems"]["target"]
        assert (await rest.post(url, json={"source": "kyc", "how": "table"})).status_code == 400


def test_the_ready_call_names_what_an_enrichment_provider_needs(declines):
    _, context, *_ = declines
    from graphlagoon.services.enrichment_providers import EnrichmentProvider, register_enrichment_provider

    async def enrich(request): ...

    register_enrichment_provider(EnrichmentProvider(name="tiers", enrich=enrich, params=[
        ParamSpec("scheme", required=True, description="Which scale"), ParamSpec("fixed", default="x")]))
    context.enrichment_tables = [{"name": "tiers", "label": "Tiers", "provider": {
        "name": "tiers", "target": "nodes", "runtime_params": ["scheme"]}}]
    assert context_catalog.sources(context)[0]["ask_with"]["args"] == {
        "context_id": str(context.id), "name": "tiers", "ids": ["<node id>"], "params": {"scheme": "<Which scale>"}}


@pytest.mark.asyncio
async def test_a_new_provider_under_an_old_name_starts_with_no_past(declines):
    _, context, *_ = declines
    until = datetime.now(timezone.utc)
    await source_status.record(context, "s", "old", data_until=until, duration_ms=5)
    await source_status.record(context, "s", "new", error="X")
    row = (await source_status.statuses([context.id]))[context.id]["s"]
    assert row["provider"] == "new" and not row.get("last_ok_at") and not row.get("data_until")
    assert source_status.describe(row, "new", True, None)["state"] == "last_failed"
    assert source_status.describe(row, "old", True, None)["state"] == "not_asked"


def test_a_provider_says_where_it_reads_from_without_giving_the_address():
    async def run(request): ...

    base = dict(name="x", run=run, params=[ParamSpec("id")])
    validate_provider(TableProvider(**base, about="id", origin=Origin("api", "Ledger API")))
    for bad in ({"about": "nope"}, {"origin": "Ledger"}, {"origin": Origin("ftp", "x")}, {"origin": Origin("api", " ")},
                {"origin": Origin("api", "https://ledger.internal")}, {"origin": Origin("topic", "t", max_age_minutes=0)}):
        with pytest.raises(ValueError):
            validate_provider(TableProvider(**base, **bad))


class _Tables:
    """A warehouse with two tables, which answers the sample and the ids that are nodes."""

    def __init__(self, edges, nodes, key):
        self.tables, self.key, self.seen = {"main.pay.transfers": edges, "main.pay.parties": nodes}, key, []

    async def execute_statement(self, statement, parameters=None, **_):
        self.seen.append(statement)
        if parameters:
            import json

            wanted = set(json.loads(parameters[0]["value"]))
            nodes = self.tables["main.pay.parties"]
            columns = ["id", "name", "type"]
            rows = [[str(n[self.key]), n.get("full_name"), n.get("party_kind")] for n in nodes if str(n[self.key]) in wanted]
        else:
            table = next((t for t in self.tables if t.split(".")[-1] in statement), None)
            if table is None:
                return NS(status=NS(state="FAILED", error=None), manifest=None, result=None)
            data = self.tables[table]
            columns = list(data[0]) if data else ["payer_id", "payee_id"]
            rows = [[None if v is None else str(v) for v in r.values()] for r in data]
        return NS(status=NS(state="SUCCEEDED", error=None), result=NS(data_array=rows),
                  manifest=NS(schema=NS(columns=[NS(name=c) for c in columns])))


NODES = [{"party_id": f"p{i}", "full_name": f"Party {i}", "party_kind": "Person" if i % 2 else "Company"} for i in range(40)]
EDGES = [{"transfer_id": f"t{i}", "payer_name": f"Party {i}", "payer_id": f"p{i}", "payee_id": f"p{i + 1}",
          "kind": ("PIX", "CARD")[i % 2], "amount": i} for i in range(30)]


@pytest.mark.asyncio
async def test_the_graph_is_seen_before_the_context_exists():
    wh = _Tables(EDGES, NODES, "party_id")
    out = await context_preview.preview(wh, "main.pay.transfers", "main.pay.parties")
    assert out["edge_structure"] == {"src_col": "payer_id", "dst_col": "payee_id", "edge_id_col": "",
                                     "relationship_type_col": "kind"}
    assert out["node_structure"] == {"node_id_col": "party_id", "node_type_col": "party_kind"}
    assert out["match"]["payer_id"] == 1 and out["match"]["payee_id"] == 1 and out["node_id_unique"] is True
    assert len(out["edges"]) == 5 and {e["type"] for e in out["edges"]} == {"PIX", "CARD"}
    assert out["edges"][0] == {"src": {"id": "p0", "name": "Party 0", "type": "Company", "found": True},
                               "dst": {"id": "p1", "name": "Party 1", "type": "Person", "found": True}, "type": "PIX"}
    assert (out["node_types"], out["relationship_types"], out["sampled"]) == (
        ["Company", "Person"], ["CARD", "PIX"], {"edges": 30, "nodes": 40})
    assert len(wh.seen) == 3 and all("LIMIT 300" in s for s in wh.seen[:2])  # two samples and one lookup

    # A wrong column: the edges say so, and what would fit is offered, not applied.
    out = await context_preview.preview(wh, "main.pay.transfers", "main.pay.parties", {"src_col": "payer_name"})
    assert out["edge_structure"]["src_col"] == "payer_name" and out["match"]["payer_name"] == 0
    assert out["suggestions"] == [{"field": "src_col", "column": "payer_id", "match": 1.0}]
    assert out["edges"][0]["src"]["found"] is False
    # "None" is an answer for an optional column.
    out = await context_preview.preview(wh, "main.pay.transfers", "main.pay.parties", {"relationship_type_col": ""})
    assert out["edge_structure"]["relationship_type_col"] == "" and out["edges"][0]["type"] is None


@pytest.mark.asyncio
async def test_a_preview_takes_any_column_name_and_survives_a_failed_lookup():
    nodes = [{"party id": f"p{i}", "full name": f"Party {i}"} for i in range(40)]
    wh = _Tables(EDGES, nodes, "party id")
    out = await context_preview.preview(wh, "main.pay.transfers", "main.pay.parties")
    assert out["node_structure"]["node_id_col"] == "party id" and out["match"]["payer_id"] == 1
    # Repeated ids (a table with history) are counted once each, however many rows they have.
    assert "`party id`" in wh.seen[-1] and "GROUP BY" in wh.seen[-1] and "LIMIT" not in wh.seen[-1]

    class _NoLookup(_Tables):
        async def execute_statement(self, statement, parameters=None, **kw):
            if parameters:
                return NS(status=NS(state="FAILED", error=NS(message="no")), manifest=None, result=None)
            return await super().execute_statement(statement)

    out = await context_preview.preview(_NoLookup(EDGES, NODES, "party_id"), "main.pay.transfers", "main.pay.parties")
    # Nothing is claimed about the ends, and the edges are there to look at.
    assert out["match"] == {} and len(out["edges"]) == 5 and out["edges"][0]["src"]["found"] is True


@pytest.mark.asyncio
async def test_a_preview_with_unknown_names_no_node_table_no_rows_and_no_table():
    # Names that say nothing: the values do.
    odd = [{"x": e["payer_id"], "y": e["payee_id"], "z": f"q{i}"} for i, e in enumerate(EDGES)]
    out = await context_preview.preview(_Tables(odd, NODES, "party_id"), "main.pay.transfers", "main.pay.parties")
    assert (out["edge_structure"]["src_col"], out["edge_structure"]["dst_col"]) == ("x", "y") and len(out["edges"]) == 5
    out = await context_preview.preview(_Tables(EDGES, NODES, "party_id"), "main.pay.transfers")
    assert out["node_structure"] is None and out["match"] == {} and out["edges"][0]["src"]["name"] == "p0"
    out = await context_preview.preview(_Tables([], NODES, "party_id"), "main.pay.transfers", "main.pay.parties")
    assert out["edges"] == [] and out["sampled"]["edges"] == 0 and out["edge_structure"]["src_col"] == "payer_id"
    for table, given, code in (("main.pay.gone", {}, "TABLE_UNREADABLE"), ("a;b", {}, "INVALID_IDENTIFIER"),
                               ("main.pay.transfers", {"src_col": "nope"}, "COLUMN_NOT_FOUND")):
        with pytest.raises(context_preview.PreviewError) as e:
            await context_preview.preview(_Tables(EDGES, NODES, "party_id"), table, None, given)
        assert e.value.code == code
