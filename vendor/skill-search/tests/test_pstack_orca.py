"""The curated live pstack-orca source, and Claude's plugin off-switch reaching every harness's
plugin cache (ADR-0102). Everything runs on fixtures: a fake resolver script stands in for
`~/.local/bin/pstack-orca-root`, so no test reads the operator's Orca plugins."""

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from skill_search import pstack_orca, server
from skill_search import skills_discovery as sd


def _fake_embed(texts):
    """Bag-of-words hashed into the suite's 384 dimensions: shared words mean closer vectors."""
    out = []
    for text in texts:
        v = [0.0] * 384
        for word in "".join(c if c.isalnum() else " " for c in text.lower()).split():
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 384] += 1.0
        v[0] += 0.001
        out.append(v)
    return out


def _skill_file(folder: Path, name: str, desc: str = "d", body: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "SKILL.md"
    f.write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n"
                 f"{body or f'body of {name}'}\n")
    return f


def _codex_cache(tmp_path, monkeypatch, *plugins):
    """A Codex plugin cache holding one skill per `plugin@marketplace` named."""
    cache = tmp_path / "codex-home" / "plugins" / "cache"
    for key in plugins:
        plug, mkt = key.split("@")
        _skill_file(cache / mkt / plug / "1.0.0" / "skills" / f"{plug}-skill", f"{plug}-skill")
    monkeypatch.setattr(sd, "CODEX_PLUGIN_GLOB", str(cache / "**" / "skills" / "*" / "SKILL.md"))
    return cache


def _claude_settings(tmp_path, monkeypatch, enabled: dict):
    f = tmp_path / "claude-settings" / "settings.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"enabledPlugins": enabled}))
    monkeypatch.setattr(sd, "CLAUDE_SETTINGS_JSON", f)


# --- the Claude off-switch reaches every plugin cache ----------------------

def test_plugin_switched_off_in_claude_is_left_out_of_a_codex_cache(tmp_path, monkeypatch):
    _codex_cache(tmp_path, monkeypatch, "pstack@pstack-claude", "kept@mkt")
    _claude_settings(tmp_path, monkeypatch,
                     {"pstack@pstack-claude": False, "kept@mkt": True})
    names = {s["name"] for s in sd.discover_skills()}
    assert "pstack:pstack-skill" not in names
    assert "kept:kept-skill" in names


def test_a_project_layer_that_re_enables_the_plugin_keeps_it(tmp_path, monkeypatch):
    _codex_cache(tmp_path, monkeypatch, "pstack@pstack-claude")
    _claude_settings(tmp_path, monkeypatch, {"pstack@pstack-claude": False})
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)
    (proj / ".claude" / "settings.json").write_text(
        json.dumps({"enabledPlugins": {"pstack@pstack-claude": True}}))
    registry = tmp_path / "claude.json"
    registry.write_text(json.dumps({"projects": {str(proj): {}}}))
    monkeypatch.setattr(sd, "CLAUDE_PROJECTS_FILE", registry)
    assert "pstack:pstack-skill" in {s["name"] for s in sd.discover_skills()}


def test_off_switch_flag_zero_restores_the_whole_codex_cache(tmp_path, monkeypatch):
    _codex_cache(tmp_path, monkeypatch, "pstack@pstack-claude")
    _claude_settings(tmp_path, monkeypatch, {"pstack@pstack-claude": False})
    monkeypatch.setattr(sd, "SKILL_PLUGIN_DISABLE_EVERYWHERE", False)
    assert "pstack:pstack-skill" in {s["name"] for s in sd.discover_skills()}


def test_off_switch_reaches_an_omp_fused_directory(tmp_path, monkeypatch):
    cache = tmp_path / "omp-home" / ".omp" / "plugins" / "cache" / "plugins"
    _skill_file(cache / "pstack-claude___pstack___1.0.0" / "skills" / "arena", "arena")
    monkeypatch.setattr(sd, "OMP_PLUGIN_GLOB", str(cache / "**" / "skills" / "*" / "SKILL.md"))
    _claude_settings(tmp_path, monkeypatch, {"pstack@pstack-claude": False})
    assert not any(s["name"].endswith(":arena") for s in sd.discover_skills())


