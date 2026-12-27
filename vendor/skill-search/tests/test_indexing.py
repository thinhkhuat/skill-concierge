"""Tests for server's indexing logic. The pure-logic tests run offline; the
end-to-end test (marked `integration`) actually embeds + indexes via the
default service-free tier and is skipped unless run explicitly."""

import json
import os
import time
import uuid

import pytest

from skill_search import skills_discovery as sd
from skill_search import server   # conftest pins embedded/offline config before this import


# --- pure helpers (offline) ----------------------------------------------

def test_point_id_is_valid_uuid_stable_and_unique():
    a, b = server._point_id("foo"), server._point_id("foo")
    assert a == b                      # stable -> reindex upserts, not dupes
    uuid.UUID(a)                       # valid UUID (Qdrant rejects raw md5 hex)
    assert server._point_id("bar") != a


def test_content_hash_deterministic():
    assert server._content_hash("x") == server._content_hash("x")
    assert server._content_hash("x") != server._content_hash("y")


def test_disk_signature_is_content_not_mtime(tmp_path, monkeypatch):
    d = tmp_path / "p" / "sk"
    d.mkdir(parents=True)
    f = d / "SKILL.md"
    f.write_text("---\nname: sk\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "p"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    monkeypatch.setattr(server, "META_PATH", tmp_path / "meta.json")

    assert server._disk_signature()["count"] == 1
    assert server._staleness_warning() is not None        # no manifest yet
    server._write_manifest(1)
    assert server._staleness_warning() is None            # fresh
    import os
    os.utime(f, (1, 1))                                   # mtime-only touch, content UNCHANGED
    server.invalidate_staleness_cache()
    assert server._staleness_warning() is None            # ROOT-CAUSE FIX: mtime move must NOT false-flag stale
    f.write_text("---\nname: sk\ndescription: d\n---\nCHANGED")   # a real content change
    server.invalidate_staleness_cache()
    assert server._staleness_warning() is not None        # real drift IS still detected


def test_trigger_phrases_body_on_adds_and_dedupes(monkeypatch):
    monkeypatch.setattr(server, "SKILL_BODY_TRIGGERS", True)
    s = {
        "name": "x",
        "description": "does alpha things when the user needs alpha",
        "body_triggers": [
            "does alpha things when the user needs alpha",   # dup of description
            "a totally new body-derived trigger phrase",
        ],
    }
    phrases = server._trigger_phrases(s)
    assert "a totally new body-derived trigger phrase" in phrases
    assert phrases.count("does alpha things when the user needs alpha") == 1


def test_trigger_phrases_body_off_is_description_only(monkeypatch):
    monkeypatch.setattr(server, "SKILL_BODY_TRIGGERS", False)
    s = {
        "name": "x",
        "description": "does alpha things when the user needs alpha",
        "body_triggers": ["a totally new body-derived trigger phrase"],
    }
    assert server._trigger_phrases(s) == server._split_phrases(s["description"])


def test_trigger_phrases_combined_cap_respects_trig_max(monkeypatch):
    monkeypatch.setattr(server, "SKILL_BODY_TRIGGERS", True)
    desc = ". ".join(f"description phrase number {i}" for i in range(20))
    s = {"name": "x", "description": desc,
         "body_triggers": ["a totally new body-derived trigger phrase"]}
    assert len(server._trigger_phrases(s)) <= server._TRIG_MAX


# --- ADR-0074: exclusion sentences never become positive triggers -------

def test_split_phrases_drops_not_for_exclusion_sentence(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    desc = "Plan roadmaps and phases. Not for casual browsing or quick edits."
    out = server._split_phrases(desc)
    assert "Plan roadmaps and phases" in out
    assert not any("not for" in p.lower() for p in out)
    assert not any("casual browsing" in p.lower() for p in out)


def test_split_phrases_drops_do_not_use_exclusion_sentence(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    desc = "Do NOT use for casual chit chat. Plan roadmaps across teams properly now."
    out = server._split_phrases(desc)
    assert not any("chit chat" in p.lower() for p in out)
    assert any("plan roadmaps across teams" in p.lower() for p in out)


def test_split_phrases_flag_off_keeps_exclusion_sentence_byte_identical():
    """No monkeypatch: SKILL_DECLARED_TRIGGERS ships OFF by default (v0.55.0), so this
    covers the actual default, not merely an explicit override."""
    assert server.SKILL_DECLARED_TRIGGERS is False
    desc = "Plan roadmaps and phases. Not for casual browsing or quick edits."
    out = server._split_phrases(desc)
    assert any("not for casual browsing" in p.lower() for p in out)


# --- ADR-0074: declared list-form when_to_use trigger phrases -----------
# The flag ships OFF by default (v0.55.0); every test below that means to exercise
# the qualifying-list rule itself (as opposed to the flag-off short-circuit) turns
# it on explicitly.

def test_declared_trigger_phrases_from_qualifying_list(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    s = {"name": "x", "description": "does alpha", "when_to_use_items": [
        "setting up a new alpha pipeline", "debugging a failing alpha run",
        "auditing alpha coverage"]}
    out = server._declared_trigger_phrases(s)
    assert out == ["setting up a new alpha pipeline", "debugging a failing alpha run",
                   "auditing alpha coverage"]


def test_declared_trigger_phrases_min_two_words_honored(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    s = {"name": "x", "description": "d", "when_to_use_items": [
        "alpha", "setting up alpha", "debugging alpha", "auditing alpha"]}
    out = server._declared_trigger_phrases(s)
    # the single-word item is dropped; every 2+-word item survives, in order
    assert out == ["setting up alpha", "debugging alpha", "auditing alpha"]


def test_declared_trigger_phrases_capped_at_declared_trig_max(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    items = [f"do alpha task {i}" for i in range(20)]
    s = {"name": "x", "description": "d", "when_to_use_items": items}
    out = server._declared_trigger_phrases(s)
    assert len(out) == server.DECLARED_TRIG_MAX == 8


def test_declared_trigger_phrases_below_min_items_yields_none(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    s = {"name": "x", "description": "d",
         "when_to_use_items": ["setting up alpha", "debugging alpha"]}   # only 2
    assert server._declared_trigger_phrases(s) == []


def test_declared_trigger_phrases_median_too_long_yields_none(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    # Median item length > 5 words: this is a body outline, not trigger phrases.
    s = {"name": "x", "description": "d", "when_to_use_items": [
        "the user needs to configure the whole pipeline end to end",
        "the operator wants a full audit of every alpha stage",
        "a teammate is debugging a subtle alpha regression today"]}
    assert server._declared_trigger_phrases(s) == []


def test_declared_trigger_phrases_flag_off_yields_none():
    """No monkeypatch: covers the actual default (OFF, v0.55.0)."""
    assert server.SKILL_DECLARED_TRIGGERS is False
    s = {"name": "x", "description": "d", "when_to_use_items": [
        "setting up alpha", "debugging alpha", "auditing alpha"]}
    assert server._declared_trigger_phrases(s) == []


def test_declared_phrases_never_evict_curated_or_description_slots(monkeypatch):
    """Declared phrases get their OWN budget, layered AFTER the base cap — they can
    only ADD slots, never displace a curated/description/body phrase already there."""
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    monkeypatch.setattr(server, "SKILL_BODY_TRIGGERS", False)
    monkeypatch.setattr(server, "SKILL_LLM_TRIGGERS", False)
    monkeypatch.setattr(server, "_curated_phrases", lambda name: ["a top curated phrase here"])
    desc = ". ".join(f"description phrase number {i}" for i in range(20))   # overflows _TRIG_MAX
    s = {"name": "x", "description": desc, "when_to_use_items": [
        "setting up alpha now", "debugging alpha issues", "auditing alpha logs"]}
    base = server._trigger_phrases({"name": "x", "description": desc,
                                    "when_to_use_items": []})
    with_declared = server._trigger_phrases(s)
    # every base-layer slot survives untouched
    assert with_declared[:len(base)] == base
    # the declared phrases are ADDED, on top of the base cap
    assert "setting up alpha now" in with_declared
    assert len(with_declared) == server._TRIG_MAX + 3


def test_declared_phrases_deduped_and_order_preserved(monkeypatch):
    monkeypatch.setattr(server, "SKILL_DECLARED_TRIGGERS", True)
    s = {"name": "x", "description": "d", "when_to_use_items": [
        "setting up alpha now", "Setting Up Alpha Now", "debugging alpha issues"]}
    out = server._declared_trigger_phrases(s)
    assert out == ["setting up alpha now", "debugging alpha issues"]


def test_body_section_re_and_server_label_re_stay_aligned():
    # `skills_discovery._BODY_SECTION_RE` and `server._LABEL_RE` are hand-mirrored
    # (skills_discovery.py:60-69). Every label server._LABEL_RE recognizes must also
    # open a body decision-section; the ONLY body-side extra is "when to use" (which
    # only ever appears as a markdown header, never in a one-line description). If a
    # future edit desyncs them, this fails.
    shared = ["triggers", "trigger", "examples", "example",
              "use when", "also use", "use this skill"]
    for label in shared:
        assert server._LABEL_RE.match(f"{label}: x"), f"server._LABEL_RE lost {label!r}"
        assert sd._BODY_SECTION_RE.match(f"{label}: x"), f"_BODY_SECTION_RE lost {label!r}"
    # "when to use" is the one body-only label — present body-side, absent server-side.
    assert sd._BODY_SECTION_RE.match("when to use: x")
    assert not server._LABEL_RE.match("when to use: x")


def test_manifest_records_backend_and_dim(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "META_PATH", tmp_path / "meta.json")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    server._write_manifest(7)
    m = json.loads((tmp_path / "meta.json").read_text())
    assert m["indexed"] == 7
    assert m["dim"] == 384                                # from SKILL_VECTOR_SIZE
    assert m["backend"] == "fastembed"


# --- engine-build drift (long-lived server vs replaced venv) --------------
# A server keeps executing the engine it imported at start. When the venv engine is
# replaced under it, that server and every fresh process parse the same SKILL.md files
# with different parsers, so they derive different disk signatures from an UNCHANGED
# disk — and each reindex hands a false "disk changed" to the other side, forever.
# Recording the writer's build lets a reader tell "disk moved" from "different builds".

def test_manifest_records_engine_build(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "META_PATH", tmp_path / "meta.json")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    server._write_manifest(1)
    m = json.loads((tmp_path / "meta.json").read_text())
    assert m["engine"] == server._ENGINE_BUILD
    assert m["engine"] != "unknown"                       # real id, not the fail-open value


def test_engine_drift_only_on_real_mismatch(monkeypatch):
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    assert server._engine_drift({"engine": "bbbbbbbbbbbb"}) == "bbbbbbbbbbbb"
    assert server._engine_drift({"engine": "aaaaaaaaaaaa"}) is None
    # A manifest written before this field existed says nothing about the build. Guessing
    # drift there would reintroduce the very false alarm this exists to remove.
    assert server._engine_drift({}) is None
    # A sentinel on EITHER side identifies no build, so neither may be accused of drift —
    # doing so would demand a restart that fixes nothing.
    assert server._engine_drift({"engine": "unknown"}) is None
    monkeypatch.setattr(server, "_ENGINE_BUILD", "unknown")
    assert server._engine_drift({"engine": "bbbbbbbbbbbb"}) is None


def test_staleness_warning_blames_engine_not_disk_on_drift(tmp_path, monkeypatch):
    meta = tmp_path / "meta.json"
    # Signature deliberately bogus: on a build mismatch the comparison is meaningless,
    # so the disk must NOT be blamed even though the signatures differ.
    meta.write_text(json.dumps({"signature": {"count": 99, "hash": "nope"},
                                "engine": "bbbbbbbbbbbb"}))
    monkeypatch.setattr(server, "META_PATH", meta)
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    warn = server._staleness_warning()
    assert warn is not None
    assert "engine build" in warn                          # names the real cause
    assert "changed on disk" not in warn                   # the old false alarm is gone

    # Same bogus signature, SAME build -> this really is a disk change, and must say so.
    meta.write_text(json.dumps({"signature": {"count": 99, "hash": "nope"},
                                "engine": "aaaaaaaaaaaa"}))
    server.invalidate_staleness_cache()
    warn = server._staleness_warning()
    assert "changed on disk" in warn


def test_health_reports_drift_not_false_disk_changed(tmp_path, monkeypatch):
    """The acceptance criterion lives in health(), not just the search-time warning."""
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"indexed": 5, "indexed_at": 1.0,
                                "signature": {"count": 99, "hash": "nope"},
                                "engine": "bbbbbbbbbbbb"}))
    monkeypatch.setattr(server, "META_PATH", meta)
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    rep = server._health()
    # UNKNOWABLE across builds — must not be reported as a confirmed match (False).
    assert rep["stale"] is None
    assert rep["engine_build"] == {"running": "aaaaaaaaaaaa", "index_written_by": "bbbbbbbbbbbb"}
    joined = " ".join(str(i) for i in rep["issues"])
    assert "disk changed since last index" not in joined     # the false alarm is gone
    # This once asserted `"restart" in joined`, on the belief that a restart WAS the remedy.
    # It is the remedy for only one of the two states that produce drift, and not the one an
    # engine upgrade lands in; the engine can distinguish neither, so it now names no remedy
    # and routes to the component that holds the live-server evidence. Tightened, not relaxed:
    # the three tests below pin what the text may no longer claim.
    assert "doctor" in joined


# --- the drift remedy is CONDITIONAL, and the engine cannot resolve it -----
# A manifest built by another engine means one of two things, with OPPOSITE remedies:
# a live server is still on the old build (restart — a reindex just hands the mismatch
# back), or the manifest is simply left over from a previous release and no old server
# survives (reindex — it re-stamps the manifest and clears). An engine process can see
# neither case: it knows only its own build. Asserting either one is a coin flip that the
# post-upgrade path loses every time, since changing server.py necessarily changes the
# build id, so EVERY engine release hits the leftover-manifest case first.

def _drift_messages(tmp_path, monkeypatch):
    """The drift text from both emitters: search-time warning and health()."""
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"indexed": 5, "indexed_at": 1.0,
                                "signature": {"count": 99, "hash": "nope"},
                                "engine": "bbbbbbbbbbbb"}))
    monkeypatch.setattr(server, "META_PATH", meta)
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    return {
        "_staleness_warning": server._staleness_warning(),
        "_health": " ".join(str(i) for i in server._health()["issues"] if "engine" in str(i)),
    }


def test_drift_text_never_rules_out_a_reindex(tmp_path, monkeypatch):
    """'reindexing will not fix it' is false whenever no live server is on the old build —
    which is exactly the state every engine upgrade lands in."""
    for where, msg in _drift_messages(tmp_path, monkeypatch).items():
        assert "will not fix" not in msg.lower(), f"{where} rules out a remedy that often works"


def test_drift_text_never_orders_a_reindex_from_the_suspect_process(tmp_path, monkeypatch):
    """...and must not swing to the opposite error by ordering one either.

    These strings are read by the MODEL: `_staleness_warning` rides in every search_skills
    reply, and `_health` surfaces through the health() tool. The `reindex()` tool runs INSIDE
    this process — the one whose build is in question. Build ids are md5 hashes with no
    order, so a server cannot tell whether its own build is the newer or the older one. If it
    is the older one, reindexing from here re-embeds with the stale parser and re-stamps the
    manifest BACKWARD, flip-flopping against the session-start rebuild. Describing a reindex
    as something the deployment layer may do is fine; instructing one from here is not.
    """
    for where, msg in _drift_messages(tmp_path, monkeypatch).items():
        low = msg.lower()
        assert "run reindex" not in low, f"{where} orders a reindex from the suspect process"
        assert "call reindex" not in low, f"{where} orders a reindex from the suspect process"
        assert "reindex()" not in low or "do not" in low, f"{where} names the tool as an action"


def test_drift_text_never_asserts_a_live_old_server(tmp_path, monkeypatch):
    """The emitting process cannot see other processes, so it must not claim one exists —
    and must hand the decision to the component that CAN see them."""
    for where, msg in _drift_messages(tmp_path, monkeypatch).items():
        low = msg.lower()
        assert "is on a different build" not in low, f"{where} asserts an unobserved process"
        assert "is on an older build" not in low, f"{where} asserts an unobserved process"
        assert "doctor" in low, f"{where} does not route to the component holding the evidence"


# --- the running build is a FACT, published unconditionally ---------------
# Reporting `engine_build` only under drift makes it a drift FLAG, so the only way for a
# reader to learn which build a process runs is for something to already be wrong. doctor
# needs the build of a healthy process — it is the yardstick every live server is measured
# against — and it must not have to re-hash the engine itself to get it: a second copy of
# `_engine_build()`'s rule silently stops agreeing the day this one changes.

def test_health_always_reports_running_engine_build(tmp_path, monkeypatch):
    """No drift: `running` is still published, and `index_written_by` is None (not absent)."""
    meta = tmp_path / "meta.json"
    monkeypatch.setattr(server, "META_PATH", meta)
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    meta.write_text(json.dumps({"indexed": 5, "indexed_at": 1.0,
                                "signature": server._disk_signature(),
                                "engine": "aaaaaaaaaaaa"}))
    rep = server._health()
    assert rep["engine_build"] == {"running": "aaaaaaaaaaaa", "index_written_by": None}
    assert rep["stale"] is False                  # same build, same disk -> a real answer


def test_health_reports_running_build_even_without_a_manifest(tmp_path, monkeypatch):
    """Which build we run does not depend on an index existing. A fresh machine (no
    manifest) must still answer it, or doctor's yardstick vanishes exactly when the
    post-install checks need it most."""
    monkeypatch.setattr(server, "META_PATH", tmp_path / "absent.json")
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    rep = server._health()
    assert rep["engine_build"] == {"running": "aaaaaaaaaaaa", "index_written_by": None}


# --- pid -> build registry (what a LIVE server is actually running) -------
# Timestamps cannot answer this. setup.sh re-copies the engine on EVERY run, so file
# mtime/ctime move even when the bytes are identical, and any check that dates a server
# against them flags every live process after a routine, no-op re-run. The server knows
# its own build; having it say so turns an inference into a lookup.

def test_server_records_its_own_build_for_live_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "SERVER_RECORDS", tmp_path / "servers")
    monkeypatch.setattr(server, "_ENGINE_BUILD", "aaaaaaaaaaaa")
    before = time.time()
    path = server._record_server_build()
    after = time.time()
    rec = json.loads(path.read_text())
    assert rec["pid"] == os.getpid()
    assert rec["build"] == "aaaaaaaaaaaa"
    assert path.name == f"{os.getpid()}.json"
    # started_at anchors the record to THIS process: a recycled pid must not inherit it.
    # Bracketed by the call, not merely "close to now" — the loose form cannot fail.
    assert before <= rec["started_at"] <= after
    assert not list((tmp_path / "servers").glob("*.tmp")), "left a temp file behind"


def test_cli_paths_write_no_server_record(tmp_path, monkeypatch):
    """Only the long-lived server publishes a record. A CLI run dies immediately, so its
    record would be a lie the moment it lands — a dead pid claiming to run a build."""
    records = tmp_path / "servers"
    monkeypatch.setattr(server, "SERVER_RECORDS", records)
    monkeypatch.setattr(server, "_health", lambda: {"status": "ok"})
    monkeypatch.setattr(server.sys, "argv", ["skill-search", "--health"])
    with pytest.raises(SystemExit):
        server.main()
    assert not records.exists() or not list(records.glob("*.json"))


def test_server_build_record_never_raises(tmp_path, monkeypatch):
    """Best-effort by contract. This runs on the server's startup path, where an
    unwritable cache dir must cost a diagnostic, never the server."""
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory")
    monkeypatch.setattr(server, "SERVER_RECORDS", blocker / "servers")
    assert server._record_server_build() is None


# --- scope-bounded pruning (multi-session shared collection) --------------
# All sessions share one Qdrant collection. A reindex must only delete points in
# scopes it can actually see, or session A silently deletes session B's project
# skills and the two flip-flop the index forever.

def test_prunable_skips_foreign_project_scope():
    existing = {
        "mine":    ("h1", "project:/my/proj/.claude/skills", "p"),
        "theirs":  ("h2", "project:/their/proj/.claude/skills", "p"),
        "personal": ("h3", "personal", "p"),
    }
    desired = {}                       # nothing on disk -> everything "gone"
    visible = {"personal", "plugin", "project:/my/proj/.claude/skills"}

    prunable = server._prunable(existing, desired, visible)
    assert "mine" in prunable          # mine, visible, gone -> delete
    assert "personal" in prunable
    assert "theirs" not in prunable    # NOT mine -> never touch


def test_prunable_keeps_points_still_on_disk():
    existing = {"a": ("h1", "personal", "p")}
    desired = {"a": ("txt", "h1", {})}
    assert server._prunable(existing, desired, {"personal"}) == []


def test_prunable_treats_legacy_scopeless_points_as_prunable():
    """Points written before scope tagging carry no scope. They must remain
    prunable, else they linger forever and never get re-embedded with a scope."""
    existing = {"old": ("h1", None, "p")}
    assert server._prunable(existing, {}, {"personal"}) == ["old"]


def test_scope_change_forces_reembed():
    """A point whose scope changed must count as changed even if its text didn't,
    otherwise the one-time migration to scoped payloads never happens."""
    assert server._point_changed(("h1", "personal", "p"), "h1", "project:/x", "p") is True
    assert server._point_changed(("h1", "personal", "p"), "h1", "personal", "p") is False
    assert server._point_changed(("h1", "personal", "p"), "h2", "personal", "p") is True
    assert server._point_changed(None, "h1", "personal", "p") is True


# --- end-to-end (loads the embedder; opt-in) -----------------------------

@pytest.mark.integration
def _write_skill(root, name, desc, body="Body text.", when_items=None):
    """Minimal SKILL.md writer local to this file (test_discovery.py's `make_skill`
    only supports single-line when_to_use; this e2e test needs a real YAML list)."""
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    fm = f"---\nname: {name}\ndescription: {desc}\n"
    if when_items:
        fm += "when_to_use:\n" + "".join(f"  - {item}\n" for item in when_items)
    fm += "---\n" + body
    (d / "SKILL.md").write_text(fm)
    return d / "SKILL.md"


def test_end_to_end_build_search_incremental(tmp_path, monkeypatch):
    """Hermetic: builds over a small FIXTURE skill tree, never the operator's real
    ~/.claude catalog (see test_discover_skill_paths_never_leaves_tmp_root_by_default) —
    the prior version walked the real machine (thousands of skills, ~150s) and its
    `embedded == 0` incremental check flaked whenever a real skill changed mid-run.
    The fixture also exercises the exclusion-sentence drop (a "Not for" sentence) and
    the declared list-form when_to_use trigger phrases through the REAL embedder end
    to end.

    `embedded` counts POINTS, `indexed` counts SKILLS — they are equal only in the
    upstream one-vector-per-skill shape. This deployment layers MAX-pool trigger points
    on top of each base vector (ADR-0012/0016/0026), so embedded legitimately runs
    higher. Assert the invariant that holds either way."""
    personal = tmp_path / "personal"
    _write_skill(personal, "debug-helper",
                desc="Debug a failing test by tracing the stack. Not for writing new tests.",
                when_items=["Debugging a failing test", "Tracing a stack overflow",
                            "Isolating a flaky test"])
    _write_skill(personal, "plain-alpha", desc="Does plain alpha things for the user.")
    monkeypatch.setattr(sd, "SKILL_DIRS", [personal])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "no-plugins" / "**" / "SKILL.md"))

    stats = server.build_index(force=True)
    assert stats["indexed"] == 2
    assert stats["embedded"] >= stats["indexed"]

    hits = json.loads(server.search_skills("debug a failing test"))["results"]
    assert len(hits) > 0
    assert all("name" in h and "score" in h for h in hits)
    assert any(h["name"] == "debug-helper" for h in hits)

    again = server.build_index()                         # nothing changed
    # `embedded == 0` IS the incremental guarantee. `skipped` counts points, not skills,
    # so it cannot equal `indexed` under the trigger layer — and pinning it to the
    # earlier count would also break on any skill added mid-test.
    assert again["embedded"] == 0
    assert again["skipped"] >= stats["indexed"]


