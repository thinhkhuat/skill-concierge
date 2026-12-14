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