def test_palate_stays_indexed_while_a_switched_off_pstack_does_not(tmp_path, monkeypatch):
    """palate is on the owner's always-on list and Codex enables it: it is exempt (ADR-0102)."""
    cache = _codex_cache(tmp_path, monkeypatch, "palate@palate", "pstack@pstack-claude")
    _skill_file(cache / "palate" / "palate" / "1.0.0" / "skills" / "palate", "palate")
    _claude_settings(tmp_path, monkeypatch,
                     {"palate@palate": False, "pstack@pstack-claude": False})
    names = {s["name"] for s in sd.discover_skills()}
    assert "palate:palate" in names
    assert "pstack:pstack-skill" not in names


# --- the curated live source ----------------------------------------------

# The allowlist as ordered (not read from the module under test).
ORDERED_PRINCIPLES = [f"principle-{n}" for n in (
    "attack-the-premise", "boundary-discipline", "build-the-lever",
    "encode-lessons-in-structure", "exhaust-the-design-space", "experience-first",
    "explain-the-number", "fix-root-causes", "foundational-thinking", "guard-the-context-window",
    "laziness-protocol", "make-operations-idempotent",
    "migrate-callers-then-delete-legacy-apis", "minimize-reader-load", "model-the-domain",
    "never-block-on-the-human", "outcome-oriented-execution", "prove-it-works",
    "redesign-from-first-principles", "separate-before-serializing-shared-state",
    "sequence-verifiable-units", "subtract-before-you-add",
    "test-behavior-not-implementation", "type-system-discipline")]
ORDERED_PLAYBOOKS = ["hillclimb", "eval", "perf-issue", "runtime-forensics", "trace-forensics",
                     "refactoring", "visual-parity", "prototype", "investigation",
                     "multi-phase-plan"]
ORDERED_WORKFLOWS = ["arena", "interrogate", "blast-radius", "statechart",
                     "create-formal-verification-skill", "create-verification-skill",
                     "benchmark-checklist", "correct", "how", "why", "teach", "reframe",
                     "sharpen", "in-your-own-words", "unslop", "no-comments", "figure-it-out"]
ORDERED = {f"pstack-orca:{n}" for n in ORDERED_PRINCIPLES + ORDERED_PLAYBOOKS + ORDERED_WORKFLOWS}

# Present upstream, never to be indexed.
DENIED_SKILLS = ["setup-pstack", "benny-orca-dispatch", "benny-setup", "samwise-garden",
                 "loom-inbox-ui", "engineering-lead-chase", "design-orca-bot", "make-bot-ui",
                 "publish-plugin", "wrap-api-as-plugin", "poteto-mode", "principle-brand-new"]
DENIED_PLAYBOOKS = ["babysit", "worktree-cleanup", "pause-safely", "session-pickup",
                    "authoring-a-skill", "autopilot-full", "autopilot-stack", "shipping",
                    "opening-a-pr", "autonomous-run", "bug-fix", "feature"]


# Short excerpts of upstream arena: the sentences the fleet rules rewrite, and as served.
ARENA_LINES = [
    "3. Pick the runners from the `arena runners` line in the pstack model configuration "
    "(`.pstack/models.json`), by default `fable high`, `opus high`, and `inherit-parent`. "
    "Families are `fable`, the other Claude models, and each other vendor's models.",
    "4. Give each candidate its own output location (a git worktree where possible, otherwise "
    "`/tmp/arena-<slug>/candidate-<n>/`).",
    "Spawn one judge from the `arena cross-judge pool` line in the pstack model configuration "
    "(`.pstack/models.json`), by default `opus high`, `inherit-parent`. The judge is never from "
    "the parent's vendor, and Fable counts as Claude for that check.",
]
SERVED_ARENA_LINES = [
    "3. Pick the runners from the `arena runners` line in `~/.config/pstack-orca/models.json`. "
    "If that file is missing or has no `arena runners` line, stop with an error; never default "
    "to `Fable`. Families are the Claude models and each other "
    "vendor's models; `Fable` is never a substitute.",
    "4. Give each candidate its own output location (a git worktree where possible, otherwise "
    "`$ORCA_CHAT_SCRATCH_DIR/arena-<slug>/candidate-<n>/`, quoted because it can hold spaces, "
    "never `/tmp`; stop with an error if that variable is unset).",
    "Spawn one judge from the `arena cross-judge pool` line in "
    "`~/.config/pstack-orca/models.json`. If that file is missing or has no "
    "`arena cross-judge pool` line, stop with an error instead of picking a default. The judge is never "
    "from the parent's vendor, and Fable counts as Claude for that check (`Fable` itself runs "
    "only on Thinh's explicit order).",
]


