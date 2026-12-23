"""Messages, positions and how a case tells its story (plans/agent-collaboration):
whose turn it is, what a position does and does not do, words relayed for a
person, and what a decision rests on."""

from datetime import datetime, timedelta
from uuid import UUID

import pytest

from graphlagoon.db.memory_store import InMemoryStore
from tests.test_case_collaboration import _doc, _version, agent, case, code  # noqa: F401
from tests.test_case_tasks import OWNER, client, h  # noqa: F401

BRUNO = "bruno@example.com"


@pytest.fixture
def say(client, case):  # noqa: F811
    def post(who, text, **body):
        if "stance" in body and "item_version" not in body and body.get("target", ":").count("-") == 4:  # the version read just before
            found = client.get(f"{case}/items/{body['target']}", headers=h(OWNER))
            body = {**body, "item_version": found.json()["current_version"]} if found.status_code == 200 else body
        r = client.post(f"{case}/messages", json={"text": text, **body}, headers=who)
        return r.json() if r.status_code == 201 else code(r)

    return post


@pytest.fixture
def inbox(client):  # noqa: F811
    def read(who):
        found = client.get("/api/investigations/inbox", headers=who).json()
        return {k: [(e["type"], e["text"]) for e in v] for k, v in found.items()}

    return read


def test_a_question_to_a_person_and_back(client, case, agent, say, inbox):  # noqa: F811
    who = agent("extractor")
    doc = _doc(client, case, who)
    t = say(who, "Can the bank confirm?", target=doc["id"], to="person")
    assert (t["target"], t["waiting_for"]["kind"], t["waiting_for"]["who"]) == (doc["id"], "human", OWNER)
    assert t["messages"][0]["item_version"] == 1
    assert inbox(h(OWNER))["for_you"] == [("question", "Can the bank confirm?")]
    assert inbox(who)["for_your_person"] == [("question", "Can the bank confirm?")]

    t = say(h(OWNER), "Yes, by phone", reply_to=t["id"])
    assert (t["state"], t["waiting_for"]["who"], t["waiting_for"]["read_at"]) == ("open", "extractor", None)
    assert inbox(h(OWNER))["for_you"] == []
    assert inbox(who)["for_you"] == [("answer", "Yes, by phone")]
    [t] = client.get(f"{case}/messages", headers=h(OWNER)).json()
    assert t["waiting_for"]["read_at"]  # my_inbox showed it to the agent

    done = client.post(f"{case}/messages/{t['id']}/state", json={"state": "resolved"}, headers=who).json()
    assert done["waiting_for"] is None and done["resolved_by"]["agent_name"] == "extractor"
    assert inbox(who)["for_you"] == []


def test_agents_ask_each_other_and_a_thread_is_passed_on(client, case, agent, say, inbox):  # noqa: F811
    tracer, reviewer, extractor = agent("tracer"), agent("reviewer"), agent("extractor")
    t = say(tracer, "Which file has the owner?", to="extractor")
    assert inbox(extractor)["for_you"] and not inbox(reviewer)["for_you"] and not inbox(h(OWNER))["for_you"]
    t = say(h(OWNER), "Someone else, please", reply_to=t["id"], to="agents")
    assert inbox(reviewer)["for_you"] == [("answer", "Someone else, please")]
    assert say(extractor, "T1", reply_to=t["messages"][1]["id"])["id"] == t["id"]  # an answer to an answer: one level
    assert [x["id"] for x in client.get(f"{case}/messages?mine=true", headers=extractor).json()] == [t["id"]]
    assert client.get(f"{case}/messages?mine=true", headers=reviewer).json() == []