# --- borrowed-manifest freshness (shared-collection health from a non-project cwd) ------
# An MCP server whose cwd is not a project (Codex pins it to the plugin cache, ADR-0035)
# derives a manifest key nothing ever writes. Health must borrow the newest OTHER root's
# manifest for freshness instead of reporting "never indexed" against a fresh shared
# collection — and the staleness warning must go silent rather than advise a reindex
# under the phantom root. Staleness itself stays UNKNOWABLE (None): the borrowed
# signature belongs to another cwd.

def _meta_env(monkeypatch, tmp_path, own_key="phantom0"):
    meta_dir = tmp_path / "meta"
    meta_dir.mkdir()
    own = meta_dir / f"index_meta-{own_key}.json"
    monkeypatch.setattr(server, "META_PATH", own)
    return meta_dir, own


def test_health_borrows_newest_foreign_manifest(tmp_path, monkeypatch):
    import json as _json
    meta_dir, _own = _meta_env(monkeypatch, tmp_path)
    (meta_dir / "index_meta-aaaa1111.json").write_text(_json.dumps(
        {"indexed": 5, "indexed_at": 1000.0, "signature": "s1", "engine": server._ENGINE_BUILD}))
    (meta_dir / "index_meta-bbbb2222.json").write_text(_json.dumps(
        {"indexed": 7, "indexed_at": 2000.0, "signature": "s2", "engine": server._ENGINE_BUILD}))
    got = server._newest_foreign_manifest()
    assert got is not None
    m, key = got
    assert key == "bbbb2222" and m["indexed_at"] == 2000.0
    assert server._staleness_warning() is None          # freshness answered -> no wolf-cry


