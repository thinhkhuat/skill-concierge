"""Tests for Orca bot parity (agy/claude/pi), Option B embeddinggemma-2:270m lock, and role-aware ranking."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "vendor" / "skill-search"


def _setup_orca_fixture(tmp_path: Path):
    bots_dir = tmp_path / ".orca" / "bots"
    cos_orca = bots_dir / "chief-of-staff" / ".orca"
    cos_orca.mkdir(parents=True)
    profiles = {
        "schema_version": 1,
        "core_floor": {"mcps": ["skill-search"], "skills": ["unlazy", "jevd"]},
        "profiles": {
            "dev": {"extra_mcps": ["graft"], "extra_skills": ["ak-cook", "ak-test"]},
            "research": {"extra_mcps": ["exa"], "extra_skills": ["tk-research"]},
            "domain": {"extra_mcps": [], "extra_skills": []},
        },
        "bots": {
            "r-d": {"runtime": "antigravity", "profile": "dev", "managed": True, "extra_skills": ["mnemosyne-ops"]},
            "builder": {"runtime": "claude", "profile": "dev", "managed": True, "extra_skills": ["ak-design"]},
            "butler": {"runtime": "pi", "profile": "domain", "managed": True, "extra_skills": ["officecli-xlsx"]},
        },
    }
    (cos_orca / "bot-profiles.json").write_text(json.dumps(profiles), encoding="utf-8")

    for name, agent in (("r-d", "antigravity"), ("builder", "claude"), ("butler", "pi")):
        bdir = bots_dir / name
        (bdir / ".agents" / "skills").mkdir(parents=True)
        (bdir / ".orca" / "wrappers").mkdir(parents=True)
        (bdir / "bot.json").write_text(json.dumps({"name": name, "agent": agent}), encoding="utf-8")
        wrapper = bdir / ".orca" / "wrappers" / "skill-search-mcp.sh"
        wrapper.write_text(
            '#!/usr/bin/env bash\nexport SKILL_CONCIERGE_HARNESS="${SKILL_CONCIERGE_HARNESS:-orca}"\n'
            'export SKILL_EMBED_MODEL="${SKILL_EMBED_MODEL:-embeddinggemma-2:270m}"\n',
            encoding="utf-8",
        )
        if agent == "antigravity":
            plug = bdir / ".agents" / "plugins" / "bot-mcps"
            (plug / "rules").mkdir(parents=True)
            cfg = plug / "mcp_config.json"
            cfg.write_text(json.dumps({"mcpServers": {"skill-search": {"command": str(wrapper), "args": []}}}), encoding="utf-8")
            os.chmod(cfg, 0o600)
            (plug / "rules" / "AGENTS.md").write_text("- `bot-mcps_skill-search` (for `skill-search`)\n", encoding="utf-8")
        else:
            (bdir / ".orca" / "bot-tools.json").write_text(
                json.dumps({"servers": [{"name": "skill-search", "command": str(wrapper), "args": []}]}),
                encoding="utf-8",
            )
    return bots_dir, cos_orca / "bot-profiles.json"


def test_orca_option_b_rejects_qwen_and_bge():
    sys.path.insert(0, str(ENGINE))
    from skill_search import orca_bots

    assert orca_bots.validate_option_b_model("embeddinggemma-2:270m", 768) == (True, "ok")
    assert orca_bots.validate_option_b_model("embeddinggemma-2:270m")[0] is True
    for bad in ("qwen3-embedding:0.6b", "BAAI/bge-m3", "bge-small-en-v1.5", "nomic-embed-text"):
        ok, reason = orca_bots.validate_option_b_model(bad, 768)
        assert not ok and reason
    ok_dim, reason_dim = orca_bots.validate_option_b_model("embeddinggemma-2:270m", 384)
    assert not ok_dim and "768" in reason_dim


def test_bot_role_aware_ranking_lifts_bot_and_profile_skills(tmp_path):
    sys.path.insert(0, str(ENGINE))
    from skill_search import orca_bots

    bots_dir, profiles_path = _setup_orca_fixture(tmp_path)
    rows = [
        {"name": "generic-skill", "description": "d", "score": 0.62, "origin": "claude"},
        {"name": "ak-cook", "description": "d", "score": 0.60, "origin": "claude"},
        {"name": "mnemosyne-ops", "description": "d", "score": 0.59, "origin": "claude"},
        {"name": "unlazy", "description": "d", "score": 0.58, "origin": "claude"},
        {"name": "low-noise", "description": "d", "score": 0.10, "origin": "claude"},
    ]
    ranked = orca_bots.apply_bot_role_ranking(
        rows, "r-d", bots_dir=bots_dir, profiles_path=profiles_path
    )
    # mnemosyne-ops (0.59 + 0.06 = 0.65) > ak-cook (0.60 + 0.04 = 0.64) > generic-skill (0.62) > unlazy (0.58 + 0.02 = 0.60)
    assert [r["name"] for r in ranked[:4]] == ["mnemosyne-ops", "ak-cook", "generic-skill", "unlazy"]
    assert ranked[0]["bot_tier"] == "bot_extra"
    assert ranked[0]["base_score"] == 0.59
    assert ranked[-1]["name"] == "low-noise" and ranked[-1]["score"] == 0.10


def test_search_skills_with_bot_uses_role_ranking_and_reports_meta(tmp_path, monkeypatch):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SKILL_", "HERMES_"))}
    bots_dir, profiles_path = _setup_orca_fixture(tmp_path)
    env.update(
        HOME=str(tmp_path),
        PYTHONPATH=str(ENGINE),
        SKILL_QDRANT_URL="http://127.0.0.1:9",
        SKILL_VECTOR_SIZE="768",
        SKILL_EMBED_BACKEND="ollama",
        SKILL_EMBED_MODEL="embeddinggemma-2:270m",
        SKILL_META_PATH=str(tmp_path / "meta.json"),
        SKILL_TRIGGERS=str(tmp_path / "none.json"),
        SKILL_CONCIERGE_CATALOG_ROOTS=str(tmp_path / "none-cat.json"),
        SKILL_ORCA_BOTS_DIR=str(bots_dir),
        SKILL_ORCA_BOT_PROFILES=str(profiles_path),
    )
    probe = """