def test_a_position_holds_for_its_version_and_confirms_nothing(client, case, agent, say, inbox):  # noqa: F811
    tracer, reviewer = agent("tracer"), agent("reviewer")
    doc = _doc(client, case, tracer, "Trace")
    say(reviewer, "The refund is missing", target=doc["id"], stance="disagree")
    assert inbox(tracer)["for_you"] == [("disagreement", "Trace")]
    needs = client.get(f"{case}/collaboration", headers=h(OWNER)).json()["needs_you"]
    assert [(n["type"], n["positions"][0]["agent_name"]) for n in needs] == [("disagreement", "reviewer")]

    _version(client, case, tracer, doc, "v2")
    assert inbox(tracer)["for_you"] == []  # said about v1
    say(reviewer, "Now it is there", target=doc["id"], stance="agree")
    threads = client.get(f"{case}/messages", headers=h(OWNER)).json()
    assert {t["messages"][0]["stance"]: t["state"] for t in threads} == {"disagree": "resolved", "agree": "resolved"}
    history = client.get(f"{case}/items/{doc['id']}/history", headers=h(OWNER)).json()
    assert [(p["stance"], p["item_version"]) for p in history["positions"]] == [("agree", 2)]
    assert client.get(f"{case}/items/{doc['id']}", headers=h(OWNER)).json()["status"] == doc["status"]


def test_agreeing_does_not_confirm_a_suggestion_and_a_person_settles_the_argument(client, case, agent, say):  # noqa: F811
    tracer, reviewer = agent("tracer"), agent("reviewer")
    same = client.post(f"{case}/annotations", headers=tracer, json={
        "kind": "same_as", "targets": ["A:1", "A:2"], "value": {}, "reason": "same phone"}).json()
    say(reviewer, "different tax id", target=same["id"], stance="disagree")
    say(agent("extractor"), "looks right", target=same["id"], stance="agree")
    [need] = client.get(f"{case}/collaboration", headers=h(OWNER)).json()["needs_you"]  # not counted twice, as a suggestion
    assert (need["type"], need["annotation"]["reason"], need["annotation"]["status"]) == ("disagreement", "same phone", "suggested")
    assert {p["stance"] for p in need["positions"]} == {"agree", "disagree"}
    client.post(f"{case}/annotations/{same['id']}/reject", headers=h(OWNER))
    assert client.get(f"{case}/collaboration", headers=h(OWNER)).json()["needs_you"] == []
    assert {t["state"] for t in client.get(f"{case}/messages", headers=h(OWNER)).json()} == {"resolved"}


def test_an_agent_relays_its_persons_words_and_only_they_confirm_them(client, case, agent, say, inbox):  # noqa: F811
    who = agent("extractor")
    client.post(f"{case}/share", json={"email": BRUNO, "role": "editor"}, headers=h(OWNER))
    t = say(who, "Can the bank confirm?", to="person")
    assert say(who, "x", relayed=True) == "INVALID_MESSAGE"
    assert say(who, "x", reply_to=t["id"], relayed=True, stance="agree") == "INVALID_MESSAGE"
    t = say(who, "Ana said yes", reply_to=t["id"], relayed=True)
    relay = t["messages"][1]
    assert (relay["status"], relay["relayed"], t["waiting_for"]["kind"]) == ("suggested", True, "human")  # still hers
    assert ("relayed", "Ana said yes") in inbox(h(OWNER))["for_you"]
    url = f"{case}/annotations/{relay['id']}/confirm"
    assert code(client.post(url, headers=h(BRUNO))) == "NOT_YOUR_WORDS"
    assert client.post(url, headers=who).status_code == 403
    assert client.post(url, headers=h(OWNER)).status_code == 200
    [t] = client.get(f"{case}/messages", headers=h(OWNER)).json()
    assert t["messages"][1]["status"] == "confirmed" and inbox(h(OWNER))["for_you"] == []


def test_what_was_said_does_not_change(client, case, agent, say):  # noqa: F811
    first, second = agent("extractor"), agent("reviewer")
    t = say(first, "one")
    url = f"{case}/annotations/{t['id']}"
    assert code(client.patch(url, json={"value": {"text": "two"}}, headers=h(OWNER))) == "MESSAGE_IMMUTABLE"
    assert code(client.delete(url, headers=h(OWNER))) == "MESSAGE_IMMUTABLE"
    assert client.post(f"{case}/annotations", json={"kind": "message", "value": {"text": "x"}}, headers=h(OWNER)).status_code == 422
    state = lambda who, s: client.post(f"{case}/messages/{t['id']}/state", json={"state": s}, headers=who)  # noqa: E731
    assert code(state(second, "resolved")) == "THREAD_NOT_YOURS"
    assert state(h(OWNER), "resolved").json()["state"] == "resolved"
    assert say(second, "but", reply_to=t["id"])["state"] == "open"  # answering opens it again


