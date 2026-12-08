"""What an INCREMENTAL reindex must leave behind when a skill moves, changes, or goes away.

Each test builds a small index in its own scratch collection on the suite's ephemeral
owner, changes the discovered skill set the way a real event would, reindexes without
`force`, and reads the stored points back. The embedder is a deterministic fake: these
tests are about which points exist and what their payloads say, not about vectors.
"""
import json
import os
import shutil

import pytest

from skill_search import server
from skill_search import skills_discovery as sd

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


# --- points whose owning scope can never be reindexed again ----------------

def test_points_of_a_removed_catalog_alias_are_pruned(index, tmp_path, monkeypatch):
    """`catalogs.py remove <alias>` tells the operator the alias's points prune at the next
    reindex (ADR-0031). Removing the alias also removes its scope from the visible set, and
    the prune rule only ever deleted points in a VISIBLE scope, so they stayed forever."""
    root = tmp_path / "catalog"
    root.mkdir()
    config = tmp_path / "catalog-roots.json"
    config.write_text(json.dumps({"gone": {"path": str(root)}}))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", config)
    index.extend([_skill("gone:demo", scope="catalog:gone"), _skill("stays")])
    server.build_index(force=True)
    assert _names() == {"gone:demo", "stays"}

    config.write_text("{}")          # the operator removed the alias
    del index[0]                     # ...so discovery no longer reports its skills
    stats = server.build_index()

    assert _names() == {"stays"}
    assert stats["deleted"] > 0


@pytest.mark.parametrize("config_text", [
    None,                 # the alias is still configured; only its folder is missing
    "{ this is not json",  # the config cannot be read at all
])
def test_a_catalog_that_is_only_unreadable_keeps_its_points(index, tmp_path, monkeypatch, config_text):
    """An alias the config still names (folder moved, drive unmounted) or a config that
    cannot be parsed says nothing about the operator's intent. Deleting tens of thousands
    of points on that would be a re-embed bill for a typo, so those points stay."""
    root = tmp_path / "catalog"
    root.mkdir()
    config = tmp_path / "catalog-roots.json"
    config.write_text(json.dumps({"away": {"path": str(root)}}))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", config)
    index.extend([_skill("away:demo", scope="catalog:away"), _skill("stays")])
    server.build_index(force=True)

    shutil.rmtree(root)
    if config_text is not None:
        config.write_text(config_text)
    del index[0]
    server.build_index()

    assert _names() == {"away:demo", "stays"}


def test_points_of_a_deleted_project_are_pruned_and_of_a_live_one_are_not(index, tmp_path):
    """A project skill belongs to the session working in that project, so another session
    must leave it alone. Once the project folder itself is gone (a removed worktree), no
    session can ever own that scope again and its points are unreachable garbage."""
    project_skills = tmp_path / "worktree" / ".claude" / "skills"
    project_skills.mkdir(parents=True)
    index.extend([_skill("proj-skill", scope=f"project:{project_skills}"), _skill("stays")])
    server.build_index(force=True)

    del index[0]                     # this session works elsewhere: the skill is not ours
    server.build_index()
    assert _names() == {"proj-skill", "stays"}        # a live foreign project: untouched

    shutil.rmtree(tmp_path / "worktree")
    server.build_index()
    assert _names() == {"stays"}


def test_a_project_root_this_process_may_not_read_is_not_called_orphaned(tmp_path):
    """A sandboxed reindex gets "permission denied" for another project's folder. That is
    not "the folder is gone", and pruning on it would delete a live session's points."""
    locked = tmp_path / "locked"
    (locked / "project" / ".claude" / "skills").mkdir(parents=True)
    scope = f"project:{locked / 'project' / '.claude' / 'skills'}"
    locked.chmod(0o000)
    try:
        if os.access(locked, os.X_OK):
            pytest.skip("this user can traverse a mode-000 directory (root)")
        assert sd.orphaned_scopes({scope}) == set()
    finally:
        locked.chmod(0o700)


def test_machine_wide_scopes_are_never_orphaned(tmp_path):
    """Only a removed catalog alias and a deleted project root qualify. A harness scope
    whose flag is off in THIS session may be on in another one."""
    gone = tmp_path / "gone"
    assert sd.orphaned_scopes({"personal", "plugin", "codex-plugin", "omp-managed",
                               "claude-synced", None, f"zcode-project:{gone}"}) \
        == {f"zcode-project:{gone}"}


# --- a run that fails part-way ---------------------------------------------

def test_a_deleted_skill_is_pruned_even_when_embedding_the_rest_fails(index, monkeypatch):
    """Deleting a point needs no embedder. With the delete placed after the embed loop, an
    embedder outage kept every deleted skill searchable for as long as the outage lasted."""
    index.extend([_skill("keeper"), _skill("goner")])
    server.build_index(force=True)

    index.pop()                                  # `goner` was deleted from disk
    index.append(_skill("newcomer"))             # ...and a new skill needs embedding
    calls = []

    def embedder_down(texts):
        calls.append(len(texts))
        raise RuntimeError("embedder down")

    monkeypatch.setattr(server, "embed_batch", embedder_down)
    with pytest.raises(RuntimeError, match="embedder down"):
        server.build_index()

    assert calls                                 # the failure really happened mid-run
    assert _names() == {"keeper"}
