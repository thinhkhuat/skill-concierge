"""Tests for scripts/refresh_claude_cache.sh (backup perms, same-version refresh, strict verify, safe re-run)."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "refresh_claude_cache.sh"
BASE_COMMIT = "c3ea89b9fdf61d890edf25dee0301f307ae02517"


def _make_fake_repo(tmp_path: Path, *, real_helpers: bool = True) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    (repo / ".claude-plugin").mkdir(parents=True)
    (repo / "hooks" / "scripts").mkdir(parents=True)
    (repo / "scripts").mkdir(parents=True)
    (repo / "bin").mkdir(parents=True)
    (repo / "adapters" / "claude-code").mkdir(parents=True)
    (repo / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "skill-concierge", "version": "0.78.0"}), encoding="utf-8"
    )
    enforcer_src = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{BASE_COMMIT}:hooks/scripts/enforcer.py"])
    (repo / "hooks" / "scripts" / "enforcer.py").write_bytes(enforcer_src)
    (repo / "hooks" / "scripts" / "agy_preinvocation.py").write_bytes(
        (ROOT / "hooks" / "scripts" / "agy_preinvocation.py").read_bytes()
    )
    (repo / "hooks" / "scripts" / "agy_posttooluse.py").write_bytes(
        (ROOT / "hooks" / "scripts" / "agy_posttooluse.py").read_bytes()
    )
    (repo / "scripts" / "cache_sync.py").write_bytes((ROOT / "scripts" / "cache_sync.py").read_bytes())
    (repo / "bin" / "skill-search-mcp").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    os.chmod(repo / "bin" / "skill-search-mcp", 0o755)
    if real_helpers:
        shutil.copytree(ROOT / "adapters" / "lib", repo / "adapters" / "lib")
        shutil.copy2(ROOT / "adapters" / "claude-code" / "install.sh", repo / "adapters" / "claude-code" / "install.sh")
    else:
        inst = repo / "adapters" / "claude-code" / "install.sh"
        inst.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    os.chmod(repo / "adapters" / "claude-code" / "install.sh", 0o755)

    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Thinh Khuat"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "thinh.khuat@gmail.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "fixture head"], check=True)
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    return repo, head


def _seed_c3ea89b_home(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    home = tmp_path / "home"
    cache = home / ".claude" / "plugins" / "cache" / "skill-concierge" / "skill-concierge" / "0.78.0"
    (cache / ".claude-plugin").mkdir(parents=True)
    (cache / "hooks" / "scripts").mkdir(parents=True)
    (cache / "scripts").mkdir(parents=True)
    (cache / "bin").mkdir(parents=True)
    (cache / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "skill-concierge", "version": "0.78.0"}), encoding="utf-8"
    )
    for rel in ("hooks/scripts/enforcer.py", "hooks/scripts/agy_preinvocation.py", "scripts/cache_sync.py"):
        data = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{BASE_COMMIT}:{rel}"])
        (cache / rel).write_bytes(data)
    (cache / "bin" / "skill-search-mcp").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    os.chmod(cache / "bin" / "skill-search-mcp", 0o755)
    reg = home / ".claude" / "plugins" / "installed_plugins.json"
    reg.write_text(
        json.dumps({"plugins": {"skill-concierge@skill-concierge": [
            {"version": "0.78.0", "installPath": str(cache), "scope": "user", "gitCommitSha": BASE_COMMIT}
        ]}}),
        encoding="utf-8",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_claude = fake_bin / "claude"
    fake_claude.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    os.chmod(fake_claude, 0o755)
    return home, cache, reg, fake_bin


def test_dry_run_same_version_refresh_perms_and_rerun_guard(tmp_path: Path):
    repo, head = _make_fake_repo(tmp_path, real_helpers=True)
    home, cache, reg, fake_bin = _seed_c3ea89b_home(tmp_path)
    backup_dir = tmp_path / "archive"
    env = {**os.environ, "HOME": str(home), "PATH": f"{fake_bin}:{os.environ['PATH']}"}

    # Untracked macOS Finder noise inside SSOT must not trip post-apply verification.
    (repo / "hooks" / ".DS_Store").write_bytes(b"finder")

    dry = subprocess.run(["bash", str(SCRIPT), "--root", str(repo), "--backup-dir", str(backup_dir)],
                         env=env, capture_output=True, text=True, timeout=15)
    assert dry.returncode == 0, dry.stderr
    assert "Dry run only" in dry.stdout
    assert BASE_COMMIT[:8] in dry.stdout
    assert not backup_dir.exists()

    app = subprocess.run(["bash", str(SCRIPT), "--root", str(repo), "--backup-dir", str(backup_dir), "--apply"],
                         env=env, capture_output=True, text=True, timeout=30)
    assert app.returncode == 0, app.stderr + app.stdout
    assert "Post-apply verify: OK" in app.stdout

    # P1 #1: Backup directory must be 0700 and every file inside must be 0600.
    assert stat.S_IMODE(backup_dir.stat().st_mode) == 0o700
    for name in ("installed_plugins.json", "cache-backup.tar.gz", "SHA256SUMS"):
        assert stat.S_IMODE((backup_dir / name).stat().st_mode) == 0o600

    # P2: Explicit SHA256SUMS list — SHA256SUMS never hashes itself.
    sums_text = (backup_dir / "SHA256SUMS").read_text(encoding="utf-8")
    listed = [line.split()[-1] for line in sums_text.splitlines() if line.strip()]
    assert listed == ["installed_plugins.json", "cache-backup.tar.gz"]
    assert "SHA256SUMS" not in listed
    chk = subprocess.run(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=backup_dir, capture_output=True, text=True)
    assert chk.returncode == 0, chk.stdout + chk.stderr

    # P1 #2: Same-version 0.78.0 cache (same enforcer.py as HEAD) actually refreshed cleanly.
    assert (cache / "hooks" / "scripts" / "agy_posttooluse.py").is_file()
    assert "TOTAL_BUDGET_S, MIN_REMAINING_S = 1.000, 0.005" in (
        cache / "hooks" / "scripts" / "agy_preinvocation.py"
    ).read_text(encoding="utf-8")
    rec = json.loads(reg.read_text(encoding="utf-8"))["plugins"]["skill-concierge@skill-concierge"][0]
    assert rec["gitCommitSha"] == head
    assert rec["version"] == "0.78.0"

    # P2: Re-running --apply on an existing non-empty --backup-dir refuses cleanly and preserves SHA256SUMS.
    rerun = subprocess.run(["bash", str(SCRIPT), "--root", str(repo), "--backup-dir", str(backup_dir), "--apply"],
                           env=env, capture_output=True, text=True, timeout=15)
    assert rerun.returncode != 0
    assert "refusing to overwrite non-empty backup directory" in rerun.stderr
    assert (backup_dir / "SHA256SUMS").read_text(encoding="utf-8") == sums_text
    chk2 = subprocess.run(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=backup_dir, capture_output=True, text=True)
    assert chk2.returncode == 0, chk2.stdout + chk2.stderr


def test_apply_fails_nonzero_when_post_apply_drift_remains(tmp_path: Path):
    repo, _head = _make_fake_repo(tmp_path, real_helpers=False)
    home, _cache, _reg, fake_bin = _seed_c3ea89b_home(tmp_path)
    backup_dir = tmp_path / "archive-fail"
    env = {**os.environ, "HOME": str(home), "PATH": f"{fake_bin}:{os.environ['PATH']}"}

    res = subprocess.run(["bash", str(SCRIPT), "--root", str(repo), "--backup-dir", str(backup_dir), "--apply"],
                         env=env, capture_output=True, text=True, timeout=15)
    assert res.returncode != 0
    assert "drift remains" in res.stderr or "drifted:" in res.stderr