def test_who_and_what_a_message_may_name(client, case, say):  # noqa: F811
    assert say(h(OWNER), "x", to="stranger@example.com") == "RECIPIENT_NO_ACCESS"
    assert say(h(OWNER), "x", target="00000000-0000-0000-0000-000000000000") == "TARGET_NOT_FOUND"
    assert say(h(OWNER), "x", stance="agree") == "INVALID_MESSAGE"
    assert say(h(OWNER), "   ") == "INVALID_MESSAGE"
    client.post(f"{case}/share", json={"email": BRUNO, "role": "reader"}, headers=h(OWNER))
    assert say(h(BRUNO), "x") == "FORBIDDEN"


def test_a_thread_has_an_end(client, case, say, monkeypatch):  # noqa: F811
    from graphlagoon.services import case_messages

    monkeypatch.setattr(case_messages, "MAX_THREAD", 3)
    t = say(h(OWNER), "1")
    say(h(OWNER), "2", reply_to=t["id"])
    assert len(say(h(OWNER), "3", reply_to=t["id"])["messages"]) == 3
    assert say(h(OWNER), "4", reply_to=t["id"]) == "THREAD_FULL"


def test_an_entity_someone_talked_about_is_not_seen_in_the_case(client, case, say):  # noqa: F811
    say(h(OWNER), "who is this?", target="Account:1")
    assert client.get("/api/investigations/entities/cases?uid=Account:1", headers=h(OWNER)).json() == []


def test_still_valid_is_a_persons_and_ends_with_the_next_version(client, case, agent):  # noqa: F811
    who = agent("extractor")
    source = _doc(client, case, who)
    report = _doc(client, case, who, "Report", based_on=[{"item_id": source["id"]}])
    url = f"{case}/items/{report['id']}/check-sources"
    assert code(client.post(url, headers=h(OWNER))) == "NOT_OUTDATED"
    _version(client, case, who, source, "v2")
    assert client.post(url, headers=who).status_code == 403
    checked = client.post(url, headers=h(OWNER)).json()
    assert checked["outdated_sources"] == [] and checked["latest"]["checked_sources"][0]["by"] == OWNER
    assert checked["latest"]["based_on"][0]["version"] == 1
    _version(client, case, who, source, "v3")
    assert client.get(f"{case}/items/{report['id']}", headers=h(OWNER)).json()["outdated_sources"][0]["current_version"] == 3


def _decided(client, case, agent, say):  # noqa: F811
    extractor, tracer = agent("extractor"), agent("tracer")
    source = _doc(client, case, extractor)
    trace = _doc(client, case, tracer, "Trace", based_on=[{"item_id": source["id"]}])
    say(extractor, "The refund is missing", target=trace["id"], stance="disagree")
    question = say(extractor, "Can the bank confirm?", target=source["id"], to="person")
    client.post(f"{case}/items/{trace['id']}/pin", json={}, headers=h(OWNER))
    return source, trace, question


def test_a_decision_tells_how_it_was_reached(client, case, agent, say):  # noqa: F811
    source, trace, question = _decided(client, case, agent, say)
    _version(client, case, agent("extractor"), source, "v2", expected_version=1)
    d = client.post(f"{case}/decisions", headers=h(OWNER), json={
        "outcome_label": "Report", "closes_case": True, "rationale": "enough"}).json()["decisions"][-1]
    say(h(OWNER), "Yes, by phone", reply_to=question["id"], resolve=True)  # after it: a closed case still talks
    story = client.get(f"{case}/decisions/{d['id']}/story", headers=h(OWNER)).json()
    assert [(r["title"], r["version"], r["label"], r["agent_name"]) for r in story["rests_on"]] == [
        ("Trace", 1, "E1", "tracer"), ("Statement", 1, None, "extractor")]
    assert story["rests_on"][0]["threads"][0]["messages"][0]["text"] == "The refund is missing"
    checks = story["checks"]
    assert checks["record_intact"] and checks["hash_covers_agents"]
    assert [o["title"] for o in checks["outdated"]] == ["Trace"]
    assert [o["title"] for o in checks["not_pinned"]] == ["Statement"]
    assert [o["title"] for o in checks["sources_not_recorded"]] == ["Statement"]
    assert {t["text"] for t in checks["open_threads"]} == {"The refund is missing", "Can the bank confirm?"}
    who = {p["agent_name"] or p["author_email"]: p for p in story["participants"]}
    assert who["tracer"]["versions"] == 1 and who[OWNER]["decisions"] == 1
    package = client.get(f"{case}/export?format=json", headers=h(OWNER)).json()
    assert package["stories"][0]["decision"]["id"] == d["id"] and package["integrity"]["verified"]


