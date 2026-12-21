#!/usr/bin/env bash
# Non-destructive backup + refresh helper for the Claude Code skill-concierge plugin cache.
# Default mode is read-only (prints drift and planned actions). Pass --apply after approval
# to archive the live cache + installed_plugins.json to ~/_ARCHIVE/ (0700 dir / 0600 files,
# explicit SHA256SUMS), refresh via adapters/claude-code/install.sh (with same-version export
# fallback reusing adapters/lib/sync.sh + safe_write.py when enforcer.py alone looks current),
# and fail non-zero on any remaining drift, SHA mismatch, or missing key file.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKUP_DIR=""
APPLY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --root) ROOT="$(cd "$2" && pwd)"; shift 2 ;;
    --backup-dir) BACKUP_DIR="$2"; shift 2 ;;
    --apply) APPLY=1; shift ;;
    *) echo "usage: $0 [--root <path>] [--backup-dir <path>] [--apply]" >&2; exit 2 ;;
  esac
done

REG="$HOME/.claude/plugins/installed_plugins.json"
CACHE_PARENT="$HOME/.claude/plugins/cache/skill-concierge/skill-concierge"
[ -f "$REG" ] || { echo "!! missing $REG" >&2; exit 1; }
[ -x "$ROOT/adapters/claude-code/install.sh" ] || { echo "!! missing $ROOT/adapters/claude-code/install.sh" >&2; exit 1; }
[ -f "$ROOT/.claude-plugin/plugin.json" ] || { echo "!! missing $ROOT/.claude-plugin/plugin.json" >&2; exit 1; }

_read_record() {
  python3 - "$REG" <<'PY'
import json, sys
entry = json.load(open(sys.argv[1], encoding="utf-8")).get("plugins", {}).get("skill-concierge@skill-concierge")
rec = (entry[0] if isinstance(entry, list) and entry else entry) or {}
print(rec.get("version", ""), rec.get("installPath", ""), rec.get("gitCommitSha", ""),
      rec.get("scope", "user"), rec.get("projectPath", ""), sep="\x1f")
PY
}

_sync_check() {
  local raw
  raw="$(python3 "$ROOT/scripts/cache_sync.py" --root "$ROOT" --targets claude --check --json || true)"
  python3 - "$raw" <<'PY'
import json, sys
try:
    data = json.loads(sys.argv[1])
except ValueError:
    print("cache_sync emitted invalid JSON", file=sys.stderr)
    sys.exit(2)
target = (data.get("targets") or {}).get("claude") or {}
if target.get("status") == "absent" or not target.get("cache_dir"):
    print("claude cache absent", file=sys.stderr)
    sys.exit(1)
real_drift = [f for f in (target.get("drifted_files") or []) if f.rsplit("/", 1)[-1] != ".DS_Store"]
if real_drift:
    print("drifted:", ", ".join(real_drift), file=sys.stderr)
    sys.exit(1)
PY
}

_post_verify() {
  local expected_ver="$1" expected_sha="$2"
  _sync_check
  python3 - "$REG" "$ROOT" "$expected_ver" "$expected_sha" <<'PY'
import hashlib, json, sys
from pathlib import Path

reg_path, root_s, exp_ver, exp_sha = sys.argv[1:5]
root = Path(root_s)
entry = json.load(open(reg_path, encoding="utf-8")).get("plugins", {}).get("skill-concierge@skill-concierge")
rec = (entry[0] if isinstance(entry, list) and entry else entry) or {}
inst_s = rec.get("installPath", "")
inst = Path(inst_s) if inst_s else None
if rec.get("version") != exp_ver:
    sys.exit(f"version mismatch: got {rec.get('version')!r}, want {exp_ver!r}")
if inst is None or not inst.is_dir():
    sys.exit(f"installPath missing: {inst_s!r}")
if exp_sha and rec.get("gitCommitSha") != exp_sha:
    sys.exit(f"gitCommitSha mismatch: got {rec.get('gitCommitSha')!r}, want {exp_sha!r}")

def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()

for rel in ("hooks/scripts/agy_posttooluse.py", "hooks/scripts/agy_preinvocation.py"):
    src = root / rel
    if src.is_file():
        dst = inst / rel
        if not dst.is_file():
            sys.exit(f"missing refreshed file: {dst}")
        if sha(src) != sha(dst):
            sys.exit(f"content mismatch after refresh: {rel}")
PY
}

VERSION="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "$ROOT/.claude-plugin/plugin.json")"
FULL_HEAD_SHA="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo "")"
IFS=$'\x1f' read -r VER INST_PATH SHA SCOPE PROJECT_PATH <<<"$(_read_record)"
echo "==> Claude cache status: v${VER:-none} sha=${SHA:0:8} path=${INST_PATH:-none} -> repo HEAD=${FULL_HEAD_SHA:0:8} (SSOT v${VERSION})"
python3 "$ROOT/scripts/cache_sync.py" --root "$ROOT" --targets claude --check --json || true