import json
from skill_search import server
server.embed_queries = lambda qs: [[0.1] * 768 for _ in qs]
server._qdrant.query_groups = lambda coll, vec, group_by, limit, filter=None: [
    {"id": "generic-skill", "hits": [{"score": 0.72, "payload": {"name": "generic-skill", "description": "g", "scope": "personal"}}]},
    {"id": "mnemosyne-ops", "hits": [{"score": 0.70, "payload": {"name": "mnemosyne-ops", "description": "m", "scope": "personal"}}]},
]
print(server.search_skills("memory sync", bot="r-d"))
"""
    res = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["bot"] == "r-d"
    assert out["bot_profile"] == "dev"
    assert out["bot_runtime"] == "antigravity"
    assert out["embed_model"] == "embeddinggemma-2:270m"
    assert out["option_b_compliant"] is True
    assert out["results"][0]["name"] == "mnemosyne-ops"


def test_harness_detector_and_doctrine_support_orca_and_pi():
    sys.path.insert(0, str(ROOT / "hooks" / "scripts"))
    import harness
    import importlib

    importlib.reload(harness)
    assert harness.running_harness("/tmp/x") == "claude"
    os.environ["SKILL_CONCIERGE_HARNESS"] = "agy"
    try:
        assert harness.running_harness("/tmp/x") == "orca"
        os.environ["SKILL_CONCIERGE_HARNESS"] = "pi"
        assert harness.running_harness("/tmp/x") == "pi"
    finally:
        os.environ.pop("SKILL_CONCIERGE_HARNESS", None)
    assert harness.running_harness("/Users/example/.orca/bots/r-d/hook.py") == "orca"


def test_audit_orca_fleet_checks_agy_claude_pi_parity(tmp_path):
    sys.path.insert(0, str(ENGINE))
    from skill_search import orca_bots

    bots_dir, profiles_path = _setup_orca_fixture(tmp_path)
    rep = orca_bots.audit_orca_fleet(bots_dir=bots_dir, profiles_path=profiles_path)
    assert rep["ok"] is True, rep
    assert set(rep["bots"]) == {"r-d", "builder", "butler"}
    # Corrupt r-d wrapper with BGE -> audit must fail loudly
    (bots_dir / "r-d" / ".orca" / "wrappers" / "skill-search-mcp.sh").write_text(
        'export SKILL_EMBED_MODEL="BAAI/bge-m3"\n', encoding="utf-8"
    )
    rep_bad = orca_bots.audit_orca_fleet(bots_dir=bots_dir, profiles_path=profiles_path)
    assert rep_bad["ok"] is False
    assert any("r-d" in p for p in rep_bad["problems"])


PLUGIN = "skill-concierge@skill-concierge"


def _claude_home(tmp_path: Path, *, enabled=True, servers=("skill-search",)):
    """A fake ~/.claude: the plugin switched on in user settings and installed with an .mcp.json."""
    home = tmp_path / "claude-home"
    install = home / "plugins" / "cache" / "skill-concierge"
    install.mkdir(parents=True)
    (install / ".mcp.json").write_text(json.dumps({"mcpServers": {s: {} for s in servers}}), encoding="utf-8")
    settings, registry = home / "settings.json", home / "plugins" / "installed_plugins.json"
    settings.write_text(json.dumps({"enabledPlugins": {PLUGIN: enabled}}), encoding="utf-8")
    registry.write_text(json.dumps({"plugins": {PLUGIN: [{"scope": "user", "installPath": str(install)}]}}),
                        encoding="utf-8")
    return settings, registry


def _drop_direct_entries(bots_dir: Path):
    """What the fleet sync writes for a bot whose plugin already has skill-search: no direct entry."""
    for bot in ("builder", "butler"):
        (bots_dir / bot / ".orca" / "bot-tools.json").write_text('{"servers": []}', encoding="utf-8")


def _audit(bots_dir, profiles_path, settings, registry):
    sys.path.insert(0, str(ENGINE))
    from skill_search import orca_bots

    return orca_bots.audit_orca_fleet(bots_dir=bots_dir, profiles_path=profiles_path,
                                      user_settings=settings, plugin_registry=registry)


def test_audit_counts_the_claude_plugin_for_claude_bots_only(tmp_path):
    bots_dir, profiles_path = _setup_orca_fixture(tmp_path)
    _drop_direct_entries(bots_dir)
    rep = _audit(bots_dir, profiles_path, *_claude_home(tmp_path))
    assert rep["bots"]["builder"]["ok"] and rep["bots"]["builder"]["skill_search_via_plugin"]
    assert rep["problems"] == ["butler: .orca/bot-tools.json missing skill-search"]   # pi loads no Claude plugin


@pytest.mark.parametrize("case", ["off_for_user", "off_in_bot_project", "off_in_bot_local", "not_installed",
                                  "installed_for_another_project", "no_server_in_plugin",
                                  "profile_wants_direct_entry"])
def test_audit_still_warns_when_the_plugin_does_not_cover_the_claude_bot(tmp_path, case):
    bots_dir, profiles_path = _setup_orca_fixture(tmp_path)
    _drop_direct_entries(bots_dir)
    settings, registry = _claude_home(tmp_path, enabled=case != "off_for_user",
                                      servers=() if case == "no_server_in_plugin" else ("skill-search",))
    off = json.dumps({"enabledPlugins": {PLUGIN: False}})
    if case in ("off_in_bot_project", "off_in_bot_local"):
        (bots_dir / "builder" / ".claude").mkdir()
        name = "settings.json" if case == "off_in_bot_project" else "settings.local.json"
        (bots_dir / "builder" / ".claude" / name).write_text(off, encoding="utf-8")
    elif case == "not_installed":
        registry.write_text('{"plugins": {}}', encoding="utf-8")
    elif case == "installed_for_another_project":
        data = json.loads(registry.read_text(encoding="utf-8"))
        data["plugins"][PLUGIN][0].update(scope="project", projectPath=str(tmp_path / "elsewhere"))
        registry.write_text(json.dumps(data), encoding="utf-8")
    elif case == "profile_wants_direct_entry":
        cfg = json.loads(profiles_path.read_text(encoding="utf-8"))
        cfg["bots"]["builder"]["direct_mcps"] = ["skill-search"]
        profiles_path.write_text(json.dumps(cfg), encoding="utf-8")
    rep = _audit(bots_dir, profiles_path, settings, registry)
    assert "builder: .orca/bot-tools.json missing skill-search" in rep["problems"]
    assert not rep["bots"]["builder"]["skill_search_via_plugin"]


def test_doctor_orca_row_reports_plugin_covered_bots_as_aligned(tmp_path, monkeypatch):
    bots_dir, profiles_path = _setup_orca_fixture(tmp_path)
    (bots_dir / "builder" / ".orca" / "bot-tools.json").write_text('{"servers": []}', encoding="utf-8")
    settings, registry = _claude_home(tmp_path)
    monkeypatch.setenv("SKILL_ORCA_BOTS_DIR", str(bots_dir))
    monkeypatch.setenv("SKILL_ORCA_BOT_PROFILES", str(profiles_path))
    spec = importlib.util.spec_from_file_location("doctor_orca_row", ROOT / "scripts" / "doctor.py")
    doctor = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec.loader.exec_module(doctor)
    monkeypatch.setattr(doctor, "_MCP_ENV", {})   # the embedder settings of this shell are not under test
    monkeypatch.setattr(doctor, "SETTINGS", settings)
    monkeypatch.setattr(doctor, "CLAUDE_PLUGINS_FILE", registry)
    row = doctor.check_orca()
    assert row["status"] == doctor.OK, row
    assert row["detail"].startswith("3/3 managed bot(s) aligned")
    assert "1 get skill-search from the Claude plugin" in row["detail"]