def _upstream(tmp_path) -> Path:
    """A fake pstack-orca snapshot under a hash-like directory name."""
    root = tmp_path / "plugins" / "posaune0423.pstack-orca" / "0badc0ffee"
    for n in ORDERED_PRINCIPLES + ORDERED_WORKFLOWS + DENIED_SKILLS:
        _skill_file(root / "skills" / n, n, desc=f"Apply when you need {n}.",
                    body="\n".join(ARENA_LINES) if n == "arena" else "")
    playbooks = root / "skills" / "poteto-mode" / "playbooks"
    playbooks.mkdir(parents=True, exist_ok=True)
    for n in ORDERED_PLAYBOOKS + DENIED_PLAYBOOKS:
        (playbooks / f"{n}.md").write_text(
            f"### {n.title()}\n\n**You own the {n} story.** Measure it, then act.\n\n"
            f"1. First step of {n}.\n")
    (root / "skills" / "poteto-mode" / "worker.md").write_text("worker rules\n")
    return root


def _resolver(tmp_path, monkeypatch, root=None, script=None) -> Path:
    """Point the source at a fake resolver that prints `root` (or runs `script`)."""
    cmd = tmp_path / "bin" / "pstack-orca-root"
    cmd.parent.mkdir(parents=True, exist_ok=True)
    cmd.write_text("#!/bin/sh\n" + (script or f"printf '%s\\n' '{root}'\n"))
    cmd.chmod(0o755)
    monkeypatch.setattr(pstack_orca, "ENABLED", True)
    monkeypatch.setattr(pstack_orca, "ROOT_CMD", str(cmd))
    return cmd


def _pstack(skills):
    return {s["name"]: s for s in skills if s["name"].startswith("pstack-orca:")}


def test_the_source_yields_exactly_the_allowlist(tmp_path, monkeypatch):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    found = _pstack(sd.discover_skills())
    assert set(found) == ORDERED
    assert {s["scope"] for s in found.values()} == {"catalog:pstack-orca"}


def test_a_playbook_gets_a_description_from_its_own_opening(tmp_path, monkeypatch):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    playbook = _pstack(sd.discover_skills())["pstack-orca:hillclimb"]
    assert playbook["description"] == "Hillclimb playbook. You own the hillclimb story. Measure it, then act."
    assert "First step of hillclimb." in playbook["body"]


def test_files_are_read_from_the_root_the_resolver_names_now(tmp_path, monkeypatch):
    root = _upstream(tmp_path)
    cmd = _resolver(tmp_path, monkeypatch, root)
    moved = root.with_name("f00df00d")
    root.rename(moved)
    cmd.write_text(f"#!/bin/sh\nprintf '%s\\n' '{moved}'\n")
    found = _pstack(sd.discover_skills())
    assert set(found) == ORDERED
    assert all(s["path"].startswith(str(moved)) for s in found.values())


def test_an_upstream_principle_outside_the_allowlist_is_reported(tmp_path, monkeypatch, caplog):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    with caplog.at_level("WARNING", logger="skill_search"):
        sd.discover_skills()
    assert "principle-brand-new" in caplog.text


