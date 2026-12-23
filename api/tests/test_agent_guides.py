"""Agent guides (services/agent_guides.py): the reference half of the "Ask an
AI" prompts, generated into graphlagoon/mcp/guides/ by the frontend (npm run
agent-guides), served over REST, the get_guide tool and guide:// resources."""

import pytest

from graphlagoon.services import agent_guides

TOPICS = {"labels", "look", "icons", "cluster-programs", "custom-metrics", "context-menu-actions", "enrichment-tables"}


def test_every_listed_guide_has_its_markdown():
    listed = agent_guides.list_guides()
    assert {g["topic"] for g in listed} == TOPICS
    for entry in listed:
        guide = agent_guides.get_guide(entry["topic"])
        assert guide["markdown"].startswith(f"# {entry['title']}\n")
        assert guide["summary"] == entry["summary"]
    assert agent_guides.get_guide("nope") is None


def test_the_guides_carry_what_the_schema_leaves_open():
    look = agent_guides.get_guide("look")["markdown"]
    assert "## Icon names" in look and "`shield-alert`" in look
    assert "`git-branch`" not in look  # not in the atlas: the old hint drew nothing
    assert "default_behaviors.look" in look
    labels = agent_guides.get_guide("labels")["markdown"]
    assert "{if:prop:" in labels and "### Modifiers" in labels
    assert "program_id" in agent_guides.get_guide("cluster-programs")["markdown"]


pytest.importorskip("mcp")

import httpx  # noqa: E402
import httpx2  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from graphlagoon.app import create_api_router  # noqa: E402
from graphlagoon.config import get_settings  # noqa: E402
from graphlagoon.db.memory_store import InMemoryStore  # noqa: E402
from graphlagoon.mcp.server import mcp_lifespan, mount_mcp  # noqa: E402
from graphlagoon.middleware import auth  # noqa: E402

OWNER = "owner@example.com"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("GRAPH_LAGOON_DEV_MODE", "true")
    monkeypatch.setenv("GRAPH_LAGOON_AGENTS_ENABLED", "true")
    get_settings.cache_clear()
    InMemoryStore.reset()
    auth._agent_request_times.clear()
    app = FastAPI()
    app.add_middleware(auth.AuthMiddleware)
    app.include_router(create_api_router())
    mount_mcp(app)
    yield app
    InMemoryStore.reset()
    get_settings.cache_clear()


def _rest(app, **headers):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Forwarded-Email": OWNER, **headers}
    )


@pytest.mark.asyncio
async def test_rest_lists_and_serves_the_guides_to_people_and_agents(app):
    async with _rest(app) as rest:
        listed = (await rest.get("/api/org/agent-guides")).json()
        assert {g["topic"] for g in listed} == TOPICS
        look = (await rest.get("/api/org/agent-guides/look")).json()
        assert "## Icon names" in look["markdown"]
        missing = await rest.get("/api/org/agent-guides/nope")
        assert missing.status_code == 404 and missing.json()["detail"]["error"]["code"] == "GUIDE_NOT_FOUND"
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
    async with _rest(app, Authorization=f"Bearer {token}") as agent:
        assert (await agent.get("/api/org/agent-guides/labels")).status_code == 200


@pytest.mark.asyncio
async def test_mcp_get_guide_and_guide_resources(app):
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "claude"})).json()["token"]
        http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={"Authorization": f"Bearer {token}"})
        async with Client(streamable_http_client("http://test/mcp", http_client=http)) as client:
            tool = {t.name: t for t in (await client.list_tools()).tools}["get_guide"]
            assert tool.annotations.read_only_hint is True
            import json

            listed = json.loads((await client.call_tool("get_guide", {})).content[0].text)["untrusted_data"]
            assert {g["topic"] for g in listed["guides"]} == TOPICS
            labels = json.loads((await client.call_tool("get_guide", {"topic": "labels"})).content[0].text)
            assert "{if:prop:" in labels["untrusted_data"]["markdown"]
            wrong = await client.call_tool("get_guide", {"topic": "nope"})
            assert wrong.is_error and "GUIDE_NOT_FOUND" in wrong.content[0].text
            resource = await client.read_resource("guide://icons")
            assert "`user`" in resource.contents[0].text
