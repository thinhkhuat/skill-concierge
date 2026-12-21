"""Tests for hooks/scripts/agy_posttooluse.py (Antigravity PostToolUse follow-through hook)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "hooks" / "scripts" / "agy_posttooluse.py"
SCRIPTS_DIR = ROOT / "hooks" / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import agy_posttooluse  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_ledger_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_dir = tmp_path / "logs"
    monkeypatch.setenv("SKILL_CONCIERGE_LOG", str(log_dir))
    if agy_posttooluse._ledger is not None:
        monkeypatch.setattr(agy_posttooluse._ledger, "LOG_DIR", log_dir)
        monkeypatch.setattr(agy_posttooluse._ledger, "LEDGER", log_dir / "skill-invocation-ledger.log")


def _base_env(tmp_path: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SKILL_", "ENFORCER_"))}
    env["SKILL_CONCIERGE_LOG"] = str(tmp_path / "logs")
    env["HOME"] = str(tmp_path / "home")
    return env


def _run(payload: dict[str, Any] | str, tmp_path: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = _base_env(tmp_path)
    if extra_env:
        env.update(extra_env)
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(SCRIPT)], input=raw, text=True, env=env, capture_output=True, timeout=5)


def _rows(tmp_path: Path) -> list[dict[str, Any]]:
    p = tmp_path / "logs" / "skill-invocation-ledger.log"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.mark.parametrize("server", [
    "skill-search",
    "skill_search",
    "bot-mcps_skill-search",
    "bot-mcps_skill_search",
    "plugin_skill-concierge_skill-search",
    "mcp__skill-search",
])
@pytest.mark.parametrize("tool_name,expected_ev,extra_args,expected_name", [
    ("search_skills", "search", {"query": "secret prompt token sk-12345"}, None),
    ("consult_candidates", "consult", {"queries": ["confidential merger plan"]}, None),
    ("get_skill", "get_skill", {"name": "ondemand:vn-gov-docx"}, "ondemand:vn-gov-docx"),
    ("materialize_skill", "materialize", {"name": "tk-create-docx", "target_dir": "/tmp/private"}, "tk-create-docx"),
])
def test_matches_skill_search_servers_and_four_tools_without_leaking_content(
    tmp_path: Path, server: str, tool_name: str, expected_ev: str, extra_args: dict[str, Any], expected_name: str | None
):
    payload = {
        "conversationId": "conv-agy-1",
        "toolCall": {
            "name": "call_mcp_tool",
            "args": {"ServerName": server, "ToolName": tool_name, "Arguments": extra_args},
        },
        "toolResponse": {"content": "SUPER_SECRET_SKILL_BODY_NEVER_LOG"},
    }
    res = _run(payload, tmp_path)
    assert res.returncode == 0
    assert res.stdout == "{}\n"
    assert res.stderr == ""

    raw_log = (tmp_path / "logs" / "skill-invocation-ledger.log").read_text(encoding="utf-8")
    assert "SUPER_SECRET_SKILL_BODY_NEVER_LOG" not in raw_log
    assert "sk-12345" not in raw_log
    assert "confidential merger plan" not in raw_log
    assert "/tmp/private" not in raw_log

    rows = _rows(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["ev"] == expected_ev
    assert row["harness"] == "agy"
    assert row["sid"] == "conv-agy-1"
    if expected_name is None:
        assert "name" not in row
        assert set(row.keys()) == {"t", "sid", "ev", "harness"}
    else:
        assert row["name"] == expected_name
        assert set(row.keys()) == {"t", "sid", "ev", "harness", "name"}


@pytest.mark.parametrize("payload", [
    {"conversationId": "c", "toolCall": {"name": "run_command", "args": {"ServerName": "skill-search", "ToolName": "get_skill"}}},
    {"conversationId": "c", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "bot-mcps_mnemosyne", "ToolName": "search_skills"}}},
    {"conversationId": "c", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "skill-search-fake", "ToolName": "get_skill"}}},
    {"conversationId": "c", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "not-skill-search", "ToolName": "get_skill"}}},
    {"conversationId": "c", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "bot-mcps_skill-search", "ToolName": "other_tool"}}},
    {"conversationId": "c", "error": "boom", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "skill-search", "ToolName": "get_skill", "Arguments": {"name": "x"}}}},
    {"conversationId": "c", "isError": True, "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "skill-search", "ToolName": "search_skills"}}},
    {"conversationId": "c", "toolError": {"code": 500}, "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "skill-search", "ToolName": "materialize_skill", "Arguments": {"name": "x"}}}},
    "{broken json",
    "",
])
def test_non_matching_failed_and_corrupt_payloads_fail_open_without_writing(tmp_path: Path, payload):
    res = _run(payload, tmp_path)
    assert res.returncode == 0
    assert res.stdout == "{}\n"
    assert res.stderr == ""
    assert _rows(tmp_path) == []


def test_camelcase_json_string_args_subagent_and_large_response_pass(tmp_path: Path):
    payload = {
        "conversationId": "conv-sub",
        "agentId": "sub-1",
        "toolCall": {
            "name": "call_mcp_tool",
            "args": {
                "serverName": "bot-mcps_skill-search",
                "toolName": "get_skill",
                "arguments": json.dumps({"name": "vn-gov-docx"}),
            },
        },
        "toolResponse": {"content": "x" * (400 * 1024)},
    }
    res = _run(payload, tmp_path)
    assert res.returncode == 0
    assert res.stdout == "{}\n"
    rows = _rows(tmp_path)
    assert len(rows) == 1
    assert rows[0]["ev"] == "get_skill"
    assert rows[0]["name"] == "vn-gov-docx"
    assert rows[0]["sub"] is True
    assert rows[0]["harness"] == "agy"


def test_ledger_kill_switch_and_unwritable_dir_fail_open(tmp_path: Path):
    payload = {
        "conversationId": "conv-1",
        "toolCall": {
            "name": "call_mcp_tool",
            "args": {"ServerName": "skill-search", "ToolName": "search_skills", "Arguments": {"query": "x"}},
        },
    }
    res_off = _run(payload, tmp_path, extra_env={"ENFORCER_LEDGER": "0"})
    assert res_off.returncode == 0
    assert res_off.stdout == "{}\n"
    assert _rows(tmp_path) == []

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    res_err = _run(payload, tmp_path, extra_env={"SKILL_CONCIERGE_LOG": str(blocker)})
    assert res_err.returncode == 0
    assert res_err.stdout == "{}\n"
    assert res_err.stderr == ""


def test_in_process_reuses_ledger_module_append(tmp_path: Path):
    payload = json.dumps({
        "conversationId": "conv-inproc",
        "toolCall": {
            "name": "call_mcp_tool",
            "args": {"ServerName": "bot-mcps_skill-search", "ToolName": "materialize_skill", "Arguments": {"name": "a" * 200}},
        },
    }).encode("utf-8")
    assert agy_posttooluse.run_hook(payload) == "{}\n"
    rows = _rows(tmp_path)
    assert len(rows) == 1
    assert rows[0]["ev"] == "materialize"
    assert len(rows[0]["name"]) == agy_posttooluse.MAX_NAME_CHARS
