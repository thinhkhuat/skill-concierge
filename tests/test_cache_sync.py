"""Tests for scripts/cache_sync.py: cross-harness cache drift check, dry-run, and SHA-256 backed sync."""
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cache_sync.py"


def _make_fake_ssot(tmp_path: Path) -> Path:
    ssot = tmp_path / "ssot"
    (ssot / "hooks" / "scripts").mkdir(parents=True)
    (ssot / "scripts").mkdir(parents=True)
    (ssot / "bin").mkdir(parents=True)
    (ssot / "vendor" / "skill-search" / "skill_search").mkdir(parents=True)
    (ssot / ".claude-plugin").mkdir(parents=True)
    (ssot / ".codex-plugin").mkdir(parents=True)

    (ssot / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "skill-concierge", "version": "1.2.3"}), encoding="utf-8")
    (ssot / ".codex-plugin" / "plugin.json").write_text(json.dumps({"name": "skill-concierge", "version": "1.2.3"}), encoding="utf-8")
    (ssot / "package.json").write_text(json.dumps({"name": "skill-concierge", "version": "1.2.3"}), encoding="utf-8")
    (ssot / ".mcp.json").write_text(json.dumps({"mcpServers": {"skill-search": {"command": "bin/skill-search-mcp"}}}), encoding="utf-8")
    (ssot / "hooks" / "scripts" / "enforcer.py").write_text("# v1.2.3\n", encoding="utf-8")
    (ssot / "scripts" / "doctor.py").write_text("# doctor v1.2.3\n", encoding="utf-8")
    (ssot / "bin" / "skill-search-mcp").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
    os.chmod(ssot / "bin" / "skill-search-mcp", 0o755)
    (ssot / "vendor" / "skill-search" / "skill_search" / "server.py").write_text("# server v1.2.3\n", encoding="utf-8")
    return ssot


def _seed_harness_caches(home: Path, ssot: Path, *, drift_codex: bool = False, drift_omp: bool = False) -> dict[str, Path]:
    import shutil

    claude_cache = home / ".claude" / "plugins" / "cache" / "skill-concierge" / "skill-concierge" / "1.2.3"
    codex_cache = home / ".codex" / "plugins" / "cache" / "skill-concierge" / "skill-concierge" / "1.2.3"
    omp_cache = home / ".omp" / "plugins" / "cache" / "plugins" / "skill-concierge___skill-concierge___1.2.3"
    zcode_cache = home / ".zcode" / "cli" / "plugins" / "cache" / "skill-concierge" / "skill-concierge" / "1.2.3"

    for c in (claude_cache, codex_cache, omp_cache, zcode_cache):
        shutil.copytree(ssot, c)

    (home / ".claude" / "plugins").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"plugins": {"skill-concierge@skill-concierge": [{"version": "1.2.3", "installPath": str(claude_cache)}]}}),
        encoding="utf-8",
    )
    (home / ".omp" / "plugins").mkdir(parents=True, exist_ok=True)
    (home / ".omp" / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"plugins": {"skill-concierge@skill-concierge": [{"version": "1.2.3", "installPath": str(omp_cache)}]}}),
        encoding="utf-8",
    )
    (home / ".zcode" / "cli" / "plugins").mkdir(parents=True, exist_ok=True)
    (home / ".zcode" / "cli" / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"plugins": {"skill-concierge@skill-concierge": {"version": "1.2.3", "installPath": str(zcode_cache)}}}),
        encoding="utf-8",
    )

    if drift_codex:
        (codex_cache / "hooks" / "scripts" / "enforcer.py").write_text("# stale codex cache\n", encoding="utf-8")
    if drift_omp:
        (omp_cache / "vendor" / "skill-search" / "skill_search" / "server.py").write_text("# stale omp cache\n", encoding="utf-8")

    return {"claude": claude_cache, "codex": codex_cache, "omp": omp_cache, "zcode": zcode_cache}