def test_collaboration_names_the_agents_and_what_changed(client, case, agent, say):  # noqa: F811
    _decided(client, case, agent, say)
    task = client.post(f"{case}/annotations", headers=h(OWNER),
                       json={"kind": "task", "value": {"title": "Redo", "assignee_kind": "agent"}}).json()
    client.post(f"{case}/annotations/{task['id']}/claim", json={}, headers=agent("reviewer"))
    page = client.get(f"{case}/collaboration", headers=h(OWNER)).json()
    assert [(a["name"], a["for"], (a["working"] or {}).get("title")) for a in page["agents"]][0] == ("reviewer", OWNER, "Redo")
    assert {(c["title"], c["from_version"], c["to_version"], c["agent_name"]) for c in page["changes"]} == {
        ("Statement", None, 1, "extractor"), ("Trace", None, 1, "tracer")}
    future = (datetime.now() + timedelta(minutes=1)).isoformat()
    assert client.get(f"{case}/collaboration?since={future}", headers=h(OWNER)).json()["changes"] == []


def test_an_open_question_reaches_what_rests_on_it(client, case, agent, say):  # noqa: F811
    source, trace, question = _decided(client, case, agent, say)
    history = client.get(f"{case}/items/{trace['id']}/history", headers=h(OWNER)).json()
    assert [(q["title"], q["thread_id"]) for q in history["open_questions"]] == [("Statement", question["id"])]
    assert [e["type"] for e in history["entries"]] == ["pinned", "thread", "version"]
    assert client.get(f"{case}/items/{source['id']}/history", headers=h(OWNER)).json()["used_by"][0]["title"] == "Trace"


def test_a_reader_reads_and_a_stranger_does_not(client, case, agent, say):  # noqa: F811
    _, trace, _ = _decided(client, case, agent, say)
    for path in ("messages", "collaboration", f"items/{trace['id']}/history"):
        assert client.get(f"{case}/{path}", headers=h("stranger@example.com")).status_code == 404
    client.post(f"{case}/share", json={"email": BRUNO, "role": "reader"}, headers=h(OWNER))
    page = client.get(f"{case}/collaboration", headers=h(BRUNO)).json()
    assert page["needs_you"] == [] and len(page["agents"]) == 2  # nothing here is his to settle
    assert UUID(case.rsplit("/", 1)[1]) in InMemoryStore.get_instance().investigations


def test_the_story_names_what_was_stale_though_not_used(client, case, agent, say):  # noqa: F811
    source, _, _ = _decided(client, case, agent, say)
    _doc(client, case, agent("extractor"), "Report", based_on=[{"item_id": source["id"]}])
    _version(client, case, h(OWNER), source, "v2")
    client.post(f"{case}/items/{source['id']}/pin", json={}, headers=h(OWNER))
    pinned = [{"item_id": source["id"], "version": 2}]
    d = client.post(f"{case}/decisions", headers=h(OWNER), json={
        "outcome_label": "Report", "rationale": "enough", "evidence": pinned}).json()["decisions"][-1]
    checks = client.get(f"{case}/decisions/{d['id']}/story", headers=h(OWNER)).json()["checks"]
    assert checks["outdated"] == [] and {o["title"] for o in checks["outdated_not_used"]} == {"Trace", "Report"}