def test_a_configured_catalogue_with_the_same_alias_wins(tmp_path, monkeypatch):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    mine = tmp_path / "mine"
    _skill_file(mine / "own-skill", "own-skill")
    cfg = tmp_path / "catalog-roots.json"
    cfg.write_text(json.dumps({"pstack-orca": {"path": str(mine)}}))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    assert set(_pstack(sd.discover_skills())) == {"pstack-orca:own-skill"}


# --- a resolver that is missing or broken ----------------------------------

@pytest.mark.parametrize("script", [
    "echo 'ERROR: pointer missing' >&2; exit 1\n",
    "printf '%s\\n' /nonexistent/pstack/root\n",
    "exit 0\n",
], ids=["non-zero", "folder-that-is-not-there", "prints-nothing"])
def test_a_failing_resolver_yields_no_source_and_one_note(tmp_path, monkeypatch, caplog, script):
    _resolver(tmp_path, monkeypatch, script=script)
    _skill_file(tmp_path / "claude-personal" / "mine", "mine")
    with caplog.at_level("WARNING", logger="skill_search"):
        first, second = sd.discover_skills(), sd.discover_skills()
    assert [s["name"] for s in first] == [s["name"] for s in second] == ["mine"]
    assert caplog.text.count("pstack-orca source skipped") == 1


def test_a_missing_resolver_is_noted_and_skipped(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(pstack_orca, "ENABLED", True)     # ROOT_CMD: the conftest's absent file
    with caplog.at_level("WARNING", logger="skill_search"):
        assert _pstack(sd.discover_skills()) == {}
    assert "no resolver at" in caplog.text


def test_a_hanging_resolver_is_cut_off(tmp_path, monkeypatch, caplog):
    _resolver(tmp_path, monkeypatch, script="exec sleep 30\n")
    monkeypatch.setattr(pstack_orca, "ROOT_TIMEOUT_S", 0.2)
    with caplog.at_level("WARNING", logger="skill_search"):
        assert _pstack(sd.discover_skills()) == {}
    assert "TimeoutExpired" in caplog.text


@pytest.fixture
def index(monkeypatch, tmp_path):
    """build_index() into a scratch collection on the suite's ephemeral owner, with a
    deterministic fake embedder. Yields a reader of the stored skill names."""
    monkeypatch.setattr(server, "COLLECTION", f"pstack_orca_test_{os.getpid()}_{tmp_path.name}")
    monkeypatch.setattr(server, "PROJECT_VOLUMES_PATH", tmp_path / "project-volumes.json")
    monkeypatch.setattr(server, "embed_batch", _fake_embed)
    monkeypatch.setattr(server, "_write_next_skills_sidecar", lambda s: None)
    monkeypatch.setattr(server, "_write_manifest", lambda n: None)
    cfg = tmp_path / "catalog-roots.json"       # a readable config naming no catalogue
    cfg.write_text("{}")
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)

    def names():
        points, offset = [], None
        while True:
            page, offset = server._qdrant.scroll(server.COLLECTION, limit=256, offset=offset)
            points += [p["payload"] for p in page]
            if offset is None:
                return {p["name"] for p in points}

    yield names
    server._qdrant.delete_collection(server.COLLECTION)


def test_a_resolver_outage_does_not_prune_the_indexed_rows(tmp_path, monkeypatch, index):
    cmd = _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    server.build_index()
    assert ORDERED <= index()
    cmd.write_text("#!/bin/sh\nexit 1\n")
    server.build_index()
    assert ORDERED <= index()


def test_a_resolver_that_recovers_between_two_reads_does_not_prune(tmp_path, monkeypatch, index):
    cmd = _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    server.build_index()
    good = cmd.read_text()
    flag = tmp_path / "failed-once"
    cmd.write_text(f"#!/bin/sh\n[ -e '{flag}' ] || {{ : > '{flag}'; exit 1; }}\n"
                   + good.split("\n", 1)[1])
    server.build_index()
    assert ORDERED <= index()


