"""Tests for seamless on-demand external catalog discovery & materialization (MCP + CLI)."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "vendor" / "skill-search"
CATALOGS_CLI = ROOT / "scripts" / "catalogs.py"


def _make_skill(folder: Path, name: str, desc: str = "On-demand helper", body: str = "Do work.") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scripts").mkdir(exist_ok=True)
    (folder / "scripts" / "helper.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    md = folder / "SKILL.md"
    md.write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n{body}\n", encoding="utf-8")
    return md


def _isolated_env(home: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SKILL_", "HERMES_"))}
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        HERMES_HOME=str(home / ".hermes"),
        PYTHONPATH=str(ENGINE),
        SKILL_QDRANT_URL="http://127.0.0.1:9",
        SKILL_VECTOR_SIZE="384",
        SKILL_META_PATH=str(home / "meta.json"),
        SKILL_TRIGGERS=str(home / "none.json"),
        SKILL_CONCIERGE_CATALOG_ROOTS=str(home / ".claude" / "skill-concierge" / "catalog-roots.json"),
        SKILL_CONCIERGE_BLOCKLIST=str(home / ".claude" / "skill-concierge" / "blocklist.json"),
        SKILL_PROMOTE_DIR=str(home / ".claude" / "skills"),
        SKILL_ORCA_BOTS_DIR=str(home / ".orca" / "bots"),
    )
    env.update(extra)
    return env


def test_ondemand_dir_alongside_personal_is_auto_discovered_without_config(tmp_path):
    """~/.claude/skills-ondemand alongside ~/.claude/skills stays indexed & retrievable even
    when catalog-roots.json does not exist yet."""
    ondemand = tmp_path / ".claude" / "skills-ondemand"
    _make_skill(ondemand / "alpha-tool", "alpha-tool", desc="Analyze packets")
    (tmp_path / ".claude" / "skills").mkdir(parents=True, exist_ok=True)

    probe = (
        "import json; from skill_search import skills_discovery as sd; "
        "skills = {s['name']: s for s in sd.discover_skills()}; "
        "print(json.dumps({'names': sorted(skills), 'scopes': sorted(sd.visible_scopes())}))"
    )
    res = subprocess.run(
        [sys.executable, "-c", probe],
        env=_isolated_env(tmp_path),
        capture_output=True, text=True, timeout=60, cwd=str(tmp_path),
    )
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout.strip().splitlines()[-1])
    assert "ondemand:alpha-tool" in data["names"]
    assert "catalog:ondemand" in data["scopes"]


def test_mcp_materialize_skill_and_get_skill_materialize(tmp_path):
    """MCP materialize_skill and get_skill(..., materialize=True) materialize ondemand skills
    idempotently into ~/.claude/skills/ and Orca bot .agents/skills/ while respecting blocklist."""
    ondemand = tmp_path / ".claude" / "skills-ondemand"
    _make_skill(ondemand / "beta-tool", "beta-tool", body="BETA BODY")
    _make_skill(ondemand / "blocked-tool", "blocked-tool", body="SECRET")
    (tmp_path / ".claude" / "skill-concierge").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude" / "skill-concierge" / "blocklist.json").write_text(
        json.dumps({"blocked": ["ondemand:blocked-tool"]}), encoding="utf-8"
    )
    bot_dir = tmp_path / ".orca" / "bots" / "r-d"
    (bot_dir / ".agents" / "skills").mkdir(parents=True, exist_ok=True)

    probe = """
import json
from skill_search import server
r1 = json.loads(server.materialize_skill("beta-tool"))
r2 = json.loads(server.materialize_skill("beta-tool"))
r_bot = json.loads(server.materialize_skill("ondemand:beta-tool", bot="r-d"))
r_blk = json.loads(server.materialize_skill("blocked-tool"))
txt = server.get_skill("beta-tool", materialize=True)
print(json.dumps({"r1": r1, "r2": r2, "r_bot": r_bot, "r_blk": r_blk, "txt": txt}))
"""
    res = subprocess.run(
        [sys.executable, "-c", probe],
        env=_isolated_env(tmp_path),
        capture_output=True, text=True, timeout=60, cwd=str(tmp_path),
    )
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out["r1"]["status"] == "materialized"
    assert (tmp_path / ".claude" / "skills" / "beta-tool" / "SKILL.md").is_file()
    assert out["r2"]["status"] == "already_materialized"
    assert out["r_bot"]["status"] == "materialized"
    assert (bot_dir / ".agents" / "skills" / "beta-tool" / "SKILL.md").is_file()
    assert "blocklist" in out["r_blk"]["error"]
    assert "BETA BODY" in out["txt"]
    assert "Materialized:" in out["txt"]


def test_cli_catalogs_materialize_and_demote_json(tmp_path):
    """catalogs.py materialize / demote work via CLI with --json and guard collisions."""
    ondemand = tmp_path / ".claude" / "skills-ondemand"
    _make_skill(ondemand / "gamma-tool", "gamma-tool")
    (tmp_path / ".claude" / "skills" / "existing").mkdir(parents=True, exist_ok=True)
    _make_skill(ondemand / "existing", "existing")

    env = _isolated_env(tmp_path)
    r_ok = subprocess.run(
        [sys.executable, str(CATALOGS_CLI), "materialize", "gamma-tool", "--json"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_ok.returncode == 0, r_ok.stderr
    d_ok = json.loads(r_ok.stdout)
    assert d_ok["status"] == "materialized"
    assert (tmp_path / ".claude" / "skills" / "gamma-tool").is_symlink()

    r_col = subprocess.run(
        [sys.executable, str(CATALOGS_CLI), "materialize", "existing", "--json"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_col.returncode != 0
    assert "collision" in (r_col.stdout + r_col.stderr).lower()

    r_dem = subprocess.run(
        [sys.executable, str(CATALOGS_CLI), "demote", "gamma-tool", "--json"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_dem.returncode == 0, r_dem.stderr
    assert json.loads(r_dem.stdout)["status"] == "demoted"
    assert not (tmp_path / ".claude" / "skills" / "gamma-tool").exists()
