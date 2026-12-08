"""What an INCREMENTAL reindex must leave behind when a skill moves, changes, or goes away.

Each test builds a small index in its own scratch collection on the suite's ephemeral
owner, changes the discovered skill set the way a real event would, reindexes without
`force`, and reads the stored points back. The embedder is a deterministic fake: these
tests are about which points exist and what their payloads say, not about vectors.
"""
import os

import pytest

from skill_search import server

DESC = "Deploys the web app to production. Use when shipping a release"


def _skill(name, scope="personal", path=None, desc=DESC, body="Body text."):
    return {"name": name, "description": desc, "body": body, "scope": scope,
            "path": path or f"/skills/{name}/SKILL.md"}


@pytest.fixture
def index(monkeypatch):
    """The mutable list of skills discovery will report, wired to a scratch collection."""
    collection = f"incremental_reindex_test_{os.getpid()}"
    skills = []
    monkeypatch.setattr(server, "discover_skills", lambda: [dict(s) for s in skills])
    monkeypatch.setattr(server, "COLLECTION", collection)
    monkeypatch.setattr(server, "embed_batch",
                        lambda texts: [[float(len(t) % 7 + 1)] + [0.0] * 383 for t in texts])
    monkeypatch.setattr(server, "_write_next_skills_sidecar", lambda s: None)
    monkeypatch.setattr(server, "_write_manifest", lambda n: None)
    yield skills
    try:
        server._qdrant.delete_collection(collection)
    except Exception:
        pass


def _payloads(name=None):
    """Stored payloads, optionally of one skill."""
    points, offset = [], None
    while True:
        page, offset = server._qdrant.scroll(server.COLLECTION, limit=256, offset=offset)
        points += [p["payload"] for p in page]
        if offset is None:
            break
    return [p for p in points if name is None or p["name"] == name]


def _names():
    return {p["name"] for p in _payloads()}


# --- a payload field that drifts while the embedded text stays the same ------

def test_a_moved_skill_gets_its_new_path_without_a_content_change(index):
    """A plugin update moves every skill to a new version folder with the SKILL.md
    byte-identical. The stored `path` is what get_skill and the consult sieve hand out, so
    it has to follow the move even though nothing needs re-embedding for its text."""
    index.append(_skill("plug:mover", scope="plugin", path="/cache/plug/1.0.0/skills/mover/SKILL.md"))
    server.build_index(force=True)

    index[0]["path"] = "/cache/plug/1.1.0/skills/mover/SKILL.md"
    server.build_index()

    base = [p for p in _payloads("plug:mover") if p["kind"] == "base"]
    assert [p["path"] for p in base] == ["/cache/plug/1.1.0/skills/mover/SKILL.md"]


def test_an_edited_description_reaches_every_trigger_point(index):
    """A trigger point carries the skill's description, and search returns the description
    of whichever point ranks best. A trigger whose own phrase did not change still has to
    carry the new description, or the menu shows the old one."""
    index.append(_skill("deployer"))
    server.build_index(force=True)
    assert len([p for p in _payloads("deployer") if p["kind"] == "trigger"]) >= 2

    edited = DESC + ". Also covers database migrations for the app"
    index[0]["description"] = edited
    server.build_index()

    assert {p["description"] for p in _payloads("deployer")} == {edited}


def test_an_unchanged_index_embeds_nothing(index):
    """The payload comparison must not cost the incremental guarantee: a second build over
    the same skills re-embeds no point."""
    index.extend([_skill("one"), _skill("ext:two", scope="plugin")])
    server.build_index(force=True)

    again = server.build_index()

    assert again["embedded"] == 0 and again["deleted"] == 0
    assert again["skipped"] == again["points"] > 0