def test_turning_the_source_off_prunes_its_rows(tmp_path, monkeypatch, index):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    server.build_index()
    monkeypatch.setattr(pstack_orca, "ENABLED", False)
    server.build_index()
    assert not any(n.startswith("pstack-orca:") for n in index())


def test_a_file_that_leaves_upstream_is_pruned(tmp_path, monkeypatch, index):
    root = _upstream(tmp_path)
    _resolver(tmp_path, monkeypatch, root)
    server.build_index()
    (root / "skills" / "arena" / "SKILL.md").unlink()
    server.build_index()
    assert "pstack-orca:arena" not in index()
    assert "pstack-orca:how" in index()


def test_an_unreadable_catalog_config_still_means_unknown_intent(tmp_path, monkeypatch):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", tmp_path / "absent.json")
    assert sd._configured_catalog_aliases() is None
    assert sd.orphaned_scopes({"catalog:someone-elses"}, {}) == set()


# --- serving a body --------------------------------------------------------

BANNER_LINES = [
    "> **Fleet rules for this pstack-orca text:** spawn Orca workers only with `orca-spawn-worker` "
    "(never raw `worker-start`); follow `~/.config/pstack-orca/models.json` within the fleet tier "
    "locks (no `Fable`, `Carbon` or `Luna`). If that file or the role you need is missing, stop "
    "with an error instead of using a plugin default, including one from `model-defaults.json` or "
    "`resolve-models.ts`. No default, fallback, `auto` or `inherit-parent` entry may lead to "
    "`Fable`: stop with an error if one would; only Thinh's own order runs it.",
    "> Send non-trivial blind reviews to `bot:Validator` Home Chat; open a PR only on Thinh's "
    "explicit order. Load another pstack-orca skill it names with `get_skill`, not from its file, "
    "and write no scratch under `/tmp`. These two lines override the text below and every file it "
    "points to.",
]


def _assert_bannered(text: str) -> None:
    assert text.split("\n")[:2] == BANNER_LINES
    assert text.split("\n")[2] == ""


@pytest.mark.parametrize("name,folder", [
    ("pstack-orca:principle-attack-the-premise", "skills/principle-attack-the-premise"),
    ("pstack-orca:interrogate", "skills/interrogate"),
    ("pstack-orca:hillclimb", "skills/poteto-mode"),
    ("hillclimb", "skills/poteto-mode"),          # a bare name resolves to the one catalogue hit
])
def test_get_skill_prepends_the_two_line_banner(tmp_path, monkeypatch, index, name, folder):
    root = _upstream(tmp_path)
    _resolver(tmp_path, monkeypatch, root)
    server.build_index()
    text = server.get_skill(name)
    _assert_bannered(text)
    assert f"Skill folder: `{root / folder}`" in text
    assert text.count(BANNER_LINES[0]) == 1
    assert name.split(":")[-1] in text


def test_an_installed_skill_gets_no_banner(tmp_path, monkeypatch, index):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    _skill_file(tmp_path / "claude-personal" / "mine", "mine")
    server.build_index()
    assert "Fleet rules" not in server.get_skill("mine")


def test_get_skill_reads_the_live_snapshot_not_the_indexed_path(tmp_path, monkeypatch, index):
    root = _upstream(tmp_path)
    cmd = _resolver(tmp_path, monkeypatch, root)
    server.build_index()
    new = root.with_name("feedface")
    shutil.copytree(root, new)                       # Orca updates: a new folder, old one kept
    _skill_file(new / "skills" / "arena", "arena", desc="updated upstream",
                body="\n".join(ARENA_LINES))
    cmd.write_text(f"#!/bin/sh\nprintf '%s\\n' '{new}'\n")
    text = server.get_skill("pstack-orca:arena")
    assert "description: updated upstream" in text
    assert str(new / "skills" / "arena") in text


def test_get_skill_serves_nothing_stale_when_the_resolver_is_down(tmp_path, monkeypatch, index):
    cmd = _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    server.build_index()
    cmd.write_text("#!/bin/sh\nexit 1\n")
    assert "error" in json.loads(server.get_skill("pstack-orca:arena"))


