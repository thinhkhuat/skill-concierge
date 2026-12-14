"""Unit tests for skills_discovery — the single source of truth that BOTH the
indexer and the override generator depend on. Bugs here desync the two halves,
so this is the most important thing to pin."""

import json
from pathlib import Path

from skill_search import skills_discovery as sd


def make_skill(root: Path, name: str, desc="d", body="b", when=None, dirname=None) -> Path:
    d = root / (dirname or name)
    d.mkdir(parents=True, exist_ok=True)
    fm = f"---\nname: {name}\ndescription: {desc}\n"
    if when:
        fm += f"when_to_use: {when}\n"
    fm += "---\n" + body
    path = d / "SKILL.md"
    path.write_text(fm)
    return path


# --- parse_skill ---------------------------------------------------------

def test_parse_skill_basic(tmp_path):
    s = sd.parse_skill(make_skill(tmp_path, "alpha", desc="does alpha",
                                  when="when you need alpha", body="BODY"))
    assert s["name"] == "alpha"
    assert "does alpha" in s["description"]
    assert "when you need alpha" in s["description"]   # when_to_use is appended
    assert s["body"] == "BODY"


def test_parse_skill_name_is_dir_when_frontmatter_omits_it(tmp_path):
    d = tmp_path / "mydir"
    d.mkdir()
    (d / "SKILL.md").write_text("---\ndescription: x\n---\nbody")
    assert sd.parse_skill(d / "SKILL.md")["name"] == "mydir"


def test_parse_skill_name_is_dir_even_when_frontmatter_disagrees(tmp_path):
    """The directory name IS the skill's identity — frontmatter `name:` is ignored.

    Regression: discovery used to prefer frontmatter, so a skill shipping a `name:`
    that differed from its directory got its budget override written under a key
    Claude Code never looks up. The override silently never applied and the full
    description stayed resident every turn. Both shapes below occur in the wild:
      - a valid slug that simply differs  (zread-cli ships `name: zread`)
      - a namespaced/legacy id            (ak-plan ships `name: ak:plan`)
    """
    valid_slug = make_skill(tmp_path, "zread", dirname="zread-cli")
    assert sd.parse_skill(valid_slug)["name"] == "zread-cli"

    legacy_ns = make_skill(tmp_path, "ak:plan", dirname="ak-plan")
    assert sd.parse_skill(legacy_ns)["name"] == "ak-plan"

    spaced = make_skill(tmp_path, "Excel Analysis", dirname="excel-analysis")
    assert sd.parse_skill(spaced)["name"] == "excel-analysis"


def test_parse_skill_description_stops_at_hyphenated_keys(tmp_path):
    """A frontmatter value ends at the next key — including a HYPHENATED one.

    Regression: the terminator was `(?=\\n\\w+:|\\Z)`, and `\\w` excludes `-`, so
    `user-invocable:`, `argument-hint:` and `allowed-tools:` did not stop the capture.
    Their raw key/value lines were swallowed into `description`, which then went into
    the skill listing AND into the embedded text — a vector carrying the literal
    "user-invocable: true" is retrieval noise. Hit 168 of 356 personal skills.
    """
    d = tmp_path / "sk"
    d.mkdir()
    (d / "SKILL.md").write_text(
        "---\n"
        "name: sk\n"
        "description: Plan implementations and roadmaps.\n"
        "user-invocable: true\n"
        'argument-hint: "[task] [--fast]"\n'
        "allowed-tools: Read, Write\n"
        "when_to_use: Invoke when work needs phases.\n"
        "category: utilities\n"
        "---\nbody"
    )
    s = sd.parse_skill(d / "SKILL.md")
    assert "user-invocable" not in s["description"]
    assert "argument-hint" not in s["description"]
    assert "allowed-tools" not in s["description"]
    assert "category" not in s["description"]
    assert s["description"].startswith("Plan implementations and roadmaps.")
    # when_to_use is still captured and appended, and likewise stops at the next key
    assert "Invoke when work needs phases." in s["description"]


def test_parse_skill_description_unwraps_yaml_scalars(tmp_path):
    """A frontmatter value is stored as its TEXT, never with its YAML scalar syntax.

    Regression: the value was taken verbatim from the regex, so `description: >-`
    kept the literal ">-" plus each continuation line's newline and indent, and
    `description: "…"` kept its surrounding quotes. That raw text is what gets
    embedded — the retriever scored skills partly on punctuation. Hit 210 of 416
    skills on the maintainer's machine, 25 of them in the always-on set.
    """
    def parse(fm_body):
        d = tmp_path / f"sk{abs(hash(fm_body))}"
        d.mkdir()
        (d / "SKILL.md").write_text(f"---\n{fm_body}---\nbody")
        return sd.parse_skill(d / "SKILL.md")["description"]

    # double-quoted flow scalar
    got = parse('description: "Plan roadmaps."\ncategory: utilities\n')
    assert got == "Plan roadmaps."

    # single-quoted flow scalar
    assert parse("description: 'Generate briefings.'\n") == "Generate briefings."

    # folded block scalar: marker gone, indent gone, newlines folded to spaces
    got = parse("description: >-\n  Force an agent to own\n  a rule-dodge.\nversion: 1\n")
    assert got == "Force an agent to own a rule-dodge."

    # literal block scalar keeps its line breaks but loses marker and indent
    got = parse("description: |\n  line one\n  line two\n")
    assert got == "line one\nline two"

    # plain wrapped scalar folds to one line
    got = parse("description: Plan roadmaps\n  across phases.\n")
    assert got == "Plan roadmaps across phases."

    # when_to_use is unwrapped too, and still appended
    got = parse('description: "Alpha."\nwhen_to_use: "When alpha."\n')
    assert got == "Alpha.  When alpha."

    # a value that merely CONTAINS quotes is left intact
    got = parse('description: Use the "fast" path.\n')
    assert got == 'Use the "fast" path.'


# --- when_to_use: own field + full YAML parsing (ADR-0074) --------

def _parse_fm(tmp_path, fm_body):
    d = tmp_path / f"sk{abs(hash(fm_body))}"
    d.mkdir()
    (d / "SKILL.md").write_text(f"---\n{fm_body}---\nbody")
    return sd.parse_skill(d / "SKILL.md")


def test_when_to_use_is_its_own_field_and_still_appended(tmp_path):
    s = _parse_fm(tmp_path, 'description: "Alpha."\nwhen_to_use: "When alpha."\n')
    assert s["when_to_use"] == "When alpha."
    assert s["description"] == "Alpha.  When alpha."
    assert s["when_to_use_items"] == []                 # prose, not a list


def test_when_to_use_multiline_yaml_list_is_parsed(tmp_path, monkeypatch):
    """A genuine YAML block sequence — the multi-line form authors actually write for
    a list of short trigger conditions. SKILL_DECLARED_TRIGGERS ships OFF by default
    (v0.55.0); turned on here since this test exercises the parsing rule itself."""
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "Does alpha."\n'
          "when_to_use:\n"
          "  - Setting up a new alpha pipeline\n"
          "  - Debugging a failing alpha run\n"
          "  - Auditing alpha coverage\n"
          "category: utilities\n")
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"] == [
        "Setting up a new alpha pipeline",
        "Debugging a failing alpha run",
        "Auditing alpha coverage",
    ]
    # still appended to description, joined cleanly (not the old dash-mangled join)
    assert "Setting up a new alpha pipeline" in s["description"]
    assert "category" not in s["description"]


