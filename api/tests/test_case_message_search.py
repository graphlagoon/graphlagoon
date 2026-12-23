"""Finding, listing in short and taking away what was said on the cases."""

import json

import pytest

from tests.test_case_collaboration import _doc, agent, case, code  # noqa: F401
from tests.test_case_messages import BRUNO, say  # noqa: F401
from tests.test_case_tasks import OWNER, client, h  # noqa: F401
from tests.test_mcp_server import _mcp, _rest, _tool, env  # noqa: F401
from graphlagoon.mcp.server import mcp_lifespan


@pytest.fixture
def find(client):  # noqa: F811
    def search(who, q, **params):
        r = client.get("/api/investigations/messages/search", params={"q": q, **params}, headers=who)
        return r.json() if r.status_code == 200 else code(r)

    return search


def test_finds_any_part_of_what_was_said_in_any_case_i_read(client, case, agent, say, find):  # noqa: F811
    t = say(agent("kyc"), "The bank file has 415 555-0100 for both shops", title="Phone of shop 6")
    say(h(OWNER), "Then 100% the same, see a_b", reply_to=t["id"])
    [hit] = find(h(OWNER), "555-01")["hits"]
    assert (hit["thread_id"], hit["title"], hit["agent_name"], hit["case_title"]) == (t["id"], "Phone of shop 6", "kyc", "Pass-through account")
    assert "415 555-0100" in hit["snippet"]
    assert [x["thread_id"] for x in find(h(OWNER), "PHONE OF")["hits"]] == [t["id"]]  # the title too, any case
    [answer] = find(h(OWNER), "100% the")["hits"]
    assert answer["thread_id"] == t["id"] and answer["title"] == "Phone of shop 6" and answer["message_id"] != t["id"]
    assert len(find(h(OWNER), "a_b")["hits"]) == 1 and find(h(OWNER), "axb")["hits"] == [] and find(h(OWNER), "%%")["hits"] == []
    assert find(h(OWNER), " x ") == "QUERY_TOO_SHORT"


def test_a_search_never_leaves_what_the_caller_reads(client, case, agent, say, find):  # noqa: F811
    say(h(OWNER), "a secret name")
    cid = case.rsplit("/", 1)[1]
    assert find(h(BRUNO), "secret") == {"hits": [], "more": False}
    assert find(h(BRUNO), "secret", investigation_id=cid) == "INVESTIGATION_NOT_FOUND"
    other = client.post("/api/investigations", json={"title": "Other"}, headers=h(OWNER)).json()["id"]
    raw = client.post("/api/agent-tokens", headers=h(OWNER),
                      json={"name": "scoped", "scope": "case", "investigation_ids": [other]}).json()["token"]
    scoped = {"Authorization": f"Bearer {raw}"}
    assert find(scoped, "secret") == {"hits": [], "more": False}
    client.post(f"{case}/share", json={"email": BRUNO, "role": "reader"}, headers=h(OWNER))
    assert len(find(h(BRUNO), "secret")["hits"]) == 1


def test_pages_newest_first_and_skips_what_a_person_rejected(client, case, agent, say, find):  # noqa: F811
    who = agent("kyc")
    t = say(who, "note 0", to="person")
    for n in range(1, 5):
        say(h(OWNER), f"note {n}", reply_to=t["id"])
    first, second = find(h(OWNER), "note", limit=3), find(h(OWNER), "note", limit=3, offset=3)
    assert [x["snippet"] for x in first["hits"] + second["hits"]] == [f"note {n}" for n in (4, 3, 2, 1, 0)]
    assert (first["more"], second["more"]) == (True, False)
    relay = say(who, "note: Ana agreed", reply_to=t["id"], relayed=True)["messages"][-1]
    assert find(h(OWNER), "Ana agreed")["hits"][0]["status"] == "suggested"
    client.post(f"{case}/annotations/{relay['id']}/reject", headers=h(OWNER))
    assert find(h(OWNER), "Ana agreed")["hits"] == []