def test_health_no_manifest_anywhere_still_degrades(tmp_path, monkeypatch):
    _meta_env(monkeypatch, tmp_path)
    assert server._newest_foreign_manifest() is None
    w = server._staleness_warning()
    assert w is not None and "reindex" in w             # genuinely never-indexed machine


def test_own_manifest_still_wins_over_foreign(tmp_path, monkeypatch):
    import json as _json
    meta_dir, own = _meta_env(monkeypatch, tmp_path)
    own.write_text(_json.dumps(
        {"indexed": 3, "indexed_at": 500.0, "signature": "mine", "engine": server._ENGINE_BUILD}))
    (meta_dir / "index_meta-cccc3333.json").write_text(_json.dumps(
        {"indexed": 9, "indexed_at": 9000.0, "signature": "other", "engine": server._ENGINE_BUILD}))
    # _read_manifest (own key) is what health consults first; foreign is only the fallback
    assert server._read_manifest()["signature"] == "mine"
    got = server._newest_foreign_manifest()
    assert got is not None and got[1] == "cccc3333"     # helper skips the own file


# --- _staleness_warning() 60s TTL cache ------------------------------------

def _setup_staleness_fixture(tmp_path, monkeypatch):
    d = tmp_path / "p" / "sk"
    d.mkdir(parents=True)
    f = d / "SKILL.md"
    f.write_text("---\nname: sk\ndescription: d\n---\nv1")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "p"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    monkeypatch.setattr(server, "META_PATH", tmp_path / "meta.json")
    server._write_manifest(1)
    server.invalidate_staleness_cache()
    calls = {"n": 0}
    real_discover = server.discover_skills

    def counting_discover():
        calls["n"] += 1
        return real_discover()

    monkeypatch.setattr(server, "discover_skills", counting_discover)
    clock = [100.0]
    monkeypatch.setattr(server.time, "monotonic", lambda: clock[0])
    return f, calls, clock