def test_when_to_use_prose_is_unchanged_regardless_of_commas(tmp_path, monkeypatch):
    """A prose sentence with commas must NOT be mistaken for a list: a real block
    sequence (one '- item' per line) or a guarded single-line comma list both count
    as list-shaped, but an ordinary sentence whose items read like sentence
    fragments ("Use ...", "or Z ...") fails the comma-list guard and stays prose.
    Flag turned on: this proves the GUARD rejects it, not just the flag being off."""
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "Does alpha."\n'
          'when_to_use: "Use when doing X, Y, or Z across a project"\n')
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"] == []
    assert s["when_to_use"] == "Use when doing X, Y, or Z across a project"


# --- when_to_use: guarded single-line comma list (measured over installed skills with
# plans/260927-1450-findability-at-the-root/evidence/when_to_use_forms.py: 0 YAML
# sequences, 4 clean comma lists, 112 prose) — every example below is a real installed
# skill's own field, copied verbatim ------------------------------------------------

def test_when_to_use_comma_list_vn_editor_qualifies(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "d"\n'
          'when_to_use: "biên tập tiếng Việt, sửa giúp, viết lại, dịch ra tiếng Việt, '
          'gỡ AI, gỡ giọng AI, phát hiện giọng AI, detect ai writing, phân tích đối '
          'chiếu, làm tự nhiên, rà soát tài liệu, đọc lại giúp, kiểm tra văn bản, '
          'kiểm định phát hiện, validate findings, polish vietnamese, edit vietnamese, '
          'translate to vietnamese. Viết MỚI thì sang vn-author."\n')
    s = _parse_fm(tmp_path, fm)
    assert len(s["when_to_use_items"]) == 18
    assert s["when_to_use_items"][0] == "biên tập tiếng Việt"


def test_when_to_use_comma_list_tk_gdelt_doctor_qualifies(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "d"\n'
          'when_to_use: "gdelt archive, gdelt-ngrams, ngrams-timeline, gkg-tone, gdelt '
          'mcp not working, tone query crashed, ngrams timeline empty, gdelt fetcher '
          'health, is the gdelt archive up to date, gdelt disk space, gdelt retention, '
          'move the gdelt archive, gdelt warehouse, gdelt http mcp, gdelt cold tier nas, '
          'record a gdelt finding"\n')
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"][:3] == ["gdelt archive", "gdelt-ngrams", "ngrams-timeline"]
    assert len(s["when_to_use_items"]) == 16


def test_when_to_use_comma_list_tk_servers_ssh_doctor_qualifies(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "d"\n'
          'when_to_use: "ssh to my server, connect to the nas/mini/vps/rtx, run a gpu '
          'job on the rtx box, run linux on the windows pc, wsl over ssh, homelab '
          'server, ssh permission denied, host key verification failed, add a new '
          'server to ssh, onboard windows ssh, server ip changed, check all servers, '
          'record an ssh finding"\n')
    s = _parse_fm(tmp_path, fm)
    assert len(s["when_to_use_items"]) == 13
    assert s["when_to_use_items"][0] == "ssh to my server"


def test_when_to_use_comma_list_agentkit_the_tk_way_qualifies(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "d"\n'
          'when_to_use: "update agentkit, update the engineer pack/kit, ak update '
          'failed, ak self-update, ak audit drift, kit files modified, merge my edits '
          'onto the new kit, roll back agentkit, record an agentkit finding"\n')
    s = _parse_fm(tmp_path, fm)
    assert len(s["when_to_use_items"]) == 9
    assert s["when_to_use_items"][0] == "update agentkit"


