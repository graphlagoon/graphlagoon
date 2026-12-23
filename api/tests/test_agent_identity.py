"""One rule for "is it the same agent?" (``services/agent_identity``)."""

import pytest

from graphlagoon.services.agent_identity import answers_to, same_agent, with_nickname

ACTOR = {"token_id": "t", "name": "Claude Code"}


def test_a_nickname_is_part_of_the_name_and_fits_the_column():
    assert with_nickname(ACTOR, None) is ACTOR and with_nickname(ACTOR, " ") is ACTOR
    assert with_nickname(ACTOR, "extractor")["name"] == "Claude Code / extractor"
    assert len(with_nickname({"token_id": "t", "name": "c" * 100}, "n" * 40)["name"]) == 100
    for bad in ("a/b", "<b>", "x" * 41, "a\nb"):
        with pytest.raises(ValueError):
            with_nickname(ACTOR, bad)


def test_without_nicknames_an_agent_is_its_token_as_before():
    assert same_agent(ACTOR, "t", "Claude Code") and same_agent(ACTOR, "t", None)
    assert not same_agent(ACTOR, "other", "Claude Code") and not same_agent(None, "t", None)
    assert not same_agent(ACTOR, None, None)
    assert not same_agent(with_nickname(ACTOR, "x"), "t", "Claude Code / y")


def test_who_answers_to_an_address():
    named = "Claude Code / extractor"
    assert all(answers_to(named, a) for a in (named, "extractor", "Claude Code"))
    assert not answers_to(named, "Claude Code / reviewer") and not answers_to(named, "reviewer")
    assert answers_to("Claude Code", named) and not answers_to("Claude", named)
    assert not answers_to(None, named) and not answers_to(named, None)
