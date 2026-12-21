#!/usr/bin/env bash
# Non-destructive backup + refresh helper for the Claude Code skill-concierge plugin cache.
# Default mode is read-only (prints drift and planned actions). Pass --apply after approval
# to archive the live cache + installed_plugins.json to ~/_ARCHIVE/ with SHA256SUMS and
# delegate the refresh to adapters/claude-code/install.sh (never wipes live caches).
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
[ -f "$REG" ] || { echo "!! missing $REG" >&2; exit 1; }
[ -x "$ROOT/adapters/claude-code/install.sh" ] || { echo "!! missing $ROOT/adapters/claude-code/install.sh" >&2; exit 1; }

IFS=$'\x1f' read -r VER INST_PATH SHA < <(python3 - "$REG" <<'PY'
import json, sys
entry = json.load(open(sys.argv[1])).get("plugins", {}).get("skill-concierge@skill-concierge")
rec = (entry[0] if isinstance(entry, list) and entry else entry) or {}
print(rec.get("version", ""), rec.get("installPath", ""), rec.get("gitCommitSha", ""), sep="\x1f")
PY
)
HEAD_SHA="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo 'non-git')"
echo "==> Claude cache status: v${VER:-none} sha=${SHA:0:8} path=${INST_PATH:-none} -> repo HEAD=${HEAD_SHA}"
python3 "$ROOT/scripts/cache_sync.py" --root "$ROOT" --targets claude --check --json || true

[ "$APPLY" -eq 1 ] || { echo "==> Dry run only (zero writes). Re-run with --apply to back up and refresh."; exit 0; }

if [ -n "$(git -C "$ROOT" status --porcelain 2>/dev/null || true)" ]; then
  echo "!! Note: $ROOT has uncommitted changes; install.sh exports committed HEAD only." >&2
fi
[ -z "$BACKUP_DIR" ] && BACKUP_DIR="$HOME/_ARCHIVE/skill-concierge-claude-cache-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
cp -p "$REG" "$BACKUP_DIR/installed_plugins.json"
[ -d "$INST_PATH" ] && tar -czf "$BACKUP_DIR/cache-backup.tar.gz" -C "$(dirname "$INST_PATH")" "$(basename "$INST_PATH")"
(cd "$BACKUP_DIR" && shasum -a 256 -- * > SHA256SUMS && shasum -a 256 -c SHA256SUMS)
echo "==> Backup verified: $BACKUP_DIR/SHA256SUMS"

bash "$ROOT/adapters/claude-code/install.sh" --root "$ROOT"
python3 "$ROOT/scripts/cache_sync.py" --root "$ROOT" --targets claude --check --json || true