def test_when_to_use_comma_list_too_few_items_stays_prose(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = 'description: "d"\nwhen_to_use: "gdelt archive health, gdelt disk space"\n'
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"] == []


def test_when_to_use_comma_list_an_item_over_eight_words_stays_prose(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_DECLARED_TRIGGERS", True)
    fm = ('description: "d"\n'
          'when_to_use: "short one, short two, this one single item runs on for '
          'quite a lot more than eight words total"\n')
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"] == []


def test_when_to_use_comma_list_flag_off_restores_old_text(tmp_path):
    """No monkeypatch: SKILL_DECLARED_TRIGGERS ships OFF by default (v0.55.0), so this
    covers the actual default, not merely an explicit override."""
    assert sd.SKILL_DECLARED_TRIGGERS is False
    fm = ('description: "d"\n'
          'when_to_use: "gdelt archive, gdelt disk space, gdelt retention"\n')
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"] == []
    assert s["when_to_use"] == "gdelt archive, gdelt disk space, gdelt retention"


def test_when_to_use_declared_triggers_flag_off_restores_old_text(tmp_path):
    """SKILL_DECLARED_TRIGGERS OFF (the default, v0.55.0 — no monkeypatch here, so this
    covers the actual default) must reproduce the byte-identical PRE-FIX description
    text for a list-shaped when_to_use (the old naive flow-scalar join), not just an
    empty when_to_use_items — this is what makes the trigger-phrase reversion truly
    byte-identical rather than merely 'items absent'."""
    assert sd.SKILL_DECLARED_TRIGGERS is False
    fm = ('description: "Does alpha."\n'
          "when_to_use:\n"
          "  - Setting up a new alpha pipeline\n"
          "  - Debugging a failing alpha run\n"
          "  - Auditing alpha coverage\n")
    s = _parse_fm(tmp_path, fm)
    assert s["when_to_use_items"] == []
    # the old join: every physical line space-joined, dashes and all
    assert s["when_to_use"] == (
        "- Setting up a new alpha pipeline - Debugging a failing alpha run "
        "- Auditing alpha coverage")
    assert s["description"] == "Does alpha.  " + s["when_to_use"]


def test_parse_skill_no_frontmatter_returns_none(tmp_path):
    p = tmp_path / "f" / "SKILL.md"
    p.parent.mkdir()
    p.write_text("no frontmatter here")
    assert sd.parse_skill(p) is None


def test_body_is_capped(tmp_path):
    s = sd.parse_skill(make_skill(tmp_path, "big", body="x" * 5000))
    assert len(s["body"]) == 4000


# --- body_triggers (Option 4) ---------------------------------------------

def test_body_triggers_from_header_section(tmp_path):
    body = (
        "\n## When to Use\n\n"
        "- Setting up VLANs on a home network for the first time\n"
        "- Isolating IoT devices from trusted devices\n\n"
        "## How It Works\n\nSome unrelated implementation details.\n"
    )
    s = sd.parse_skill(make_skill(tmp_path, "vlan", body=body))
    assert "Setting up VLANs on a home network for the first time" in s["body_triggers"]
    assert "Isolating IoT devices from trusted devices" in s["body_triggers"]
    assert not any("unrelated implementation" in p for p in s["body_triggers"])


def test_body_triggers_inline_label_line(tmp_path):
    body = "\nTriggers: soccer scores, football scores, live match tracker.\n\nMore body text.\n"
    s = sd.parse_skill(make_skill(tmp_path, "soccer", body=body))
    assert any(p.lower().startswith("triggers:") for p in s["body_triggers"])
    assert not any("more body text" in p.lower() for p in s["body_triggers"])


def test_body_triggers_excludes_negative_section(tmp_path):
    # A "Do NOT use when" exclusion block inside a "When to Use" section often
    # names OTHER skills — must not leak into this skill's trigger phrases.
    body = (
        "\n## When to Use\n\nUse this skill when:\n\n"
        "- An educator wants a grading rubric\n\n"
        "Do NOT use when:\n\n"
        "- The user wants the actual assignment -- use assessment-design instead\n\n"
        "## Process\n\nStep one.\n"
    )
    s = sd.parse_skill(make_skill(tmp_path, "rubric", body=body))
    assert any("educator wants a grading rubric" in p.lower() for p in s["body_triggers"])
    assert not any("assessment-design" in p for p in s["body_triggers"])


def test_body_triggers_empty_when_no_labeled_section(tmp_path):
    s = sd.parse_skill(make_skill(tmp_path, "plain", body="\nJust prose, no sections.\n"))
    assert s["body_triggers"] == []


# --- trigger-purity lint (H4, SKILL_TRIGGER_PURITY, ADR-0023) --------------
# One pure trigger-CONDITION + two impure workflow-SUMMARIES (a process-narration
# line and a numbered step) in the same decision section.
_PURITY_BODY = (
    "\n## When to Use\n\n"
    "- Setting up VLANs on a home network for the first time\n"
    "- Runs the plan then cook then test pipeline end to end\n"
    "- 1. Scaffold the project skeleton\n"
)


def test_purity_shadow_keeps_everything_but_logs(tmp_path, monkeypatch, caplog):
    # SHADOW (default): index is byte-identical to today — impure phrases stay,
    # would-drops are only LOGGED as (skill, phrase), at DEBUG (one INFO summary per
    # discovery pass instead; see the next test).
    monkeypatch.setattr(sd, "SKILL_TRIGGER_PURITY", "shadow")
    import logging
    with caplog.at_level(logging.DEBUG, logger="skill_search"):
        s = sd.parse_skill(make_skill(tmp_path, "net", body=_PURITY_BODY))
    trigs = s["body_triggers"]
    assert "Setting up VLANs on a home network for the first time" in trigs
    assert any("test pipeline" in p for p in trigs)          # impure kept in shadow
    assert any(p.startswith("1. Scaffold") for p in trigs)   # impure kept in shadow
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "would-drop" in logged and "'net'" in logged
    assert "pipeline" in logged and "Scaffold" in logged



def test_purity_shadow_logs_one_summary_per_discovery_at_info(tmp_path, monkeypatch, caplog):
    # Per-phrase would-drops at INFO filled auto-reindex.log to 237 MB (2.38 M lines,
    # 2026-07-06..2026-10-11): every reindex re-logged the same list. At INFO a discovery
    # pass now says how many phrases shadow mode would drop, once; DEBUG still lists them.
    monkeypatch.setattr(sd, "SKILL_TRIGGER_PURITY", "shadow")
    personal = tmp_path / "personal"
    make_skill(personal, "net", body=_PURITY_BODY)
    make_skill(personal, "net2", body=_PURITY_BODY)
    monkeypatch.setattr(sd, "SKILL_DIRS", [personal])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    import logging
    with caplog.at_level(logging.INFO, logger="skill_search"):
        sd.discover_skills()
    msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO]
    assert not any("would-drop:" in m for m in msgs)
    summary = [m for m in msgs if "trigger-purity" in m]
    assert summary == ["trigger-purity shadow: 4 would-drop phrases across 2 skills"]

def test_purity_active_drops_impure_keeps_pure(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "SKILL_TRIGGER_PURITY", "active")
    s = sd.parse_skill(make_skill(tmp_path, "net", body=_PURITY_BODY))
    trigs = s["body_triggers"]
    assert "Setting up VLANs on a home network for the first time" in trigs  # pure kept
    assert not any("pipeline" in p for p in trigs)                           # summary dropped
    assert not any(p.startswith("1. Scaffold") for p in trigs)               # step dropped


def test_purity_off_is_byte_identical_to_today(tmp_path, monkeypatch):
    # `off` skips the predicate entirely — same output as pre-H4 code.
    monkeypatch.setattr(sd, "SKILL_TRIGGER_PURITY", "off")
    s = sd.parse_skill(make_skill(tmp_path, "net", body=_PURITY_BODY))
    assert any("pipeline" in p for p in s["body_triggers"])
    assert any(p.startswith("1. Scaffold") for p in s["body_triggers"])


def test_purity_conservative_keeps_generate_a_report_usecase(tmp_path, monkeypatch):
    # A genuine use-CONDITION that merely mentions "report" must NOT be flagged —
    # guards the false-drop risk the ADR calls out. NOTE it survives because the
    # verb ("generate") is mid-line, not the line LEAD — the predicate is `^`-anchored,
    # it does not read intent. A terse verb-LEAD bullet ("generate a report …") WOULD
    # flag; that FP class is the locked v0 heuristic, disclosed in ADR-0023.
    monkeypatch.setattr(sd, "SKILL_TRIGGER_PURITY", "active")
    body = "\n## When to Use\n\n- When the user wants to generate a report from raw metrics\n"
    s = sd.parse_skill(make_skill(tmp_path, "rep", body=body))
    assert any("generate a report" in p.lower() for p in s["body_triggers"])


# --- _namespaced_name (plugin id reconstruction) -------------------------

def test_namespaced_name_cache_layout():
    p = Path("/h/.claude/plugins/cache/mkt/myplugin/1.2.3/skills/sk/SKILL.md")
    assert sd._namespaced_name(p, "sk") == "myplugin:sk"


def test_namespaced_name_non_plugin_unchanged(tmp_path):
    assert sd._namespaced_name(tmp_path / "sk" / "SKILL.md", "sk") == "sk"


def test_namespaced_name_marketplaces_not_namespaced():
    # marketplaces/ is catalog source, not an installed plugin -> left bare
    # (and discovery scopes the glob to cache/ so these never get indexed).
    p = Path("/h/.claude/plugins/marketplaces/somemkt/skills/sk/SKILL.md")
    assert sd._namespaced_name(p, "sk") == "sk"


# --- discover_skills (dedup + scoping) -----------------------------------

def test_discover_skill_paths_never_leaves_tmp_root_by_default():
    """Hermeticity guard for the autouse _isolate_harness_roots fixture (conftest.py):
    with no per-test skills created and no explicit SKILL_DIRS/PLUGIN_GLOB override,
    discover_skill_paths() must be empty — never the operator's REAL ~/.claude catalog.
    Regression: SKILL_DIRS/PLUGIN_GLOB were the two Claude-side seams the fixture forgot
    to pin (every non-Claude harness root WAS pinned already), so a test that never
    overrides them — the end-to-end integration test included — silently walked the
    real machine's skill catalog (measured: thousands of hits on the dev machine)."""
    assert sd.discover_skill_paths() == []


def test_discovery_globs_nothing_outside_the_tmp_root(tmp_path, monkeypatch):
    """The guard above only bites on a machine that HAS skills in the unpinned place, so it
    stayed green wherever the leak was invisible. This one records every glob pattern a
    discovery pass issues and fails on any that points outside the test's own tmp root,
    whatever the machine holds. Regression: the Hermes plugin shelf
    (`~/.hermes/plugins/*/skills/*/SKILL.md`) and its config.yaml were never pinned, so on a
    machine with Hermes plugins 14 discovery/indexing tests indexed the operator's real
    skills."""
    seen = []
    real_glob = sd.glob.glob

    def recording_glob(pattern, **kw):
        seen.append(str(pattern))
        return real_glob(pattern, **kw)

    monkeypatch.setattr(sd.glob, "glob", recording_glob)
    sd.discover_skills()
    assert seen                                         # the recorder was reached
    assert [p for p in seen if not p.startswith(str(tmp_path))] == []
    assert str(sd.HERMES_CONFIG_YAML).startswith(str(tmp_path))


def test_discover_dedup_precedence_personal_wins(tmp_path, monkeypatch):
    personal, project = tmp_path / "personal", tmp_path / "project"
    make_skill(personal, "dup", desc="PERSONAL")
    make_skill(project, "dup", desc="PROJECT")
    monkeypatch.setattr(sd, "SKILL_DIRS", [personal, project])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    found = {s["name"]: s for s in sd.discover_skills()}
    assert found["dup"]["description"] == "PERSONAL"   # first writer wins


def test_discover_includes_and_namespaces_plugin(tmp_path, monkeypatch):
    plug = tmp_path / "plugins" / "cache" / "mkt" / "myplugin" / "1.0.0" / "skills" / "sk"
    plug.mkdir(parents=True)
    (plug / "SKILL.md").write_text("---\nname: sk\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB",
                        str(tmp_path / "plugins" / "cache" / "**" / "skills" / "*" / "SKILL.md"))
    names = {s["name"] for s in sd.discover_skills()}
    assert "myplugin:sk" in names


def test_discover_includes_category_nested_plugin_skill(tmp_path, monkeypatch):
    """Some plugins group skills one level deeper: skills/<category>/<skill>/SKILL.md
    (observed: mattpocock-skills 1.2.3, 35 skills under skills/engineering/). The
    single-star glob missed every one — installed and invocable, yet unretrievable."""
    plug = tmp_path / "plugins" / "cache" / "mkt" / "myplugin" / "1.0.0" / "skills"
    (plug / "engineering" / "tdd").mkdir(parents=True)
    (plug / "engineering" / "tdd" / "SKILL.md").write_text(
        "---\nname: tdd\ndescription: nested\n---\nb")
    (plug / "flat").mkdir(parents=True)
    (plug / "flat" / "SKILL.md").write_text("---\nname: flat\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB",
                        str(tmp_path / "plugins" / "cache" / "**" / "skills" / "*" / "SKILL.md"))
    found = sd.discover_skills()
    names = {s["name"] for s in found}
    assert names == {"myplugin:tdd", "myplugin:flat"}
    assert len(found) == 2                      # globbed twice, never duplicated
    assert {s["scope"] for s in found} == {"plugin"}


def test_nested_glob_does_not_mint_a_skills_own_subdirectory(tmp_path, monkeypatch):
    """A SKILL.md inside a real skill's payload dir (references/, an example skill
    shipped as docs) must NOT become a phantom skill. The guard is structural: the
    grandparent already matched the flat glob, so it is a skill, not a category."""
    plug = tmp_path / "plugins" / "cache" / "mkt" / "myplugin" / "1.0.0" / "skills"
    (plug / "real" / "references").mkdir(parents=True)
    (plug / "real" / "SKILL.md").write_text("---\nname: real\ndescription: d\n---\nb")
    (plug / "real" / "references" / "SKILL.md").write_text(
        "---\nname: sample\ndescription: example doc\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB",
                        str(tmp_path / "plugins" / "cache" / "**" / "skills" / "*" / "SKILL.md"))
    names = {s["name"] for s in sd.discover_skills()}
    assert names == {"myplugin:real"}


def test_codex_plugin_cache_is_globbed_at_both_depths(tmp_path, monkeypatch):
    """ADR-0033 parity: the Codex cache gets the same two-depth treatment, so the
    two discovery paths cannot drift apart as plugins adopt category layouts."""
    # dir literally named `.codex`: _scope_for keys the codex-plugin scope off that
    # path segment, not off the (patchable) CODEX_PLUGIN_GLOB constant.
    cx = tmp_path / ".codex" / "plugins" / "cache" / "mkt" / "cxplugin" / "2.0.0" / "skills"
    (cx / "group" / "deep").mkdir(parents=True)
    (cx / "group" / "deep" / "SKILL.md").write_text("---\nname: deep\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    monkeypatch.setattr(sd, "CODEX_PLUGIN_GLOB",
                        str(tmp_path / ".codex" / "plugins" / "cache" / "**" / "skills" / "*" / "SKILL.md"))
    found = sd.discover_skills()
    assert {s["name"] for s in found} == {"cxplugin:deep"}
    assert {s["scope"] for s in found} == {"codex-plugin"}


# --- OMP (Oh My Pi) harness roots (ADR-0038) -------------------------------
# OMP sets BOTH OMPCODE and CLAUDECODE in its env, so CLAUDECODE alone is not
# proof of Claude Code — OMP's marker is OMPCODE + a ".omp/" install path. Its
# four roots get distinct scopes (omp-personal/omp-project/omp-managed/omp-plugin)
# so a reindex in any harness prunes only its own points from the shared collection.

def test_omp_all_four_scopes_tagged(tmp_path, monkeypatch):
    """personal, project, managed and plugin roots each land in their OWN omp scope."""
    monkeypatch.setattr(sd, "SKILL_DIRS", [
        tmp_path / "omp-personal",
        tmp_path / "omp-project",
        tmp_path / "omp-managed",
        tmp_path / "empty",
    ])
    monkeypatch.setattr(sd, "OMP_PERSONAL_ROOT", tmp_path / "omp-personal")
    monkeypatch.setattr(sd, "OMP_PROJECT_ROOT", tmp_path / "omp-project")
    monkeypatch.setattr(sd, "OMP_MANAGED_ROOT", tmp_path / "omp-managed")
    make_skill(tmp_path / "omp-personal", "p_personal")
    make_skill(tmp_path / "omp-project", "p_project")
    make_skill(tmp_path / "omp-managed", "p_managed")
    # plugin root: dir literally named .omp — _scope_for keys the omp-plugin scope
    # off that path segment, not off the (patchable) OMP_PLUGIN_GLOB constant.
    omp_plugin = tmp_path / ".omp" / "plugins" / "cache" / "plugins" / "mkt___plug___1.0.0" / "skills"
    (omp_plugin / "plugin-skill").mkdir(parents=True)
    (omp_plugin / "plugin-skill" / "SKILL.md").write_text("---\nname: plugin-skill\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    monkeypatch.setattr(sd, "OMP_PLUGIN_GLOB",
                        str(tmp_path / ".omp" / "plugins" / "cache" / "plugins"
                            / "**" / "skills" / "*" / "SKILL.md"))
    found = {s["name"]: s["scope"] for s in sd.discover_skills()}
    assert found["p_personal"] == "omp-personal"
    assert found["p_project"] == f"omp-project:{tmp_path / 'omp-project'}"
    assert found["p_managed"] == "omp-managed"
    # OMP plugin skills are namespaced with the `___`-middle plugin id (mkt___plug___ver -> plug)
    assert found["plug:plugin-skill"] == "omp-plugin"


def test_omp_plugin_cache_globbed_at_both_depths(tmp_path, monkeypatch):
    """ADR-0038 parity: the OMP cache gets the same two-depth treatment as the
    claude/codex caches, so category-grouped OMP plugin skills are not invisible."""
    omp_plugin = tmp_path / ".omp" / "plugins" / "cache" / "plugins" / "mkt___plug___2.0.0" / "skills"
    (omp_plugin / "group" / "deep").mkdir(parents=True)
    (omp_plugin / "group" / "deep" / "SKILL.md").write_text("---\nname: deep\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    monkeypatch.setattr(sd, "OMP_PLUGIN_GLOB",
                        str(tmp_path / ".omp" / "plugins" / "cache" / "plugins"
                            / "**" / "skills" / "*" / "SKILL.md"))
    found = sd.discover_skills()
    assert {s["name"] for s in found} == {"plug:deep"}
    assert {s["scope"] for s in found} == {"omp-plugin"}


def test_omp_plugin_node_modules_not_scanned(tmp_path, monkeypatch):
    """~/.omp/plugins/node_modules/* are SYMLINKS back into the same cache —
    scanning them would mint every plugin skill a second time through a second path.
    The OMP glob is scoped to cache/plugins/**, so node_modules is structurally
    excluded, and a node_modules SKILL.md the glob would otherwise reach is never indexed."""
    omp_plugin = tmp_path / ".omp" / "plugins" / "cache" / "plugins" / "mkt___plug___1.0.0" / "skills"
    (omp_plugin / "real").mkdir(parents=True)
    (omp_plugin / "real" / "SKILL.md").write_text("---\nname: real\ndescription: d\n---\nb")
    # symlink farm, mirroring OMP's node_modules -> cache layout
    node_modules = tmp_path / ".omp" / "plugins" / "node_modules"
    node_modules.mkdir(parents=True)
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    monkeypatch.setattr(sd, "OMP_PLUGIN_GLOB",
                        str(tmp_path / ".omp" / "plugins" / "cache" / "plugins"
                            / "**" / "skills" / "*" / "SKILL.md"))
    assert str(tmp_path / ".omp" / "plugins" / "cache" / "plugins") in sd.OMP_PLUGIN_GLOB
    assert "/node_modules/" not in sd.OMP_PLUGIN_GLOB
    found = {s["name"] for s in sd.discover_skills()}
    assert found == {"plug:real"}                   # exactly once, via the cache path only


def test_omp_roots_flag_off_discovers_nothing(tmp_path, monkeypatch):
    """SKILL_OMP_ROOTS=0 reverts byte-identically: every OMP root + scope drops out.
    The engine reads the flag at MODULE IMPORT time and rebuilds SKILL_DIRS without
    the OMP dirs — so the honest simulation is OMP_ROOTS=False plus a SKILL_DIRS
    that omits them (the same monkeypatch shape the rest of the suite uses for
    flag-class behaviour). _plugin_paths() also skips the OMP glob when the flag is
    off, so an on-disk OMP plugin cache yields nothing."""
    monkeypatch.setattr(sd, "OMP_ROOTS", False)
    # OMP roots exist on disk with skills, but the flag-off engine never lists them
    make_skill(tmp_path / "omp-personal", "p_personal")
    make_skill(tmp_path / "omp-project", "p_project")
    make_skill(tmp_path / "omp-managed", "p_managed")
    monkeypatch.setattr(sd, "OMP_PERSONAL_ROOT", tmp_path / "omp-personal")
    monkeypatch.setattr(sd, "OMP_PROJECT_ROOT", tmp_path / "omp-project")
    monkeypatch.setattr(sd, "OMP_MANAGED_ROOT", tmp_path / "omp-managed")
    # SKILL_DIRS as the import-time computation yields when the flag is off:
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    assert sd.discover_skill_paths() == []
    assert not any(s.startswith("omp-") for s in sd.visible_scopes())
    # and a real OMP plugin cache is skipped by _plugin_paths() when the flag is off
    omp_plugin = tmp_path / ".omp" / "plugins" / "cache" / "plugins" / "mkt___plug___1.0.0" / "skills"
    (omp_plugin / "plugin-skill").mkdir(parents=True)
    (omp_plugin / "plugin-skill" / "SKILL.md").write_text("---\nname: plugin-skill\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "OMP_PLUGIN_GLOB",
                        str(tmp_path / ".omp" / "plugins" / "cache" / "plugins"
                            / "**" / "skills" / "*" / "SKILL.md"))
    assert sd.discover_skill_paths() == []          # OMP_PLUGIN_GLOB skipped when flag off


# --- installed + enabled plugin scoping ----------------------------------
# The cache keeps EVERY historical version of every plugin, installed or not.
# Globbing it wholesale indexed skills from ancient versions and from plugins the
# user has disabled — i.e. results Claude Code cannot actually invoke.

def _make_plugin(root: Path, mkt: str, plug: str, ver: str, skill: str, desc: str) -> Path:
    d = root / "plugins" / "cache" / mkt / plug / ver / "skills" / skill
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: {desc}\n---\nbody")
    return root / "plugins" / "cache" / mkt / plug / ver


def _plugin_only(monkeypatch, tmp_path):
    monkeypatch.setattr(sd, "SKILL_DIRS", [tmp_path / "empty"])
    monkeypatch.setattr(sd, "PLUGIN_GLOB",
                        str(tmp_path / "plugins" / "cache" / "**" / "skills" / "*" / "SKILL.md"))


def test_only_the_installed_version_is_indexed(tmp_path, monkeypatch):
    """Cache holds every historical version; index only the installed one."""
    _make_plugin(tmp_path, "mkt", "myplugin", "0.3.0", "sk", "ANCIENT")
    cur = _make_plugin(tmp_path, "mkt", "myplugin", "0.18.1", "sk", "CURRENT")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(sd, "_installed_plugin_entries",
                        lambda: {"myplugin@mkt": str(cur)})

    found = {s["name"]: s for s in sd.discover_skills()}
    assert "CURRENT" in found["myplugin:sk"]["description"]
    assert "ANCIENT" not in found["myplugin:sk"]["description"]


def test_disabled_plugins_are_not_indexed(tmp_path, monkeypatch):
    """A plugin the user disabled must not be offered — it cannot be invoked."""
    keep = _make_plugin(tmp_path, "mkt", "kept", "1.0.0", "yes", "d")
    _make_plugin(tmp_path, "mkt", "dropped", "1.0.0", "no", "d")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(sd, "_installed_plugin_entries",
                        lambda: {"kept@mkt": str(keep)})

    names = {s["name"] for s in sd.discover_skills()}
    assert "kept:yes" in names
    assert "dropped:no" not in names


def test_unreadable_manifest_fails_open(tmp_path, monkeypatch):
    """If Claude Code's manifests can't be read, keep every cache path rather than
    silently emptying the index. A retriever with no skills is worse than a stale one."""
    _make_plugin(tmp_path, "mkt", "myplugin", "1.0.0", "sk", "d")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(sd, "_installed_plugin_entries", lambda: None)

    assert {s["name"] for s in sd.discover_skills()} == {"myplugin:sk"}


# --- scope tagging (multi-session shared collection) ----------------------
# Claude Code spawns one MCP server per session, each with its own CWD, and they
# all write ONE Qdrant collection. SKILL_DIRS[1] is CWD-relative, so without an
# explicit owning scope a reindex in session A prunes session B's project points.

def test_discover_tags_scope_for_each_source(tmp_path, monkeypatch):
    personal, project = tmp_path / "personal", tmp_path / "project"
    make_skill(personal, "p_only", desc="personal")
    make_skill(project, "j_only", desc="project")
    monkeypatch.setattr(sd, "PERSONAL_ROOT", personal)
    monkeypatch.setattr(sd, "PROJECT_ROOT", project)
    monkeypatch.setattr(sd, "SKILL_DIRS", [personal, project])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))

    found = {s["name"]: s for s in sd.discover_skills()}
    assert found["p_only"]["scope"] == "personal"
    assert found["j_only"]["scope"] == f"project:{project}"