def test_get_skill_refuses_what_the_allowlist_leaves_out(tmp_path, monkeypatch, index):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    server.build_index()
    assert "error" in json.loads(server.get_skill("pstack-orca:babysit"))
    assert "error" in json.loads(server.get_skill("pstack-orca:setup-pstack"))


def test_a_blocklisted_pstack_skill_stays_refused(tmp_path, monkeypatch, index):
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    blocked = tmp_path / "blocklist.json"
    blocked.write_text(json.dumps({"blocked": ["pstack-orca:arena"]}))
    monkeypatch.setattr(server, "_BLOCKLIST_PATH", blocked)
    assert "blocklist" in json.loads(server.get_skill("pstack-orca:arena"))["error"]


def test_nothing_is_ever_copied_or_linked_out_of_the_snapshot(tmp_path, monkeypatch, index):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))           # ~/.claude/…, ~/.agents/… would land here
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    server.build_index()
    for name in ("pstack-orca:arena", "pstack-orca:hillclimb", "arena"):
        for mode in ("symlink", "copy"):
            out = json.loads(server.materialize_skill(name, mode=mode))
            assert out["status"] == "error" and "get_skill" in out["error"]
        text = server.get_skill(name, materialize=True, target_dir=str(tmp_path / "target"))
        _assert_bannered(text)
        assert "Materialized: no" in text
    assert list(home.rglob("*")) == []
    assert not (tmp_path / "target").exists()
    assert not (tmp_path / "claude-personal").exists()
    assert not (tmp_path / "skills-ondemand").exists()


def test_a_bare_name_another_catalogue_answers_stays_unambiguous(tmp_path, monkeypatch, index):
    """`teach` and `prototype` also exist in on-demand catalogues; the built-in source must not
    turn a bare name that worked before into an ambiguity error."""
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    mine = tmp_path / "mine"
    _skill_file(mine / "teach", "teach", desc="the other teach")
    (tmp_path / "catalog-roots.json").write_text(json.dumps({"mine": {"path": str(mine)}}))
    server.build_index()
    text = server.get_skill("teach")
    assert "the other teach" in text and "Fleet rules" not in text
    assert "error" in json.loads(server.get_skill("playbooks"))
    out = json.loads(server.materialize_skill("teach", target_dir=str(tmp_path / "target")))
    assert out["status"] == "materialized" and out["name"] == "mine:teach"


# --- what a bot sees -------------------------------------------------------

def test_search_and_consult_show_pstack_orca_and_no_stale_pstack_rows(tmp_path, monkeypatch, index):
    """The deployment story: an index already holds `pstack:*` rows from a Codex cache; the next
    reindex, with Claude's switch read, prunes them and offers the live source instead."""
    _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    _codex_cache(tmp_path, monkeypatch, "pstack@pstack-claude")
    monkeypatch.setattr(server, "_staleness_warning", lambda: None)
    monkeypatch.setattr(server, "embed_queries", _fake_embed)
    monkeypatch.setattr(sd, "SKILL_PLUGIN_DISABLE_EVERYWHERE", False)
    _claude_settings(tmp_path, monkeypatch, {"pstack@pstack-claude": False})
    server.build_index()
    assert "pstack:pstack-skill" in index()                  # the stale state
    monkeypatch.setattr(sd, "SKILL_PLUGIN_DISABLE_EVERYWHERE", True)
    server.build_index()
    assert "pstack:pstack-skill" not in index()

    for query, want in (("principle attack the premise", "pstack-orca:principle-attack-the-premise"),
                        ("hillclimb playbook", "pstack-orca:hillclimb")):
        for rows in (json.loads(server.search_skills(query))["results"],
                     json.loads(server.consult_candidates([query]))["results"]):
            names = [r["name"] for r in rows]
            assert names[0] == want
            assert not [n for n in names if n.startswith("pstack:")]
            assert rows[0]["external"] == "pstack-orca"
            assert 'get_skill("' + want + '")' in rows[0].get("note", "")