def test_staleness_warning_reuses_cache_within_ttl(tmp_path, monkeypatch):
    f, calls, clock = _setup_staleness_fixture(tmp_path, monkeypatch)
    assert server._staleness_warning() is None
    assert calls["n"] == 1

    f.write_text("---\nname: sk\ndescription: d\n---\nv2")
    clock[0] = 100.0 + server._STALENESS_CACHE_TTL - 0.1
    assert server._staleness_warning() is None
    assert calls["n"] == 1


def test_staleness_warning_rescans_after_ttl_expiry(tmp_path, monkeypatch):
    f, calls, clock = _setup_staleness_fixture(tmp_path, monkeypatch)
    assert server._staleness_warning() is None
    assert calls["n"] == 1

    f.write_text("---\nname: sk\ndescription: d\n---\nv2")
    clock[0] = 100.0 + server._STALENESS_CACHE_TTL - 0.1
    assert server._staleness_warning() is None
    assert calls["n"] == 1

    clock[0] = 100.0 + server._STALENESS_CACHE_TTL
    warn = server._staleness_warning()
    assert warn is not None and "changed on disk" in warn
    assert calls["n"] == 2


def test_staleness_warning_explicit_invalidation_and_key_change(tmp_path, monkeypatch):
    f, calls, _clock = _setup_staleness_fixture(tmp_path, monkeypatch)
    assert server._staleness_warning() is None
    assert calls["n"] == 1

    f.write_text("---\nname: sk\ndescription: d\n---\nv2")
    server.invalidate_staleness_cache()
    warn = server._staleness_warning()
    assert warn is not None and "changed on disk" in warn
    assert calls["n"] == 2

    # Key change (different META_PATH) must also bypass the cached entry.
    other_meta = tmp_path / "other-meta.json"
    monkeypatch.setattr(server, "META_PATH", other_meta)
    warn2 = server._staleness_warning()
    assert warn2 is not None and "manifest missing" in warn2