def test_plugin_skills_get_plugin_scope(tmp_path, monkeypatch):
    root = _make_plugin(tmp_path, "mkt", "myplugin", "1.0.0", "sk", "d")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(sd, "_installed_plugin_entries",
                        lambda: {"myplugin@mkt": str(root)})
    found = {s["name"]: s for s in sd.discover_skills()}
    assert found["myplugin:sk"]["scope"] == "plugin"


# --- layered enablement (ADR-0052): machine-wide union across settings layers ---
# Claude Code layers enabledPlugins user -> project -> project-local (last writer
# wins PER SESSION). The Qdrant index is machine-global (ADR-0028), so discovery
# indexes the UNION: a plugin is excluded only when the USER file says false AND no
# readable layer anywhere re-enables it. Per-session precision is the enforcer's
# gate (ENFORCER_PLUGIN_GATE), never the index's.

def _write_json(p: Path, data) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data))
    return p


def _enablement_world(monkeypatch, tmp_path, user=None, projects=None, installed=None):
    """Pin the enablement seams + registry to crafted fixtures."""
    user_f = _write_json(tmp_path / "home" / ".claude" / "settings.json", user or {})
    projects_f = _write_json(tmp_path / "home" / ".claude.json", {"projects": projects or {}})
    installed_f = _write_json(
        tmp_path / "home" / ".claude" / "plugins" / "installed_plugins.json",
        {"plugins": installed or {}})
    monkeypatch.setattr(sd, "CLAUDE_SETTINGS_JSON", user_f)
    monkeypatch.setattr(sd, "CLAUDE_PROJECTS_FILE", projects_f)
    monkeypatch.setattr(sd, "INSTALLED_PLUGINS_JSON", installed_f)


