#!/usr/bin/env python3
"""Cross-harness cache drift checker & syncer with SHA-256 backup.

Covers Claude Code, Codex, OMP, ZCode plugin caches and Orca bot plugin/wrapper caches.
Default mode (--check) is read-only; --sync backs up every drifted target into a
timestamped archive directory with SHA256SUMS before writing any change.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
OPTION_B_MODEL = "embeddinggemma-2:270m"
FORBIDDEN_EMBED_PATTERNS = ("qwen", "bge", "nomic", "minilm")

_SYNC_REL_FILES = (
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    ".codex-plugin/plugin.json",
    "package.json",
    ".mcp.json",
)
_SYNC_REL_DIRS = (
    "hooks",
    "scripts",
    "bin",
    "vendor/skill-search/skill_search",
)
_SKIP_PARTS = ("__pycache__", ".pytest_cache", ".venv", "node_modules", ".git")
_SKIP_SUFFIXES = (".pyc", ".pyo", ".swp", ".tmp")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _iter_ssot_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in _SYNC_REL_FILES:
        p = root / rel
        if p.is_file():
            files.append(Path(rel))
    for drel in _SYNC_REL_DIRS:
        base = root / drel
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root)
            if any(part in _SKIP_PARTS for part in rel.parts):
                continue
            if rel.name.endswith(_SKIP_SUFFIXES):
                continue
            files.append(rel)
    return files


def _semver_tuple(name: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", name)
    return tuple(int(n) for n in nums) if nums else (0,)


def _find_installed_path(plugins_file: Path, prefix: str = "skill-concierge") -> Path | None:
    data = _read_json(plugins_file)
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        return None
    for key, val in plugins.items():
        if not str(key).startswith(prefix):
            continue
        entry = val[0] if isinstance(val, list) and val else val
        if isinstance(entry, dict):
            ip = entry.get("installPath")
            if isinstance(ip, str) and ip:
                p = Path(ip)
                if p.is_dir():
                    return p
    return None


def _highest_cache_dir(base: Path, *, prefix: str = "") -> Path | None:
    if not base.is_dir():
        return None
    cands = [p for p in base.iterdir() if p.is_dir() and (not prefix or p.name.startswith(prefix))]
    if not cands:
        return None
    cands.sort(key=lambda p: _semver_tuple(p.name))
    return cands[-1]


def _resolve_harness_cache(target: str, home: Path) -> Path | None:
    if target == "claude":
        return (
            _find_installed_path(home / ".claude" / "plugins" / "installed_plugins.json")
            or _highest_cache_dir(home / ".claude" / "plugins" / "cache" / "skill-concierge" / "skill-concierge")
        )
    if target == "codex":
        return _highest_cache_dir(home / ".codex" / "plugins" / "cache" / "skill-concierge" / "skill-concierge")
    if target == "omp":
        return (
            _find_installed_path(home / ".omp" / "plugins" / "installed_plugins.json")
            or _highest_cache_dir(home / ".omp" / "plugins" / "cache" / "plugins", prefix="skill-concierge___")
        )
    if target == "zcode":
        return (
            _find_installed_path(home / ".zcode" / "cli" / "plugins" / "installed_plugins.json")
            or _highest_cache_dir(home / ".zcode" / "cli" / "plugins" / "cache" / "skill-concierge" / "skill-concierge")
        )
    return None


def _inspect_harness_cache(target: str, root: Path, home: Path) -> dict:
    cache_dir = _resolve_harness_cache(target, home)
    if cache_dir is None:
        return {"target": target, "status": "absent", "cache_dir": None, "drifted_files": []}
    drifted: list[str] = []
    for rel in _iter_ssot_files(root):
        src = root / rel
        dst = cache_dir / rel
        if not dst.is_file() or _sha256_file(src) != _sha256_file(dst):
            drifted.append(rel.as_posix())
    return {
        "target": target,
        "status": "drifted" if drifted else "clean",
        "cache_dir": str(cache_dir),
        "drifted_files": drifted,
    }


def _rewrite_wrapper_option_b(txt: str) -> str:
    lowered = txt.lower()
    if any(bad in lowered for bad in FORBIDDEN_EMBED_PATTERNS):
        lines = []
        replaced = False
        for line in txt.splitlines():
            if "SKILL_EMBED_MODEL" in line:
                lines.append(f'export SKILL_EMBED_MODEL="{OPTION_B_MODEL}"')
                replaced = True
            else:
                lines.append(line)
        if not replaced:
            lines.append(f'export SKILL_EMBED_MODEL="{OPTION_B_MODEL}"')
        return "\n".join(lines) + "\n"
    if "SKILL_EMBED_MODEL" not in txt:
        return txt.rstrip("\n") + f'\nexport SKILL_EMBED_MODEL="{OPTION_B_MODEL}"\n'
    return txt


def _inspect_orca(home: Path) -> dict:
    bots_dir = home / ".orca" / "bots"
    if not bots_dir.is_dir():
        return {"target": "orca", "status": "absent", "bots_dir": None, "drifted_files": [], "actions": []}
    profiles = _read_json(bots_dir / "chief-of-staff" / ".orca" / "bot-profiles.json")
    bots_cfg = profiles.get("bots") if isinstance(profiles.get("bots"), dict) else {}
    if bots_cfg:
        bot_names = [
            name for name, meta in sorted(bots_cfg.items())
            if isinstance(meta, dict) and meta.get("status") not in ("paused", "deactivated") and meta.get("managed") is not False
        ]
    else:
        bot_names = [p.name for p in sorted(bots_dir.iterdir()) if p.is_dir() and (p / "bot.json").is_file()]

    drifted_files: list[str] = []
    actions: list[dict] = []
    for name in bot_names:
        bdir = bots_dir / name
        if not bdir.is_dir():
            continue
        bjson = _read_json(bdir / "bot.json")
        runtime = str(bjson.get("agent") or (bots_cfg.get(name) or {}).get("runtime") or "")
        wrapper = bdir / ".orca" / "wrappers" / "skill-search-mcp.sh"
        if wrapper.is_file():
            txt = wrapper.read_text(encoding="utf-8", errors="replace")
            fixed = _rewrite_wrapper_option_b(txt)
            if fixed != txt:
                rel = f"{name}/.orca/wrappers/skill-search-mcp.sh"
                drifted_files.append(rel)
                actions.append({"kind": "wrapper", "bot": name, "path": str(wrapper), "rel": rel, "content": fixed})
        if runtime == "antigravity":
            cfg = bdir / ".agents" / "plugins" / "bot-mcps" / "mcp_config.json"
            if cfg.is_file() and not cfg.is_symlink():
                mode = stat.S_IMODE(cfg.lstat().st_mode)
                if mode != 0o600:
                    rel = f"{name}/.agents/plugins/bot-mcps/mcp_config.json"
                    drifted_files.append(rel)
                    actions.append({"kind": "chmod", "bot": name, "path": str(cfg), "rel": rel, "mode": 0o600})
    return {
        "target": "orca",
        "status": "drifted" if drifted_files else "clean",
        "bots_dir": str(bots_dir),
        "drifted_files": drifted_files,
        "actions": actions,
    }


def _backup_and_verify(backup_dir: Path, copies: list[tuple[Path, str]]) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    sums: list[str] = []
    for src, rel in copies:
        if not src.is_file():
            continue
        dst = backup_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        sums.append(f"{_sha256_file(dst)}  {rel}")
    sums_path = backup_dir / "SHA256SUMS"
    sums_path.write_text("\n".join(sums) + ("\n" if sums else ""), encoding="utf-8")
    # Independent read-back verification before mutating live caches.
    for line in sums:
        expected, rel = line.split("  ", 1)
        if _sha256_file(backup_dir / rel) != expected:
            raise RuntimeError(f"backup SHA-256 verification failed for {rel}")
    return backup_dir


def run_cache_sync(
    *,
    root: Path,
    home: Path,
    targets: list[str],
    sync: bool = False,
    dry_run: bool = False,
    backup_dir: Path | None = None,
) -> dict:
    reports: dict[str, dict] = {}
    for target in targets:
        if target == "orca":
            reports[target] = _inspect_orca(home)
        else:
            reports[target] = _inspect_harness_cache(target, root, home)

    clean = [t for t, r in reports.items() if r["status"] == "clean"]
    drifted = [t for t, r in reports.items() if r["status"] == "drifted"]
    absent = [t for t, r in reports.items() if r["status"] == "absent"]

    synced: list[str] = []
    resolved_backup: str | None = None
    if sync and drifted and not dry_run:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        bdir = backup_dir or (home / "_ARCHIVE" / f"wave1-cache-sync-{stamp}")
        backup_pairs: list[tuple[Path, str]] = []
        for t in drifted:
            r = reports[t]
            if t == "orca":
                for act in r["actions"]:
                    backup_pairs.append((Path(act["path"]), f"orca/{act['rel']}"))
            else:
                cdir = Path(r["cache_dir"])
                for rel in r["drifted_files"]:
                    src_old = cdir / rel
                    if src_old.is_file():
                        backup_pairs.append((src_old, f"{t}/{rel}"))
        _backup_and_verify(bdir, backup_pairs)
        resolved_backup = str(bdir)

        for t in drifted:
            r = reports[t]
            if t == "orca":
                for act in r["actions"]:
                    p = Path(act["path"])
                    if act["kind"] == "wrapper":
                        p.write_text(act["content"], encoding="utf-8")
                        os.chmod(p, 0o755)
                    elif act["kind"] == "chmod":
                        os.chmod(p, act["mode"])
            else:
                cdir = Path(r["cache_dir"])
                for rel in r["drifted_files"]:
                    src = root / rel
                    dst = cdir / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            synced.append(t)

    return {
        "ok": len(drifted) == 0 or (sync and not dry_run),
        "mode": "sync" if (sync and not dry_run) else ("dry-run" if dry_run else "check"),
        "root": str(root),
        "clean": clean,
        "drifted": drifted,
        "absent": absent,
        "synced": synced,
        "backup_dir": resolved_backup,
        "targets": {
            t: {k: v for k, v in r.items() if k != "actions"}
            for t, r in reports.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check or sync cross-harness skill-concierge caches.")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="SSOT repo checkout path")
    ap.add_argument("--targets", default="claude,codex,omp,zcode,orca",
                    help="Comma-separated targets: claude,codex,omp,zcode,orca")
    ap.add_argument("--check", action="store_true", help="Read-only drift check (default)")
    ap.add_argument("--dry-run", action="store_true", help="Preview without backing up or writing")
    ap.add_argument("--sync", action="store_true", help="Back up with SHA256SUMS and sync drifted caches")
    ap.add_argument("--backup-dir", type=Path, default=None, help="Override backup directory path")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    args = ap.parse_args(argv)

    allowed = ("claude", "codex", "omp", "zcode", "orca")
    raw_targets = [t.strip().lower() for t in args.targets.split(",") if t.strip()]
    targets = list(allowed) if raw_targets == ["all"] else [t for t in raw_targets if t in allowed]
    if not targets:
        print("cache_sync: no valid targets specified", file=sys.stderr)
        return 2

    home = Path.home()
    res = run_cache_sync(
        root=args.root.resolve(),
        home=home,
        targets=targets,
        sync=args.sync,
        dry_run=args.dry_run,
        backup_dir=args.backup_dir,
    )

    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"cache_sync [{res['mode']}] clean={res['clean']} drifted={res['drifted']} absent={res['absent']}")
        if res["backup_dir"]:
            print(f"backup verified: {res['backup_dir']}/SHA256SUMS")

    if not args.sync or args.check:
        return 0 if not res["drifted"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
