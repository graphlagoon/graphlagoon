"""Agents working together on a case: who wrote what, what it was based on, no
silent overwrite, one agent per task, and what waits for each when it starts."""

import asyncio
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from graphlagoon.db.memory_store import InMemoryStore
from graphlagoon.services import cases as service
from tests.test_case_tasks import OWNER, client, h  # noqa: F401


@pytest.fixture
def case(client):  # noqa: F811
    r = client.post("/api/investigations", json={"title": "Pass-through account"}, headers=h(OWNER))
    return f"/api/investigations/{r.json()['id']}"


@pytest.fixture
def agent(client):  # noqa: F811
    def make(name, owner=OWNER):
        raw = client.post("/api/agent-tokens", json={"name": name}, headers=h(owner)).json()["token"]
        return {"Authorization": f"Bearer {raw}"}

    return make


def _doc(client, case, who, title="Statement", text="v1", **extra):  # noqa: F811
    r = client.post(f"{case}/items", headers=who,
                    json={"kind": "document", "subkind": "markdown", "title": title, "content": text, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _version(client, case, who, item, text, **extra):  # noqa: F811
    return client.post(f"{case}/items/{item['id']}/versions", headers=who, json={"content": text, **extra})


def _task(client, case, who=None, **value):  # noqa: F811
    body = {"kind": "task", "value": {"title": "Trace the money", "assignee_kind": "agent", **value}}
    r = client.post(f"{case}/annotations", json=body, headers=who or h(OWNER))
    assert r.status_code == 201, r.text
    return r.json()


def code(r):
    return r.json()["detail"]["error"]["code"]


def test_items_versions_and_annotations_name_the_agent(client, case, agent):  # noqa: F811
    item = _doc(client, case, agent("extractor"))
    assert (item["agent_name"], item["latest"]["agent_name"], item["author_email"]) == ("extractor", "extractor", OWNER)
    note = client.post(f"{case}/annotations", headers=agent("tracer"),
                       json={"kind": "hypothesis", "value": {"text": "pass-through"}}).json()
    assert note["agent_name"] == "tracer"
    assert _doc(client, case, h(OWNER), "Mine")["agent_name"] is None


def test_a_version_records_its_sources_and_goes_out_of_date(client, case, agent):  # noqa: F811
    who = agent("extractor")
    source = _doc(client, case, who)
    trace = _doc(client, case, who, "Trace", based_on=[{"item_id": source["id"]}])
    assert trace["latest"]["based_on"] == [{"item_id": source["id"], "version": 1}]
    assert trace["outdated_sources"] == []
    assert _version(client, case, who, source, "v2").status_code == 201
    listed = {i["title"]: i for i in client.get(f"{case}/items", headers=who).json()}
    assert listed["Trace"]["outdated_sources"] == [
        {"item_id": source["id"], "title": "Statement", "version": 1, "current_version": 2}
    ]
    redone = _version(client, case, who, trace, "again", based_on=[{"item_id": source["id"]}]).json()
    assert redone["latest"]["based_on"][0]["version"] == 2 and redone["outdated_sources"] == []


def test_sources_are_items_of_the_same_case(client, case, agent):  # noqa: F811
    who = agent("extractor")
    source = _doc(client, case, who)
    other = client.post("/api/investigations", json={"title": "Other"}, headers=h(OWNER)).json()["id"]
    foreign = _doc(client, f"/api/investigations/{other}", h(OWNER))
    for bad in ({"item_id": foreign["id"]}, {"item_id": source["id"], "version": 7}):
        r = client.post(f"{case}/items", headers=who, json={
            "kind": "note", "subkind": "free", "title": "n", "content": "x", "based_on": [bad]})
        assert (r.status_code, code(r)) == (422, "INVALID_SOURCE")
    assert code(_version(client, case, who, source, "x", based_on=[{"item_id": source["id"]}])) == "INVALID_SOURCE"


def test_an_upload_names_its_sources_in_the_query(client, case):  # noqa: F811
    source = _doc(client, case, h(OWNER))
    r = client.post(f"{case}/items?kind=document&subkind=upload&filename=a.txt&based_on={source['id']}:1",
                    content=b"bytes", headers={**h(OWNER), "Content-Type": "text/plain"})
    assert r.json()["latest"]["based_on"] == [{"item_id": source["id"], "version": 1}]


def test_an_agent_never_writes_over_a_version_it_did_not_read(client, case, agent):  # noqa: F811
    first, second = agent("extractor"), agent("reviewer")
    put = lambda who, **body: client.put(f"{case}/brief", json=body, headers=who)  # noqa: E731
    assert put(first, text="one").status_code == 200
    assert put(first, text="one, better").status_code == 200  # over its own last version
    blind = put(second, text="mine")
    assert (blind.status_code, code(blind)) == (409, "EXPECTED_VERSION_REQUIRED")
    assert put(second, text="both", expected_version=2).status_code == 200
    late = put(first, text="one again", expected_version=2)
    assert (late.status_code, code(late)) == (409, "ITEM_CHANGED")
    assert "agent reviewer" in late.json()["detail"]["error"]["message"]
    assert client.get(f"{case}/brief", headers=h(OWNER)).json()["text"] == "both"
    assert put(h(OWNER), text="a person may").status_code == 200


def test_one_agent_at_a_time_on_a_task(client, case, agent):  # noqa: F811
    first, second = agent("tracer"), agent("reviewer")
    url = f"{case}/annotations/{_task(client, case)['id']}"
    claim = lambda who, minutes=30: client.post(f"{url}/claim", json={"minutes": minutes}, headers=who)  # noqa: E731
    value = claim(first).json()["value"]
    assert (value["claimed_by"]["name"], value["claimed_by"]["for"]) == ("tracer", OWNER)
    assert code(claim(second)) == "TASK_CLAIMED"
    assert code(client.patch(url, json={"value": {"state": "done"}}, headers=second)) == "TASK_CLAIMED"
    assert claim(first).status_code == 200  # renews
    assert claim(h(OWNER)).status_code == 422 and claim(h(OWNER), 0).status_code == 200  # a person only lets go
    assert claim(second).status_code == 200
    row = InMemoryStore.get_instance().case_annotations[UUID(url.rsplit("/", 1)[1])]
    row.value = {**row.value, "claimed_until": (datetime.now() - timedelta(minutes=1)).isoformat()}
    assert claim(first).status_code == 200  # the other's expired
    handoff = {"done": "traced 84%", "missing": "the refund"}
    done = client.patch(url, json={"value": {"state": "done", "handoff": handoff}}, headers=first).json()["value"]
    assert done["handoff"] == handoff and "claimed_by" not in done
    assert code(claim(first)) == "TASK_NOT_OPEN"
    kinds = [e["kind"] for e in client.get(f"{case}/events", headers=h(OWNER)).json()]
    assert "task.claimed" in kinds and "task.released" in kinds


def test_a_claim_is_never_taken_from_the_body(client, case, agent):  # noqa: F811
    forged = {"claimed_by": {"token_id": "x", "name": "x", "for": "x"}, "claimed_until": "2099-01-01T00:00:00"}
    task = _task(client, case, **forged)
    assert "claimed_by" not in task["value"]
    r = client.patch(f"{case}/annotations/{task['id']}", json={"value": forged}, headers=agent("tracer"))
    assert "claimed_by" not in r.json()["value"]


def test_a_task_for_someone_else_is_not_claimed(client, case, agent):  # noqa: F811
    named = _task(client, case, agent_name="reviewer")
    person = _task(client, case, assignee_kind="human", assignee=OWNER)
    suggested = _task(client, case, agent("reviewer"))
    for task, expected in ((named, "TASK_NOT_YOURS"), (person, "TASK_NOT_YOURS"), (suggested, "TASK_NOT_CONFIRMED")):
        r = client.post(f"{case}/annotations/{task['id']}/claim", json={}, headers=agent("tracer"))
        assert code(r) == expected


def test_the_inbox_separates_the_agents_work_from_its_persons(client, case, agent):  # noqa: F811
    tracer, reviewer = agent("tracer"), agent("reviewer")
    source = _doc(client, case, reviewer)
    _doc(client, case, tracer, "Trace", based_on=[{"item_id": source["id"]}])
    _version(client, case, reviewer, source, "v2")
    task = _task(client, case)
    _task(client, case, assignee_kind="human", assignee=OWNER, title="Call the bank")
    inbox = lambda who, q="": client.get(f"/api/investigations/inbox{q}", headers=who).json()  # noqa: E731
    mine = inbox(tracer)
    assert [(e["type"], e["text"]) for e in mine["for_you"]] == [
        ("task", "Trace the money"), ("outdated", "Trace v1 rests on Statement v1 → v2")]
    assert [e["text"] for e in mine["for_your_person"]] == ["Call the bank"]
    client.post(f"{case}/annotations/{task['id']}/claim", json={}, headers=reviewer)
    assert [e["type"] for e in inbox(tracer)["for_you"]] == ["outdated"]  # someone is on the task
    person = inbox(h(OWNER))
    assert {e["type"] for e in person["for_you"]} == {"task", "outdated"} and person["for_your_person"] == []
    assert inbox(h("stranger@example.com")) == {"for_you": [], "for_your_person": []}
    assert client.get(f"/api/investigations/inbox?investigation_id={case.rsplit('/', 1)[1]}",
                      headers=h("stranger@example.com")).status_code == 404


def test_the_decision_hash_covers_which_agent_acted(client, case, agent):  # noqa: F811
    _doc(client, case, agent("extractor"))
    r = client.post(f"{case}/decisions", headers=h(OWNER),
                    json={"outcome_label": "Report", "closes_case": True, "rationale": "enough"})
    decision = r.json()["decisions"][-1]
    assert decision["hash_version"] == 2
    store, cid = InMemoryStore.get_instance(), UUID(case.rsplit("/", 1)[1])
    verified = lambda: asyncio.run(service.verify_decisions(cid, OWNER))[0]["verified"]  # noqa: E731
    assert verified()
    event = next(e for e in store.investigation_events.values() if e.agent_name == "extractor")
    event.agent_name = "someone else"
    assert not verified()


def test_a_decision_hashed_before_versions_still_verifies(client, case, agent):  # noqa: F811
    _doc(client, case, agent("extractor"))
    client.post(f"{case}/decisions", headers=h(OWNER),
                json={"outcome_label": "Report", "closes_case": False, "rationale": "enough"})
    store, cid = InMemoryStore.get_instance(), UUID(case.rsplit("/", 1)[1])
    inv = store.get_investigation(cid)
    event = next(e for e in store.investigation_events.values() if e.kind == "decision.recorded")
    event.payload = {k: v for k, v in event.payload.items() if k != "hash_version"}
    old = asyncio.run(service.decision_hash(None, inv, inv.decisions[0]["id"]))
    next(e for e in store.investigation_events.values() if e.agent_name).agent_name = "renamed"
    assert asyncio.run(service.decision_hash(None, inv, inv.decisions[0]["id"])) == old