def test_project_reenable_beats_user_disable(tmp_path, monkeypatch):
    """user=false + any project layer=true -> indexed (the agent-skills bug class)."""
    root = _make_plugin(tmp_path, "mkt", "agent-skills", "0.6.8", "build", "d")
    _plugin_only(monkeypatch, tmp_path)
    proj = str(tmp_path / "proj")
    _enablement_world(
        monkeypatch, tmp_path,
        user={"enabledPlugins": {"agent-skills@addy-agent-skills": False}},
        projects={proj: {}},
        installed={"agent-skills@addy-agent-skills": [{"installPath": str(root)}]})
    _write_json(Path(proj) / ".claude" / "settings.local.json",
                {"enabledPlugins": {"agent-skills@addy-agent-skills": True}})
    assert "agent-skills:build" in {s["name"] for s in sd.discover_skills()}


def test_user_disable_without_reenable_excluded(tmp_path, monkeypatch):
    """user=false and no layer re-enables -> excluded (unchanged global-off)."""
    root = _make_plugin(tmp_path, "mkt", "gone", "1.0.0", "sk", "d")
    _plugin_only(monkeypatch, tmp_path)
    _enablement_world(
        monkeypatch, tmp_path,
        user={"enabledPlugins": {"gone@mkt": False}},
        projects={str(tmp_path / "proj"): {}},
        installed={"gone@mkt": [{"installPath": str(root)}]})
    assert "gone:sk" not in {s["name"] for s in sd.discover_skills()}


