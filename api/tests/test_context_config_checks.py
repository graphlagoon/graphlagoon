"""The context's opaque action and program lists are checked on the server
too (03-plano F0.3): before, the scheme check of an open-url action lived only
in the browser, so any other writer could store a javascript: URL."""

import pytest
from pydantic import ValidationError

from graphlagoon.models.schemas import GraphContextUpdate


def _update(**fields):
    return GraphContextUpdate(**fields)


@pytest.mark.parametrize("url", ["javascript:alert(1)", " JavaScript:x", "data:text/html,x", "file:///etc", "https:evil", "evil.example/{id}"])
def test_an_open_url_action_refuses_unsafe_or_schemeless_urls(url):
    with pytest.raises(ValidationError):
        _update(context_menu_actions=[{"id": "a", "kind": "open-url", "urlTemplate": url}])


@pytest.mark.parametrize("url", ["https://crm.example/{node_id}", "vscode://file/{path}", "mailto:{email}"])
def test_an_open_url_action_keeps_web_and_app_links(url):
    assert _update(context_menu_actions=[{"id": "a", "kind": "open-url", "urlTemplate": url}]).context_menu_actions


def test_actions_need_a_kind_and_bounded_program_code():
    with pytest.raises(ValidationError):
        _update(context_menu_actions=[{"id": "a"}])
    big = {"id": "t", "kind": "show-table", "source": {"type": "program", "code": "x" * 20_001}}
    with pytest.raises(ValidationError):
        _update(context_menu_actions=[big])
    # an unknown kind passes: the frontend skips kinds it does not know
    assert _update(context_menu_actions=[{"id": "f", "kind": "future-kind"}]).context_menu_actions


def test_cluster_programs_need_an_id_and_bounded_code():
    assert _update(cluster_programs=[{"program_id": "p", "code": "return []"}]).cluster_programs
    for bad in ({"code": "return []"}, {"program_id": "p", "code": 3}, {"program_id": "p", "code": "x" * 20_001}):
        with pytest.raises(ValidationError):
            _update(cluster_programs=[bad])
    assert _update().cluster_programs is None


def test_creating_and_editing_a_context_leaves_an_audit_line(monkeypatch):
    """Context writes were the one configuration write with no trail (F0.4)."""
    import asyncio

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from graphlagoon.app import create_api_router
    from graphlagoon.config import get_settings
    from graphlagoon.db.memory_store import InMemoryStore, get_memory_store
    from graphlagoon.middleware import auth
    from graphlagoon.services import audit

    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    get_settings.cache_clear()
    InMemoryStore.reset()
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router())
    client = TestClient(app)
    who = {"X-Forwarded-Email": "a@example.com"}
    store = get_memory_store()
    ctx = store.create_graph_context("Ctx", "e", "n", "a@example.com")
    r = client.put(f"/api/graph-contexts/{ctx.id}", json={"description": "what it means"}, headers=who)
    assert r.status_code == 200, r.text
    page = asyncio.run(audit.list_entries(action="context.update"))
    entry = page["items"][0]
    assert entry["user_email"] == "a@example.com" and entry["metadata"]["fields"] == ["description"]
    InMemoryStore.reset()
    get_settings.cache_clear()


def test_search_and_agents_read_the_visible_text_of_a_page():
    """F0.6: the markup of an uploaded page used to be indexed, so a search for
    'color' matched every report."""
    from graphlagoon.services.text_extract import extract

    page = (b"<html><head><title>Timeline</title><style>.a{color:red}</style></head>"
            b"<body><h1>Login storm</h1><script>var color=1</script><p>185.220.101.47 &amp; diego</p></body></html>")
    assert extract(page, "t.html", None) == "Timeline\nLogin storm\n185.220.101.47 & diego"
    assert extract(page, "upload", "text/html; charset=utf-8") == "Timeline\nLogin storm\n185.220.101.47 & diego"
    assert extract(b"a,b\n<1>,2\n", "t.csv", "text/csv") == "a,b\n<1>,2\n"


def test_saving_a_query_template_leaves_an_audit_line(monkeypatch):
    """A saved query runs against the warehouse for whoever reads the context (F0.4)."""
    import asyncio

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from graphlagoon.app import create_api_router
    from graphlagoon.config import get_settings
    from graphlagoon.db.memory_store import InMemoryStore, get_memory_store
    from graphlagoon.middleware import auth
    from graphlagoon.services import audit

    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    get_settings.cache_clear()
    InMemoryStore.reset()
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router())
    client = TestClient(app)
    who = {"X-Forwarded-Email": "a@example.com"}
    ctx = get_memory_store().create_graph_context("Ctx", "e", "n", "a@example.com")
    r = client.post(f"/api/graph-contexts/{ctx.id}/query-templates",
                    json={"name": "Hubs", "query_type": "cypher", "query": "MATCH (a)-[r]->(b) RETURN r"}, headers=who)
    assert r.status_code == 201, r.text
    entry = asyncio.run(audit.list_entries(action="query_template.write"))["items"][0]
    assert entry["metadata"]["name"] == "Hubs" and entry["metadata"]["created"] is True
    InMemoryStore.reset()
    get_settings.cache_clear()