def test_someone_elses_opinion_does_not_answer_for_a_person(client, case, agent, say, inbox):  # noqa: F811
    asker, other = agent("extractor"), agent("reviewer")
    client.post(f"{case}/share", json={"email": BRUNO, "role": "editor"}, headers=h(OWNER))
    t = say(asker, "Can the bank confirm?", to="person")
    for who, body in ((other, {}), (h(BRUNO), {}), (other, {"to": "agents"})):
        t = say(who, "I think so", reply_to=t["id"], **body)
        assert (t["waiting_for"]["who"], t["waiting_for"]["answered"]) == (OWNER, False)
    assert inbox(h(OWNER))["for_you"] == [("question", "Can the bank confirm?")]
    assert say(h(OWNER), "Yes", reply_to=t["id"])["waiting_for"]["who"] == "extractor"
    assert say(asker, "By letter?", reply_to=t["id"])["waiting_for"]["who"] == OWNER  # a follow-up goes back to her


def test_two_peoples_agents_may_share_a_name(client, case, agent, say, inbox):  # noqa: F811
    client.post(f"{case}/share", json={"email": BRUNO, "role": "editor"}, headers=h(OWNER))
    mine, his = agent("claude"), agent("claude", BRUNO)
    t = say(mine, "Same owner?", to="person")
    say(his, "hello")
    say(h(OWNER), "No", reply_to=t["id"])
    assert inbox(his)["for_you"] == []
    [open_] = [x for x in client.get(f"{case}/messages", headers=h(OWNER)).json() if x["id"] == t["id"]]
    assert open_["waiting_for"]["for"] == OWNER and open_["waiting_for"]["read_at"] is None
    assert inbox(mine)["for_you"] == [("answer", "No")]
    assert code(client.post(f"{case}/messages/{t['id']}/state", json={"state": "resolved"}, headers=his)) == "THREAD_NOT_YOURS"


def test_a_refused_close_leaves_nothing_behind(client, case, agent, say):  # noqa: F811
    t = say(agent("extractor"), "one")
    assert say(agent("reviewer"), "closing it", reply_to=t["id"], resolve=True) == "THREAD_NOT_YOURS"
    assert len(client.get(f"{case}/messages", headers=h(OWNER)).json()[0]["messages"]) == 1
    who = agent("extractor")
    assert say(who, "Ana said yes", reply_to=t["id"], relayed=True, resolve=True) == "INVALID_MESSAGE"


def test_bulk_review_refuses_anothers_words_before_touching_anything(client, case, agent, say):  # noqa: F811
    client.post(f"{case}/share", json={"email": BRUNO, "role": "editor"}, headers=h(OWNER))
    his = agent("tracer", BRUNO)
    t = say(his, "ok?", to="person")
    relay = say(his, "Bruno said yes", reply_to=t["id"], relayed=True)["messages"][1]["id"]
    role = client.post(f"{case}/annotations", headers=his, json={"kind": "role", "targets": ["A:1"], "value": {"role": "mule"}}).json()["id"]
    r = client.post(f"{case}/annotations/status", json={"ids": [role, relay], "status": "confirmed"}, headers=h(OWNER))
    assert code(r) == "NOT_YOUR_WORDS"
    assert [a["status"] for a in client.get(f"{case}/annotations?kind=role", headers=h(OWNER)).json()] == ["suggested"]


def test_a_position_is_on_the_version_its_author_read(client, case, agent, say, inbox):  # noqa: F811
    maker, second, critic = agent("tracer"), agent("extractor"), agent("reviewer")
    doc = _doc(client, case, maker, "Trace")
    _version(client, case, second, doc, "v2", expected_version=1)
    post = lambda **b: client.post(f"{case}/messages", json={"text": "x", "target": doc["id"], "stance": "disagree", **b}, headers=critic)  # noqa: E731
    assert code(post()) == "EXPECTED_VERSION_REQUIRED" and code(post(item_version=1)) == "ITEM_CHANGED"
    assert post(item_version=2).status_code == 201
    assert inbox(second)["for_you"] == [("disagreement", "Trace")]  # whoever wrote v2
    assert inbox(maker)["for_you"] == []