def test_project_disable_without_user_entry_still_indexed(tmp_path, monkeypatch):
    """user absent (default-on) + one project disables -> indexed; that project's
    session subtracts via the enforcer gate, not the machine-global index."""
    root = _make_plugin(tmp_path, "mkt", "ponytail", "1.0.0", "pony", "d")
    _plugin_only(monkeypatch, tmp_path)
    proj = str(tmp_path / "proj")
    _enablement_world(
        monkeypatch, tmp_path,
        user={},
        projects={proj: {}},
        installed={"ponytail@ponytail": [{"installPath": str(root)}]})
    _write_json(Path(proj) / ".claude" / "settings.local.json",
                {"enabledPlugins": {"ponytail@ponytail": False}})
    assert "ponytail:pony" in {s["name"] for s in sd.discover_skills()}


def test_unreadable_projects_file_degrades_to_user_file(tmp_path, monkeypatch):
    """No readable projects registry -> user-file-only semantics (fail-open)."""
    root = _make_plugin(tmp_path, "mkt", "gone", "1.0.0", "sk", "d")
    _plugin_only(monkeypatch, tmp_path)
    _enablement_world(
        monkeypatch, tmp_path,
        user={"enabledPlugins": {"gone@mkt": False}},
        installed={"gone@mkt": [{"installPath": str(root)}]})
    monkeypatch.setattr(sd, "CLAUDE_PROJECTS_FILE", tmp_path / "nonexistent.json")
    assert "gone:sk" not in {s["name"] for s in sd.discover_skills()}


# --- root-relative plugin scan (ADR-0052): registry roots + registry-derived ids ---

def test_examples_payload_tree_not_indexed(tmp_path, monkeypatch):
    """A plugin's own examples/<name>/skills/<skill> tree is payload, not a skill —
    the live phantom was `examples:workflow` (2026-09-05). Root-relative enumeration
    makes it structurally unreachable, and no `examples` id is minted."""
    root = _make_plugin(tmp_path, "mkt", "superpowers-dev", "0.3.1", "real-skill", "d")
    ex = tmp_path / "plugins" / "cache" / "mkt" / "superpowers-dev" / "0.3.1" \
        / "examples" / "full-featured-plugin" / "skills" / "workflow"
    ex.mkdir(parents=True)
    (ex / "SKILL.md").write_text("---\nname: workflow\ndescription: demo\n---\nbody")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(sd, "_installed_plugin_entries",
                        lambda: {"superpowers-dev@superpowers-marketplace": str(root)})
    names = {s["name"] for s in sd.discover_skills()}
    assert "superpowers-dev:real-skill" in names
    assert not any(n.startswith("examples:") for n in names)
    assert "superpowers-dev:workflow" not in names


def test_registry_key_names_the_skill_not_path_arithmetic(tmp_path, monkeypatch):
    """The plugin id comes from the registry key; a cache layout that would fool the
    sub[si-2] heuristic cannot rename the skill."""
    root = _make_plugin(tmp_path, "mkt", "myplug", "1.0.0", "sk", "d")
    odd = tmp_path / "plugins" / "cache" / "mkt" / "myplug" / "1.0.0" / "docs" \
        / "samples" / "skills" / "sample"
    odd.mkdir(parents=True)
    (odd / "SKILL.md").write_text("---\nname: sample\ndescription: d\n---\nbody")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(sd, "_installed_plugin_entries",
                        lambda: {"myplug@the-marketplace": str(root)})
    names = {s["name"] for s in sd.discover_skills()}
    assert "myplug:sk" in names
    assert not any(n.startswith(("docs:", "samples:")) for n in names)


def test_paths_outside_install_roots_not_indexed(tmp_path, monkeypatch):
    """temp_git_* marketplace clones inside the cache hold no installPath — they are
    structurally unreachable under root-relative enumeration."""
    _make_plugin(tmp_path, "mkt", "myplugin", "1.0.0", "sk", "d")
    clone = tmp_path / "plugins" / "cache" / "temp_git_123" / "whatever" / "1.0.0" \
        / "skills" / "cloneskill"
    clone.mkdir(parents=True)
    (clone / "SKILL.md").write_text("---\nname: cloneskill\ndescription: d\n---\nbody")
    _plugin_only(monkeypatch, tmp_path)
    monkeypatch.setattr(
        sd, "_installed_plugin_entries",
        lambda: {"myplugin@mkt": str(tmp_path / "plugins" / "cache" / "mkt"
                                     / "myplugin" / "1.0.0")})
    assert "myplugin:sk" in {s["name"] for s in sd.discover_skills()}
    assert "temp_git_123:cloneskill" not in {s["name"] for s in sd.discover_skills()}


def test_visible_scopes_covers_this_session_only(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "PROJECT_ROOT", tmp_path / "mine")
    vis = sd.visible_scopes()
    assert "personal" in vis and "plugin" in vis
    assert f"project:{tmp_path / 'mine'}" in vis
    assert f"project:{tmp_path / 'theirs'}" not in vis