def test_one_thread_by_any_of_its_messages(client, case, agent, say):  # noqa: F811
    t = say(agent("kyc"), "one")
    reply = say(h(OWNER), "two", reply_to=t["id"])["messages"][1]["id"]
    assert client.get(f"{case}/messages/{reply}", headers=h(OWNER)).json()["id"] == t["id"]
    assert client.get(f"{case}/messages/{case.rsplit('/', 1)[1]}", headers=h(OWNER)).status_code == 404


def test_a_person_takes_the_discussions_away(client, case, agent, say):  # noqa: F811
    kyc, reviewer = agent("kyc"), agent("reviewer")
    doc = _doc(client, case, kyc, "Owners")
    t = say(reviewer, "Another tax id\nsince March", title="One owner?", target=doc["id"], stance="disagree")
    a = say(kyc, "Same person", reply_to=t["id"])["messages"][1]["id"]
    say(kyc, "A later thought", reply_to=t["id"])
    say(h(OWNER), "Write both", reply_to=a)
    say(h(OWNER), "Another topic")
    md = client.get(f"{case}/messages/export", headers=h(OWNER))
    assert md.headers["content-type"].startswith("text/markdown") and "discussions-" in md.headers["content-disposition"]
    text = md.text
    assert "## One owner?\n\nAbout Owners · open" in text and "Another topic" in text
    assert "**reviewer (agent, for owner@example.com)**" in text and "disagrees with v1" in text
    assert "Another tax id\nsince March" in text
    assert text.index("> Same person") < text.index("> > Write both") < text.index("> A later thought")  # under what each answers
    one = client.get(f"{case}/messages/export?format=json&thread={t['id']}", headers=h(OWNER)).json()
    assert [(d["title"], d["about"], len(d["messages"])) for d in one["discussions"]] == [("One owner?", "Owners", 4)]
    assert client.get(f"{case}/messages/export", headers=kyc).status_code == 403
    assert client.get(f"{case}/messages/export", headers=h("stranger@example.com")).status_code == 404


@pytest.mark.asyncio
async def test_an_agent_reads_in_pages_and_finds_what_was_said(env):  # noqa: F811
    app, _ = env
    async with mcp_lifespan(app), _rest(app) as rest:
        token = (await rest.post("/api/agent-tokens", json={"name": "kyc"})).json()["token"]
        async with _mcp(app, token) as client:
            cid = (await _tool(client, "create_case", title="Shops"))["id"]
            for n in range(30):
                t = (await rest.post(f"/api/investigations/{cid}/messages", json={"title": f"Topic {n}", "text": "long " * 300, "to": "kyc"})).json()
            for n in range(25):
                await rest.post(f"/api/investigations/{cid}/messages", json={"text": f"point {n} " + "x " * 500, "reply_to": t["id"]})
            page = await _tool(client, "list_messages", investigation_id=cid)
            assert (len(page["threads"]), page["total"]) == (20, 30) and len(json.dumps(page)) < 25_000
            assert (page["threads"][0]["title"], page["threads"][0]["replies"]) == ("Topic 29", 25) and "messages" not in page["threads"][0]
            shown = (await rest.get(f"/api/investigations/{cid}/messages")).json()
            assert all(x["waiting_for"]["read_at"] is None for x in shown)  # a glance at the list is not reading
            whole = await _tool(client, "list_messages", investigation_id=cid, thread_id=t["id"], limit=10, offset=20)
            assert (len(whole["messages"]), whole["total"]) == (6, 26)
            hits = (await _tool(client, "search_messages", q="point 7 "))["hits"]
            assert [(x["title"], x["investigation_id"]) for x in hits] == [("Topic 29", cid)]
            posted = await _tool(client, "post_message", investigation_id=cid, text="noted", reply_to=t["id"])
            assert posted["last"]["text"] == "noted" and posted["message_id"] == posted["last"]["id"] and "messages" not in posted
            changes = await _tool(client, "changes_since", investigation_id=cid)
            assert "message" not in {a["kind"] for a in changes["annotations"]}