# --- the source inside a long-lived server ---------------------------------

_WRITE_MANIFEST = server._write_manifest   # the real one; the `index` fixture stubs it out


def test_search_and_consult_never_run_the_resolver(tmp_path, monkeypatch, index):
    """The server runs tools inline: a slow resolver on the search path would stall every call.
    The staleness check is real here, so it must not run the resolver either, must not take a
    resolver outage for a disk change, and must still report a real one."""
    cmd = _resolver(tmp_path, monkeypatch, _upstream(tmp_path))
    monkeypatch.setattr(server, "_write_manifest", _WRITE_MANIFEST)
    monkeypatch.setattr(server, "META_PATH", tmp_path / "meta.json")
    monkeypatch.setattr(server, "embed_queries", _fake_embed)
    server.build_index()
    cmd.write_text(f"#!/bin/sh\n: > '{tmp_path / 'ran'}'\nexit 1\n")     # down, and says if it ran

    def replies():
        for call, arg in ((server.search_skills, "hillclimb playbook"),
                          (server.consult_candidates, ["hillclimb playbook"])):
            server.invalidate_staleness_cache()
            yield json.loads(call(arg))

    for out in replies():
        assert out["results"][0]["name"] == "pstack-orca:hillclimb"
        assert "warning" not in out
    _skill_file(tmp_path / "claude-personal" / "added-later", "added-later")
    for out in replies():
        assert "skills changed on disk" in out["warning"]
    assert not (tmp_path / "ran").exists()


def test_the_resolver_cannot_read_the_servers_stdin(tmp_path, monkeypatch):
    """Under MCP, stdin is the protocol pipe: a child that reads it corrupts the session."""
    root = _upstream(tmp_path)
    _resolver(tmp_path, monkeypatch,
              script=f"line=$(head -n 1)\n[ -z \"$line\" ] && printf '%s\\n' '{root}'\n")
    read_end, write_end = os.pipe()
    os.write(write_end, b"protocol bytes\n")
    os.close(write_end)
    saved = os.dup(0)
    try:
        os.dup2(read_end, 0)
        assert pstack_orca.root() == root
        assert os.read(0, 100) == b"protocol bytes\n"
    finally:
        os.dup2(saved, 0)
        os.close(saved)
        os.close(read_end)


def test_a_non_zero_exit_is_a_failure_even_when_it_prints_a_folder(tmp_path, monkeypatch):
    _resolver(tmp_path, monkeypatch, script=f"printf '%s\\n' '{_upstream(tmp_path)}'\nexit 3\n")
    assert _pstack(sd.discover_skills()) == {}


def test_an_outage_after_a_recovery_is_reported_again(tmp_path, monkeypatch, caplog):
    root = _upstream(tmp_path)
    cmd = _resolver(tmp_path, monkeypatch, script="exit 1\n")
    with caplog.at_level("WARNING", logger="skill_search"):
        assert pstack_orca.root() is None
        cmd.write_text(f"#!/bin/sh\nprintf '%s\\n' '{root}'\n")
        assert pstack_orca.root() == root
        cmd.write_text("#!/bin/sh\nexit 1\n")
        assert pstack_orca.root() is None
    assert caplog.text.count("pstack-orca source skipped") == 2


def test_a_file_that_links_out_of_the_snapshot_is_not_served(tmp_path, monkeypatch, caplog):
    root = _upstream(tmp_path)
    _resolver(tmp_path, monkeypatch, root)
    outside = tmp_path / "outside.md"
    outside.write_text("---\ndescription: not from the snapshot\n---\nbody\n")
    inside = root / "skills" / "arena" / "SKILL.md"
    inside.unlink()
    inside.symlink_to(outside)
    with caplog.at_level("WARNING", logger="skill_search"):
        assert "pstack-orca:arena" not in _pstack(sd.discover_skills())
    assert "not readable in the live snapshot: arena" in caplog.text
    assert "error" in json.loads(server.get_skill("pstack-orca:arena"))