def test_manifest_key_differs_per_project(tmp_path, monkeypatch):
    """The index manifest records a CWD-scoped disk signature. One shared manifest
    file therefore flip-flops between sessions with different project roots, and
    each reports 'disk changed since last index' forever. Key it per project."""
    monkeypatch.setattr(sd, "PROJECT_ROOT", tmp_path / "a")
    a = sd.manifest_key()
    monkeypatch.setattr(sd, "PROJECT_ROOT", tmp_path / "b")
    b = sd.manifest_key()
    assert a != b
    monkeypatch.setattr(sd, "PROJECT_ROOT", tmp_path / "a")
    assert sd.manifest_key() == a          # stable for the same root


def test_symlinked_skill_folders_are_indexed_and_broken_ones_are_skipped(tmp_path, monkeypatch):
    """The personal shelf is mostly symlinks into a dev folder outside the root. A link is a
    skill named after the LINK, owned by the root it sits in, wherever its target lives; two
    links to one target are two skills. A dangling folder link, a dangling SKILL.md link, a
    folder that links to itself and a pair of links that point at each other are all not
    skills, and none of them may stop the pass."""
    root, outside = tmp_path / "personal", tmp_path / "dev-folder"
    make_skill(root, "plain")
    make_skill(outside, "target")
    (root / "linked").symlink_to(outside / "target")
    (root / "linked-twice").symlink_to(outside / "target")
    (root / "dangling-folder").symlink_to(tmp_path / "nowhere")
    (root / "dangling-file").mkdir()
    (root / "dangling-file" / "SKILL.md").symlink_to(tmp_path / "nope.md")
    (root / "loop").mkdir()
    (root / "loop" / "self").symlink_to(root / "loop")
    (root / "cycle-a").symlink_to(root / "cycle-b")
    (root / "cycle-b").symlink_to(root / "cycle-a")
    monkeypatch.setattr(sd, "PERSONAL_ROOT", root)
    monkeypatch.setattr(sd, "SKILL_DIRS", [root])

    found = {s["name"]: s for s in sd.discover_skills()}

    assert set(found) == {"plain", "linked", "linked-twice"}
    assert {s["scope"] for s in found.values()} == {"personal"}
    assert found["linked"]["path"] == str(root / "linked" / "SKILL.md")


def test_project_glob_is_not_recursive(tmp_path, monkeypatch):
    """REGRESSION GUARD. A `**` here would walk the whole project tree. On this
    machine that means MY-WORKBENCH/CLONED/ — 6,334 SKILL.md across 208 cloned
    repos (8,163 workbench-wide). SKILL_DIRS must stay exactly one level deep."""
    proj = tmp_path / "proj"
    (proj / "deep" / "nested" / "sk").mkdir(parents=True)
    (proj / "deep" / "nested" / "sk" / "SKILL.md").write_text("---\nname: sk\ndescription: d\n---\nb")
    monkeypatch.setattr(sd, "SKILL_DIRS", [proj])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    assert sd.discover_skill_paths() == []


def test_parse_skill_next_skills_list(tmp_path):
    """ADR-0029 chain hints: `next-skills:` parses as a comma/space separated
    successor list, an unauthored skill carries an empty list (never a missing
    key — the enforcer's hint filter uses key presence as catalogue membership),
    and the value never leaks into `description` (sidecar-only, never embedded)."""
    d = tmp_path / "chained"
    d.mkdir()
    (d / "SKILL.md").write_text(
        "---\nname: chained\ndescription: d\nnext-skills: plan, cook test\n---\nbody")
    s = sd.parse_skill(d / "SKILL.md")
    assert s["next_skills"] == ["plan", "cook", "test"]
    assert s["description"] == "d"

    d2 = tmp_path / "plain"
    d2.mkdir()
    (d2 / "SKILL.md").write_text("---\nname: plain\ndescription: d\n---\nbody")
    assert sd.parse_skill(d2 / "SKILL.md")["next_skills"] == []


# ── external catalog roots (ADR-0031) ────────────────────────────────────────

def _write_catalog_cfg(tmp_path, cfg):
    p = tmp_path / "catalog-roots.json"
    import json
    p.write_text(json.dumps(cfg))
    return p


def _isolate_installed(tmp_path, monkeypatch, personal=None):
    """No installed skills unless a personal root is given."""
    root = personal or (tmp_path / "no-skills")
    monkeypatch.setattr(sd, "PERSONAL_ROOT", root)
    monkeypatch.setattr(sd, "SKILL_DIRS", [root])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))


def test_catalog_roots_validation(tmp_path, monkeypatch):
    root = tmp_path / "cat"
    root.mkdir()
    cfg = _write_catalog_cfg(tmp_path, {
        "_note": "comment ignored",
        "good": {"path": str(root)},
        "short": str(root),                      # bare-string shorthand
        "Bad Alias!": {"path": str(root)},       # invalid chars -> skipped
        "nopath": {"include": ["x"]},            # no path -> skipped
        "gone": {"path": str(tmp_path / "missing")},  # not a dir -> skipped
    })
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    roots = sd.catalog_roots()
    assert set(roots) == {"good", "short"}
    assert roots["good"]["path"] == root


def test_catalog_roots_absent_or_malformed_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", tmp_path / "nope.json")
    assert sd.catalog_roots() == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", bad)
    assert sd.catalog_roots() == {}


def test_catalog_skills_namespaced_scoped_and_globbed(tmp_path, monkeypatch):
    root = tmp_path / "cat"
    make_skill(root, "seo")
    make_skill(root, "junk-skill")
    cfg = _write_catalog_cfg(tmp_path, {"anti": {"path": str(root),
                                                 "exclude": ["junk-*"]}})
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    _isolate_installed(tmp_path, monkeypatch)
    skills = {s["name"]: s for s in sd.discover_skills()}
    assert set(skills) == {"anti:seo"}
    assert skills["anti:seo"]["scope"] == "catalog:anti"


def test_catalog_include_globs(tmp_path, monkeypatch):
    root = tmp_path / "cat"
    make_skill(root, "keep-me")
    make_skill(root, "drop-me")
    cfg = _write_catalog_cfg(tmp_path, {"a": {"path": str(root), "include": ["keep-*"]}})
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    _isolate_installed(tmp_path, monkeypatch)
    assert {s["name"] for s in sd.discover_skills()} == {"a:keep-me"}


def test_catalog_installed_name_wins_and_promoted_twin_suppressed(tmp_path, monkeypatch):
    personal = tmp_path / "personal"
    root = tmp_path / "cat"
    # name collision: alias-namespacing makes it a NON-event (different ids)…
    make_skill(personal, "seo", desc="installed")
    make_skill(root, "seo", desc="external")
    # …promoted twin: personal/promoted is a SYMLINK to the catalog dir -> the
    # catalog copy must be suppressed (realpath dedup), personal copy stays.
    make_skill(root, "promoted", desc="external")
    (personal / "promoted").symlink_to(root / "promoted")
    cfg = _write_catalog_cfg(tmp_path, {"c": {"path": str(root)}})
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    _isolate_installed(tmp_path, monkeypatch, personal=personal)
    skills = {s["name"]: s for s in sd.discover_skills()}
    assert "seo" in skills and skills["seo"]["description"] == "installed"
    assert "c:seo" in skills and skills["c:seo"]["description"] == "external"
    # the installed-side copy owns the skill (its scope is NOT a catalog scope)…
    assert "promoted" in skills
    assert not skills["promoted"]["scope"].startswith("catalog:")
    assert "c:promoted" not in skills          # …and the catalog twin is suppressed


def test_visible_scopes_include_catalogs(tmp_path, monkeypatch):
    root = tmp_path / "cat"
    root.mkdir()
    cfg = _write_catalog_cfg(tmp_path, {"anti": {"path": str(root)}})
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    assert "catalog:anti" in sd.visible_scopes()
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", tmp_path / "nope.json")
    assert not any(s.startswith("catalog:") for s in sd.visible_scopes())


