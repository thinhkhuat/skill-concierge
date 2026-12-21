#!/usr/bin/env python3
"""Antigravity (agy) PostToolUse hook — follow-through ledger for skill-search MCP calls.

Matches `call_mcp_tool` strictly for `skill-search` servers (including plugin-prefixed
names like `bot-mcps_skill-search`) and the four read/fetch tools: `search_skills`,
`consult_candidates`, `get_skill`, and `materialize_skill`. Appends `harness="agy"`
rows via `hooks/scripts/ledger.py` with zero raw prompt, query, body, or result content.
Always fails open: exits 0 printing `{}` on non-match, error, or malformed input.
"""
from __future__ import annotations

from contextlib import suppress
from pathlib import Path
import json, os, re, sys, time

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
try:
    import ledger as _ledger
except Exception:  # noqa: BLE001
    _ledger = None

MAX_STDIN_BYTES = 4 * 1024 * 1024
MAX_NAME_CHARS = 128
SILENCE_OUT = "{}\n"
_SERVER_RE = re.compile(r"^(?:.*(?:__|[/_:]))?skill[_-]search$")
_TOOL_EVENTS = {
    "search_skills": "search",
    "consult_candidates": "consult",
    "get_skill": "get_skill",
    "materialize_skill": "materialize",
}


def _first_str(data: dict, *keys: str) -> str:
    for key in keys:
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _parse_args_obj(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        with suppress(ValueError):
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
    return {}


def _is_failed(payload: dict) -> bool:
    if payload.get("isError") is True:
        return True
    for key in ("error", "toolError"):
        val = payload.get(key)
        if (isinstance(val, str) and val.strip()) or (isinstance(val, dict) and val):
            return True
    return False


def _extract_event(raw: bytes) -> dict | None:
    if not raw or len(raw) > MAX_STDIN_BYTES:
        return None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(payload, dict) or _is_failed(payload):
        return None
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict) or tool_call.get("name") != "call_mcp_tool":
        return None
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return None
    server = _first_str(args, "ServerName", "serverName", "server_name").lower()
    tool_name = _first_str(args, "ToolName", "toolName", "tool_name")
    ev_kind = _TOOL_EVENTS.get(tool_name)
    if not ev_kind or not _SERVER_RE.match(server):
        return None
    ev: dict = {
        "t": round(time.time(), 3),
        "sid": _first_str(payload, "conversationId", "conversation_id", "session_id"),
        "ev": ev_kind,
        "harness": "agy",
    }
    if ev_kind in ("get_skill", "materialize"):
        tool_args = _parse_args_obj(args.get("Arguments", args.get("arguments")))
        name = tool_args.get("name")
        ev["name"] = name.strip()[:MAX_NAME_CHARS] if isinstance(name, str) else ""
    if _first_str(payload, "agentId", "agent_id"):
        ev["sub"] = True
    return ev


def _append_ledger(ev: dict) -> None:
    if os.environ.get("ENFORCER_LEDGER", "1") == "0":
        return
    with suppress(Exception):
        env_log = os.environ.get("SKILL_CONCIERGE_LOG", "").strip()
        if _ledger is not None and (not env_log or Path(env_log) == _ledger.LOG_DIR):
            _ledger._append(ev)
        else:
            ldir = Path(env_log) if env_log else Path.home() / ".claude" / "skill-concierge" / "logs"
            ldir.mkdir(parents=True, exist_ok=True)
            with (ldir / "skill-invocation-ledger.log").open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def run_hook(raw: bytes) -> str:
    ev = _extract_event(raw)
    if ev is not None:
        _append_ledger(ev)
    return SILENCE_OUT


def main() -> int:
    try:
        out = run_hook(sys.stdin.buffer.read(MAX_STDIN_BYTES + 1))
    except Exception:  # noqa: BLE001
        out = SILENCE_OUT
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