def test_a_long_playbook_opening_is_capped(tmp_path, monkeypatch):
    root = _upstream(tmp_path)
    (root / "skills" / "poteto-mode" / "playbooks" / "eval.md").write_text(
        "### Eval\n\n" + "A long sentence about evaluation. " * 100)
    _resolver(tmp_path, monkeypatch, root)
    assert len(_pstack(sd.discover_skills())["pstack-orca:eval"]["description"]) == 600


def test_the_whole_cache_escape_hatch_also_restores_other_caches(tmp_path, monkeypatch):
    _codex_cache(tmp_path, monkeypatch, "pstack@pstack-claude")
    _claude_settings(tmp_path, monkeypatch, {"pstack@pstack-claude": False})
    monkeypatch.setattr(sd, "SKILL_PLUGIN_FILTER", False)
    assert "pstack:pstack-skill" in {s["name"] for s in sd.discover_skills()}


def test_a_configured_catalogue_of_the_same_alias_is_pruned_like_any_other(tmp_path, monkeypatch, index):
    _resolver(tmp_path, monkeypatch, script="exit 1\n")
    mine = tmp_path / "mine"
    _skill_file(mine / "own-skill", "own-skill")
    (tmp_path / "catalog-roots.json").write_text(json.dumps({"pstack-orca": {"path": str(mine)}}))
    server.build_index()
    assert "pstack-orca:own-skill" in index()
    shutil.rmtree(mine / "own-skill")
    server.build_index()
    assert "pstack-orca:own-skill" not in index()


def test_the_engine_build_id_moves_when_the_source_module_changes(tmp_path, monkeypatch):
    before = server._engine_build()
    edited = tmp_path / "pstack_orca.py"
    edited.write_bytes(Path(pstack_orca.__file__).read_bytes() + b"\n# edited\n")
    monkeypatch.setattr(pstack_orca, "__file__", str(edited))
    assert server._engine_build() != before


# --- arena: no Fable default, no /tmp --------------------------------------

def _serve(tmp_path, monkeypatch, folder: str, lines: list[str], ask: str):
    """(served text, upstream file) after putting `lines` into the upstream skill `folder`."""
    root = _upstream(tmp_path)
    file = _skill_file(root / "skills" / folder, folder, body="\n".join(lines))
    _resolver(tmp_path, monkeypatch, root)
    server.build_index()
    return server.get_skill(ask), file


@pytest.mark.parametrize("ask", ["pstack-orca:arena", "arena"])
def test_arena_is_served_without_a_fable_default_or_tmp(tmp_path, monkeypatch, index, ask):
    text, _ = _serve(tmp_path, monkeypatch, "arena", ARENA_LINES, ask)
    _assert_bannered(text)
    served = text.split("\n")
    for line in SERVED_ARENA_LINES:
        assert line in served
    assert "by default" not in text
    assert "/tmp/arena-" not in text


def test_a_body_without_rewrites_is_served_as_upstream_wrote_it(tmp_path, monkeypatch, index):
    text, file = _serve(tmp_path, monkeypatch, "interrogate", ARENA_LINES,
                        "pstack-orca:interrogate")
    _assert_bannered(text)
    assert text.endswith(file.read_text().split("\n---\n", 1)[1])


@pytest.mark.parametrize("lines", [
    [*ARENA_LINES[:2], ARENA_LINES[2].replace("`opus high`, `inherit-parent`",
                                              "`opus xhigh` and `inherit-parent`")],
    [*ARENA_LINES, "Send the hardest candidate to fable."],
    [*ARENA_LINES, "Write candidates under `/tmp/arena/`."],
], ids=["reworded-default", "new-fable-mention", "new-tmp-path"])
def test_arena_is_refused_when_upstream_wording_escapes_the_rewrites(
        tmp_path, monkeypatch, index, lines):
    text, _ = _serve(tmp_path, monkeypatch, "arena", lines, "pstack-orca:arena")
    assert set(json.loads(text)) == {"error"}
    assert "not served" in json.loads(text)["error"]
