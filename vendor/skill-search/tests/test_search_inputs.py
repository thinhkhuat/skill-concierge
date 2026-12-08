"""search_skills with a query that says nothing.

A blank query still embeds to SOME vector (under an EmbeddingGemma model it becomes the bare
task prefix), and the nearest neighbours of that vector come back ranked and scored like a
real answer. The store and embedder are faked: these tests are about what is asked of them.
"""
import json

import pytest

from skill_search import server


@pytest.fixture
def rig(monkeypatch):
    """Embed calls made, with a store that always has one row to hand back."""
    embedded = []

    def embed_queries(texts):
        embedded.append(list(texts))
        return [[0.0] for _ in texts]

    row = {"id": "noise", "hits": [{"id": "noise", "score": 0.41,
                                    "payload": {"name": "noise", "description": "d", "scope": "personal"}}]}
    monkeypatch.setattr(server, "embed_queries", embed_queries)
    monkeypatch.setattr(server._qdrant, "query_groups", lambda *a, **k: [row])
    monkeypatch.setattr(server, "_staleness_warning", lambda: None)
    monkeypatch.setattr(server, "_blocked", lambda name: False)
    return embedded


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_a_blank_query_is_refused_and_nothing_is_embedded(rig, blank):
    out = json.loads(server.search_skills(blank))

    assert "error" in out and "results" not in out
    assert rig == []


def test_a_blank_query_with_real_phrasings_searches_the_phrasings_only(rig):
    out = json.loads(server.search_skills(" ", ["deploy a web app", ""]))

    assert [r["name"] for r in out["results"]] == ["noise"]
    assert rig == [["deploy a web app"]]


def test_a_real_query_is_still_embedded_first_with_its_extra_phrasings(rig):
    out = json.loads(server.search_skills("ship a release", ["deploy a web app"]))

    assert rig == [["ship a release", "deploy a web app"]]
    assert out["queries"] == ["ship a release", "deploy a web app"]
