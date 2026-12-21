"""Tests for scripts/refresh_claude_cache.sh (non-destructive backup + refresh)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "refresh_claude_cache.sh"


def _make_fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".claude-plugin").mkdir(parents=True)
    (repo / "hooks" / "scripts").mkdir(parents=True)
    (repo / "scripts").mkdir(parents=True)
    (repo / "adapters" / "claude-code").mkdir(parents=True)
    (repo / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "skill-concierge", "version": "0.78.0"}), encoding="utf-8")
    (repo / "hooks" / "scripts" / "enforcer.py").write_text("# new\n", encoding="utf-8")
    (repo / "scripts" / "cache_sync.py").write_text((ROOT / "scripts" / "cache_sync.py").read_text(encoding="utf-8"), encoding="utf-8")
    inst = repo / "adapters" / "claude-code" / "install.sh"
    inst.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "echo \"INSTALL_CALLED:$*\" > \"$HOME/install_called\"\n",
        encoding="utf-8",
    )
    os.chmod(inst, 0o755)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Thinh Khuat"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "thinh.khuat@gmail.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
    return repo


def _make_fake_home(tmp_path: Path) -> tuple[Path, Path]:
    home = tmp_path / "home"
    cache = home / ".claude" / "plugins" / "cache" / "skill-concierge" / "skill-concierge" / "0.78.0"
    (cache / ".claude-plugin").mkdir(parents=True)
    (cache / "hooks" / "scripts").mkdir(parents=True)
    (cache / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "skill-concierge", "version": "0.78.0"}), encoding="utf-8")
    (cache / "hooks" / "scripts" / "enforcer.py").write_text("# old\n", encoding="utf-8")
    reg = home / ".claude" / "plugins" / "installed_plugins.json"
    reg.write_text(
        json.dumps({"plugins": {"skill-concierge@skill-concierge": [
            {"version": "0.78.0", "installPath": str(cache), "gitCommitSha": "38d0a0e1e6dc0d08a42bc8fc1294f727fd73a47b"}
        ]}}),
        encoding="utf-8",
    )
    return home, cache


def test_dry_run_makes_no_writes_and_apply_archives_with_sha256(tmp_path: Path):
    repo = _make_fake_repo(tmp_path)
    home, cache = _make_fake_home(tmp_path)
    backup_dir = tmp_path / "archive"
    env = {**os.environ, "HOME": str(home)}

    dry = subprocess.run(["bash", str(SCRIPT), "--root", str(repo), "--backup-dir", str(backup_dir)],
                         env=env, capture_output=True, text=True, timeout=15)
    assert dry.returncode == 0, dry.stderr
    assert "Dry run only" in dry.stdout
    assert "38d0a0e1" in dry.stdout
    assert not backup_dir.exists()
    assert not (home / "install_called").exists()

    app = subprocess.run(["bash", str(SCRIPT), "--root", str(repo), "--backup-dir", str(backup_dir), "--apply"],
                         env=env, capture_output=True, text=True, timeout=15)
    assert app.returncode == 0, app.stderr + app.stdout
    assert (backup_dir / "installed_plugins.json").is_file()
    assert (backup_dir / "cache-backup.tar.gz").is_file()
    assert (backup_dir / "SHA256SUMS").is_file()
    assert "Backup verified" in app.stdout
    chk = subprocess.run(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=backup_dir, capture_output=True, text=True)
    assert chk.returncode == 0, chk.stdout + chk.stderr
    assert (home / "install_called").read_text(encoding="utf-8").strip() == f"INSTALL_CALLED:--root {repo}"
    # Non-destructive: old cache dir was not wiped by this wrapper.
    assert (cache / "hooks" / "scripts" / "enforcer.py").read_text(encoding="utf-8") == "# old\n"