[ "$APPLY" -eq 1 ] || { echo "==> Dry run only (zero writes). Re-run with --apply to back up and refresh."; exit 0; }

[ -z "$BACKUP_DIR" ] && BACKUP_DIR="$HOME/_ARCHIVE/skill-concierge-claude-cache-$(date +%Y%m%d-%H%M%S)"
if [ -e "$BACKUP_DIR" ]; then
  if [ ! -d "$BACKUP_DIR" ]; then
    echo "!! backup path exists and is not a directory: $BACKUP_DIR" >&2
    exit 1
  fi
  if [ -n "$(ls -A "$BACKUP_DIR" 2>/dev/null || true)" ]; then
    echo "!! refusing to overwrite non-empty backup directory: $BACKUP_DIR" >&2
    exit 1
  fi
fi

if [ -n "$(git -C "$ROOT" status --porcelain 2>/dev/null || true)" ]; then
  echo "!! Note: $ROOT has uncommitted changes; refresh exports committed HEAD only." >&2
fi

OLD_UMASK="$(umask)"
umask 077
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
cp "$REG" "$BACKUP_DIR/installed_plugins.json"
chmod 600 "$BACKUP_DIR/installed_plugins.json"
SHA256_FILES=(installed_plugins.json)
if [ -n "$INST_PATH" ] && [ -d "$INST_PATH" ]; then
  tar -czf "$BACKUP_DIR/cache-backup.tar.gz" -C "$(dirname "$INST_PATH")" "$(basename "$INST_PATH")"
  chmod 600 "$BACKUP_DIR/cache-backup.tar.gz"
  SHA256_FILES+=(cache-backup.tar.gz)
fi
(cd "$BACKUP_DIR" && shasum -a 256 -- "${SHA256_FILES[@]}" > SHA256SUMS && chmod 600 SHA256SUMS && shasum -a 256 -c SHA256SUMS)
umask "$OLD_UMASK"
echo "==> Backup verified (0700/0600): $BACKUP_DIR/SHA256SUMS"

bash "$ROOT/adapters/claude-code/install.sh" --root "$ROOT"

# install.sh only hashes hooks/scripts/enforcer.py on same-version checks; when other tracked files
# drifted or gitCommitSha lags HEAD, reuse adapters/lib/sync.sh + safe_write.py for a safe swap.
if ! _post_verify "$VERSION" "$FULL_HEAD_SHA" 2>/dev/null; then
  if [ ! -f "$ROOT/adapters/lib/sync.sh" ] || [ ! -f "$ROOT/adapters/lib/safe_write.py" ]; then
    echo "!! post-install drift remains and adapters/lib helpers are unavailable for fallback sync" >&2
    _post_verify "$VERSION" "$FULL_HEAD_SHA"
    exit 1
  fi
  echo "==> install.sh left same-version drift or stale gitCommitSha -> exporting HEAD via adapters/lib/sync.sh"
  . "$ROOT/adapters/lib/sync.sh"
  _refuse_unexportable_checkout
  DEST="$CACHE_PARENT/$VERSION"
  _export_to "$DEST"
  chmod +x "$DEST/bin/"* "$DEST/setup.sh" "$DEST"/adapters/*/install.sh 2>/dev/null || true
  PYTHONPATH="$ROOT/adapters/lib" python3 - "$REG" "$DEST" "$VERSION" "$FULL_HEAD_SHA" "${SCOPE:-user}" "$PROJECT_PATH" <<'PY'
import sys, time
import safe_write

reg_path, install_path, version, head_sha, scope, project = sys.argv[1:7]
now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())

def mutate(data):
    entry = data.get("plugins", {}).get("skill-concierge@skill-concierge")
    if not entry:
        raise RuntimeError("registry lost the skill-concierge@skill-concierge entry mid-run")
    records = entry if isinstance(entry, list) else [entry]
    targets = [r for r in records
               if r.get("scope", "user") == scope and (r.get("projectPath") or "") == project] or records[:1]
    for rec in targets:
        rec["version"] = version
        rec["installPath"] = install_path
        rec["lastUpdated"] = now
        if head_sha:
            rec["gitCommitSha"] = head_sha
        else:
            rec.pop("gitCommitSha", None)

_real, backup = safe_write.write_registry(reg_path, mutate, "claude-code")
print(f"    registry -> v{version} sha={head_sha[:8] or 'none'} (backup: {backup.name})")
PY
fi

_post_verify "$VERSION" "$FULL_HEAD_SHA"
echo "==> Post-apply verify: OK (v$VERSION sha=${FULL_HEAD_SHA:0:8})"