# --- Claude account-synced skills (~/.claude/skills/synced/<bucket>/<name>/SKILL.md) --------


def _synced_world(tmp_path, monkeypatch, on=True, manifest=None, names=("skill-creator",)):
    personal = tmp_path / "personal"
    personal.mkdir(exist_ok=True)
    synced = personal / "synced"
    bucket = synced / "b1"
    bucket.mkdir(parents=True, exist_ok=True)
    for n in names:
        make_skill(bucket, n, desc=f"synced {n}")
    if manifest is None:
        manifest = {"skills": [{"name": n, "creatorType": "anthropic", "source": "anthropic"}
                               for n in names]}
    if manifest is not False:
        (bucket / "manifest.json").write_text(
            manifest if isinstance(manifest, str) else json.dumps(manifest))
    monkeypatch.setattr(sd, "SKILL_DIRS", [personal])
    monkeypatch.setattr(sd, "PERSONAL_ROOT", personal)
    monkeypatch.setattr(sd, "SYNCED_ROOT", synced)
    monkeypatch.setattr(sd, "SYNCED_ROOTS", on)
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))
    return personal, synced, bucket


def _by_name(skills):
    return {s["name"]: s for s in skills}


def test_synced_skill_is_namespaced_scoped_and_carries_meta(tmp_path, monkeypatch):
    _synced_world(tmp_path, monkeypatch)
    s = _by_name(sd.discover_skills())["anthropic-skills:skill-creator"]
    assert s["scope"] == "claude-synced"
    assert s["synced_meta"] == {"creatorType": "anthropic", "source": "anthropic"}
    assert "claude-synced" in sd.visible_scopes()


def test_synced_off_by_default_discovers_nothing_and_hides_scope(tmp_path, monkeypatch):
    _synced_world(tmp_path, monkeypatch, on=False)
    names = _by_name(sd.discover_skills())
    assert not any(n.startswith("anthropic-skills:") for n in names)
    assert "skill-creator" not in names          # never leaks in as a personal skill either
    assert "claude-synced" not in sd.visible_scopes()


def test_module_default_is_off(monkeypatch):
    import importlib
    import sys
    monkeypatch.delenv("SKILL_SYNCED_ROOTS", raising=False)
    try:
        assert importlib.reload(sys.modules["skill_search.skills_discovery"]).SYNCED_ROOTS is False
    finally:
        monkeypatch.undo()
        importlib.reload(sys.modules["skill_search.skills_discovery"])

def test_synced_rejects_wrong_depth_unlisted_and_bad_manifest(tmp_path, monkeypatch):
    personal, synced, bucket = _synced_world(tmp_path, monkeypatch)
    (synced / "SKILL.md").write_text("---\nname: stray\ndescription: d\n---\nb")   # depth 1
    make_skill(bucket / "a", "deep")                                               # depth 4
    make_skill(bucket, "unlisted")                                                 # not in manifest
    b2 = synced / "b2"
    make_skill(b2, "nomanifest")
    b3 = synced / "b3"
    make_skill(b3, "badmanifest")
    (b3 / "manifest.json").write_text("{not json")
    names = set(_by_name(sd.discover_skills()))
    assert names == {"anthropic-skills:skill-creator"}


def test_synced_symlink_escaping_the_root_is_rejected(tmp_path, monkeypatch):
    personal, synced, bucket = _synced_world(tmp_path, monkeypatch, names=("skill-creator", "evil"))
    outside = make_skill(tmp_path / "outside", "evil").parent
    import shutil
    shutil.rmtree(bucket / "evil")
    (bucket / "evil").symlink_to(outside, target_is_directory=True)
    names = set(_by_name(sd.discover_skills()))
    assert "anthropic-skills:evil" not in names and "evil" not in names


def test_personal_and_synced_twins_coexist_under_distinct_names(tmp_path, monkeypatch):
    personal, _synced, _b = _synced_world(tmp_path, monkeypatch)
    make_skill(personal, "skill-creator", desc="personal one")
    names = _by_name(sd.discover_skills())
    assert names["skill-creator"]["scope"] == "personal"
    assert names["anthropic-skills:skill-creator"]["scope"] == "claude-synced"


def test_two_buckets_same_name_pick_a_stable_winner(tmp_path, monkeypatch):
    _personal, synced, _b = _synced_world(tmp_path, monkeypatch)
    b0 = synced / "b0"
    make_skill(b0, "skill-creator", desc="from b0")
    (b0 / "manifest.json").write_text(json.dumps({"skills": [{"name": "skill-creator"}]}))
    first = _by_name(sd.discover_skills())["anthropic-skills:skill-creator"]["path"]
    second = _by_name(sd.discover_skills())["anthropic-skills:skill-creator"]["path"]
    assert first == second and "/b0/" in first


def test_project_scoped_symlink_does_not_suppress_catalog_twin(tmp_path, monkeypatch):
    """A CWD-local symlink (e.g., an Orca bot's .agents/skills/foo -> ondemand/foo) is not
    machine-wide, so it must NOT drop `ondemand:foo` from the shared catalog scope."""
    personal = tmp_path / "personal"
    personal.mkdir()
    cat = tmp_path / "ondemand"
    make_skill(cat, "tool-a", desc="external catalog copy")
    proj_agents = tmp_path / "bot-a" / ".agents" / "skills"
    proj_agents.mkdir(parents=True)
    (proj_agents / "tool-a").symlink_to(cat / "tool-a")
    cfg = _write_catalog_cfg(tmp_path, {"ondemand": {"path": str(cat)}})
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", cfg)
    monkeypatch.setattr(sd, "PERSONAL_ROOT", personal)
    monkeypatch.setattr(sd, "ZCODE_AGENTS_PROJECT_ROOT", proj_agents)
    monkeypatch.setattr(sd, "SKILL_DIRS", [personal, proj_agents])
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))

    skills = _by_name(sd.discover_skills())
    assert "tool-a" in skills
    assert skills["tool-a"]["scope"] == f"zcode-project:{proj_agents}"
    assert "ondemand:tool-a" in skills
    assert skills["ondemand:tool-a"]["scope"] == "catalog:ondemand"


def test_personal_roots_precede_all_project_roots_in_skill_dirs(tmp_path):
    """Every machine-wide personal/managed root must precede every CWD-local project root in
    SKILL_DIRS so a project copy (e.g. .agents/skills/memory-recall) never steals a later
    harness's personal skill (e.g. cline-personal) into a CWD-local project scope."""
    import os
    import subprocess
    import sys

    home = tmp_path / "home"
    proj = tmp_path / "proj"
    cline_dir = home / ".cline" / "data" / "settings" / "skills"
    make_skill(cline_dir, "memory-recall", desc="from cline personal")
    make_skill(proj / ".agents" / "skills", "memory-recall", desc="from project agents")
    vendor_root = str(Path(__file__).resolve().parent.parent)
    env = {
        **os.environ,
        "HOME": str(home),
        "PYTHONPATH": vendor_root,
        "SKILL_CONCIERGE_HOME": str(tmp_path / "empty-sc"),
        "SKILL_CLINE_ROOTS": "1",
        "SKILL_ZCODE_ROOTS": "1",
        "SKILL_PLUGIN_FILTER": "0",
    }
    code = (
        "import json; "
        "from skill_search import skills_discovery as sd; "
        "d = {s['name']: s['scope'] for s in sd.discover_skills()}; "
        "print(json.dumps(d))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(proj), env=env, capture_output=True, text=True, check=True,
    )
    scopes = json.loads(proc.stdout)
    assert scopes["memory-recall"] == "cline-personal"