def _seed_orca_bots(home: Path, ssot: Path, *, drift_bot: bool = False) -> Path:
    bots = home / ".orca" / "bots"
    cos_orca = bots / "chief-of-staff" / ".orca"
    cos_orca.mkdir(parents=True)
    (cos_orca / "bot-profiles.json").write_text(
        json.dumps({
            "schema_version": 1,
            "bots": {"r-d": {"runtime": "antigravity", "managed": True}},
        }),
        encoding="utf-8",
    )
    bot_dir = bots / "r-d"
    (bot_dir / ".orca" / "wrappers").mkdir(parents=True)
    (bot_dir / "bot.json").write_text(json.dumps({"name": "r-d", "agent": "antigravity"}), encoding="utf-8")
    wrapper = bot_dir / ".orca" / "wrappers" / "skill-search-mcp.sh"
    model = "BAAI/bge-m3" if drift_bot else "embeddinggemma-2:270m"
    wrapper.write_text(
        f'#!/usr/bin/env bash\nexport SKILL_EMBED_MODEL="{model}"\nexec "{ssot / "bin" / "skill-search-mcp"}" "$@"\n',
        encoding="utf-8",
    )
    os.chmod(wrapper, 0o755)
    plug = bot_dir / ".agents" / "plugins" / "bot-mcps"
    (plug / "rules").mkdir(parents=True)
    cfg = plug / "mcp_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"skill-search": {"command": str(wrapper), "args": []}}}), encoding="utf-8")
    os.chmod(cfg, 0o644 if drift_bot else 0o600)
    (plug / "rules" / "AGENTS.md").write_text("- `bot-mcps_skill-search` (`skill-search`)\n", encoding="utf-8")
    return bots


def test_cache_sync_check_clean_and_absent(tmp_path):
    ssot = _make_fake_ssot(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    _seed_harness_caches(home, ssot)
    _seed_orca_bots(home, ssot)

    env = {**os.environ, "HOME": str(home)}
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ssot), "--check", "--json"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    data = json.loads(res.stdout)
    assert data["ok"] is True
    assert data["drifted"] == []
    assert set(data["clean"]) == {"claude", "codex", "omp", "zcode", "orca"}


def test_cache_sync_detects_drift_dry_run_and_syncs_with_sha256_backup(tmp_path):
    ssot = _make_fake_ssot(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    caches = _seed_harness_caches(home, ssot, drift_codex=True, drift_omp=True)
    _seed_orca_bots(home, ssot, drift_bot=True)
    backup_root = tmp_path / "backups"
    env = {**os.environ, "HOME": str(home)}

    # 1. --check exits 1 and names codex, omp, orca
    chk = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ssot), "--check", "--json"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert chk.returncode == 1
    chk_data = json.loads(chk.stdout)
    assert chk_data["ok"] is False
    assert set(chk_data["drifted"]) == {"codex", "omp", "orca"}

    # 2. --sync --dry-run leaves drifted files untouched and creates no backup
    dry = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ssot), "--sync", "--dry-run", "--backup-dir", str(backup_root), "--json"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert dry.returncode == 0, dry.stderr
    assert "stale codex cache" in (caches["codex"] / "hooks" / "scripts" / "enforcer.py").read_text(encoding="utf-8")
    assert not backup_root.exists()

    # 3. Real --sync backs up old files with SHA256SUMS, updates drifted caches, fixes Orca Option B & 0600 mode
    syn = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ssot), "--sync", "--backup-dir", str(backup_root), "--json"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert syn.returncode == 0, syn.stderr + syn.stdout
    syn_data = json.loads(syn.stdout)
    assert set(syn_data["synced"]) == {"codex", "omp", "orca"}
    bdir = Path(syn_data["backup_dir"])
    sums_file = bdir / "SHA256SUMS"
    assert sums_file.is_file()
    for line in sums_file.read_text(encoding="utf-8").splitlines():
        expected_hash, rel = line.split("  ", 1)
        actual = hashlib.sha256((bdir / rel).read_bytes()).hexdigest()
        assert actual == expected_hash
    # Old drifted content was preserved in backup
    assert "stale codex cache" in (bdir / "codex" / "hooks" / "scripts" / "enforcer.py").read_text(encoding="utf-8")
    # Synced caches now match SSOT and Orca wrapper is back to embeddinggemma-2:270m + 0600
    assert (caches["codex"] / "hooks" / "scripts" / "enforcer.py").read_text(encoding="utf-8") == "# v1.2.3\n"
    cfg = home / ".orca" / "bots" / "r-d" / ".agents" / "plugins" / "bot-mcps" / "mcp_config.json"
    assert stat.S_IMODE(cfg.lstat().st_mode) == 0o600
    wrapper_txt = (home / ".orca" / "bots" / "r-d" / ".orca" / "wrappers" / "skill-search-mcp.sh").read_text(encoding="utf-8")
    assert "embeddinggemma-2:270m" in wrapper_txt
    assert "bge-m3" not in wrapper_txt

    # 4. Re-running --check now exits 0 cleanly
    chk2 = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ssot), "--check", "--json"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert chk2.returncode == 0, chk2.stdout