def test_reindex_invalidates_staleness_cache(tmp_path, monkeypatch):
    f, calls, _clock = _setup_staleness_fixture(tmp_path, monkeypatch)
    assert server._staleness_warning() is None
    assert calls["n"] == 1

    f.write_text("---\nname: sk\ndescription: d\n---\nv2")
    # Stub build_index so this checks reindex()'s own finally invalidation directly.
    monkeypatch.setattr(server, "build_index", lambda force=False: {"indexed": 1})
    server.reindex()
    warn = server._staleness_warning()
    assert warn is not None and "changed on disk" in warn
    assert calls["n"] == 2

    # Failure inside build_index must still invalidate the cache via finally.
    def boom(force=False):
        raise RuntimeError("embedder down")

    monkeypatch.setattr(server, "build_index", boom)
    with pytest.raises(RuntimeError, match="embedder down"):
        server.reindex()
    assert server._staleness_warning() is not None
    assert calls["n"] == 3


def test_staleness_warning_concurrent_invalidation_does_not_repopulate(tmp_path, monkeypatch):
    _f, _calls, _clock = _setup_staleness_fixture(tmp_path, monkeypatch)
    real_discover = server.discover_skills
    hits = {"n": 0}

    def invalidating_discover():
        hits["n"] += 1
        if hits["n"] == 1:
            server.invalidate_staleness_cache()
        return real_discover()

    monkeypatch.setattr(server, "discover_skills", invalidating_discover)
    assert server._staleness_warning() is None
    assert hits["n"] == 1
    assert server._staleness_warning() is None
    assert hits["n"] == 2


def test_staleness_warning_error_fails_open_without_caching(tmp_path, monkeypatch):
    f, _calls, _clock = _setup_staleness_fixture(tmp_path, monkeypatch)
    real_discover = server.discover_skills
    state = {"fail": True}

    def flaky_discover():
        if state["fail"]:
            state["fail"] = False
            raise OSError("transient disk error")
        return real_discover()

    monkeypatch.setattr(server, "discover_skills", flaky_discover)
    f.write_text("---\nname: sk\ndescription: d\n---\nv2")
    assert server._staleness_warning() is None
    warn = server._staleness_warning()
    assert warn is not None and "changed on disk" in warn


def test_the_suite_never_points_at_the_operators_chain_sidecar(tmp_path):
    """build_index() writes this file, so every test gets its own copy (conftest)."""
    own = tmp_path / "next-skills.json"
    assert server.NEXT_SKILLS_PATH == own
    assert os.environ["SKILL_CONCIERGE_NEXT_SKILLS"] == str(own)     # subprocesses inherit it