def test_a_position_in_a_thread_older_than_the_first_version_counts(client, case, agent, say):  # noqa: F811
    query = client.post(f"{case}/items", headers=h(OWNER), json={"kind": "document", "subkind": "link", "title": "Link"}).json()
    assert query["current_version"] == 0
    t = say(h(OWNER), "what is this?", target=query["id"])
    _version(client, case, h(OWNER), query, "https://example.com")
    say(h(OWNER), "wrong page", reply_to=t["id"], stance="disagree", item_version=1)
    history = client.get(f"{case}/items/{query['id']}/history", headers=h(OWNER)).json()
    assert [(p["stance"], p["item_version"]) for p in history["positions"]] == [("disagree", 1)]


def test_what_happens_later_does_not_change_how_it_was_decided(client, case, agent, say):  # noqa: F811
    who = agent("extractor")
    source = _doc(client, case, who)
    report = _doc(client, case, who, "Report", based_on=[{"item_id": source["id"]}])
    t = say(h(OWNER), "sure?", target=report["id"])
    client.post(f"{case}/messages/{t['id']}/state", json={"state": "resolved"}, headers=h(OWNER))
    _version(client, case, who, source, "v2")
    check = lambda v: client.post(f"{case}/items/{report['id']}/check-sources", headers=h(OWNER),  # noqa: E731
                                  json={"sources": [{"item_id": source["id"], "version": v}]})
    assert code(check(1)) == "ITEM_CHANGED" and check(2).status_code == 200
    client.post(f"{case}/items/{report['id']}/pin", json={}, headers=h(OWNER))
    d = client.post(f"{case}/decisions", headers=h(OWNER), json={"outcome_label": "Report", "rationale": "enough"}).json()["decisions"][-1]
    story = lambda: client.get(f"{case}/decisions/{d['id']}/story", headers=h(OWNER)).json()  # noqa: E731
    before = story()
    assert before["checks"]["outdated"] == [] and before["checks"]["open_threads"] == []
    _version(client, case, who, source, "v3")
    check(3)
    say(h(OWNER), "or not?", reply_to=t["id"])  # opens it again
    assert story() == before


def test_a_live_version_is_only_for_an_item_without_one(client, case, agent):  # noqa: F811
    source = _doc(client, case, h(OWNER))
    r = client.post(f"{case}/items", headers=h(OWNER), json={
        "kind": "note", "subkind": "free", "title": "n", "content": "x", "based_on": [{"item_id": source["id"], "version": 0}]})
    assert code(r) == "INVALID_SOURCE"


def test_a_thread_has_a_title_and_keeps_who_answers_whom(client, case, agent, say):  # noqa: F811
    reviewer, kyc = agent("reviewer"), agent("kyc")
    t = say(reviewer, "The register shows another tax id", title="  One   owner? ")
    assert (t["title"], t["messages"][0]["parent"]) == ("One owner?", None)
    a = say(kyc, "The bank file has one person", reply_to=t["id"])["messages"][1]
    b = say(reviewer, "The register wins", reply_to=a["id"])
    assert [m["parent"] for m in b["messages"]] == [None, t["id"], a["id"]]
    asked = say(h(OWNER), "Write both facts", reply_to=a["id"])
    assert asked["waiting_for"]["who"] == "kyc"  # she answered kyc, not whoever opened the thread
    assert say(kyc, "Done", reply_to=asked["messages"][-1]["id"])["waiting_for"]["who"] == "reviewer"
    assert say(kyc, "x", reply_to=t["id"], title="no") == "INVALID_MESSAGE"
    assert client.post(f"{case}/messages", json={"text": "x", "title": "t" * 121}, headers=h(OWNER)).status_code == 422


def test_answering_a_bystander_still_answers_the_question(client, case, agent, say):  # noqa: F811
    asker, other = agent("tracer"), agent("extractor")
    t = say(asker, "Count refunds apart?", to="person")
    aside = say(other, "The network does", reply_to=t["id"])["messages"][1]
    assert say(h(OWNER), "Then apart", reply_to=aside["id"])["waiting_for"]["who"] == "tracer"
