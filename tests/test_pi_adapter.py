"""Tests for adapters/pi/skill-concierge.ext.ts (Pi harness parity adapter)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "adapters" / "pi" / "skill-concierge.ext.ts"


def _node_imports_ts() -> bool:
    node = shutil.which("node")
    if node is None:
        return False
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip().lstrip("v")
    major, minor = (int(x) for x in out.split(".")[:2])
    return (major, minor) >= (22, 6)


pytestmark = pytest.mark.skipif(not _node_imports_ts(), reason="needs node 22.6+ (imports .ts directly)")


def _make_mock_server(*, groups: list[dict[str, Any]] | None = None, embed_delay_s: float = 0.0):
    default_groups = groups if groups is not None else []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            if self.path == "/embed":
                if embed_delay_s > 0:
                    time.sleep(embed_delay_s)
                raw = json.dumps({"vector": [0.1] * 768}).encode("utf-8")
            else:
                raw = json.dumps({"result": {"groups": default_groups}}).encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                pass

        def log_message(self, fmt, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, srv.server_address[1]


def _group(name: str, score: float, desc: str) -> dict[str, Any]:
    return {"id": name, "hits": [{"score": score, "payload": {"name": name, "description": desc, "scope": "personal"}}]}


def _run_driver(tmp_path: Path, script_body: str, env: dict[str, str], timeout: int = 10) -> subprocess.CompletedProcess[str]:
    driver = tmp_path / "pi_driver.mjs"
    driver.write_text(script_body, encoding="utf-8")
    return subprocess.run(["node", str(driver)], env=env, capture_output=True, text=True, timeout=timeout)


def _base_env(tmp_path: Path, port: int) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SKILL_", "EMBED_", "ENFORCER_"))}
    env.update(
        HOME=str(home),
        EMBED_SHIM_HOST="127.0.0.1",
        EMBED_SHIM_PORT=str(port),
        SKILL_QDRANT_URL=f"http://127.0.0.1:{port}",
        SKILL_CONCIERGE_LOG=str(tmp_path / "logs"),
        SKILL_CONCIERGE_AGY_STATE_DIR=str(tmp_path / "agy-seen"),
        SKILL_CONCIERGE_BLOCKLIST=str(tmp_path / "blocklist.json"),
        PI_AGENT_SETTINGS=str(tmp_path / "settings.json"),
    )
    return env


def _read_ledger(tmp_path: Path) -> list[dict[str, Any]]:
    p = tmp_path / "logs" / "skill-invocation-ledger.log"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def _wait_ledger(tmp_path: Path, count: int) -> list[dict[str, Any]]:
    for _ in range(50):
        rows = _read_ledger(tmp_path)
        if len(rows) >= count:
            return rows
        time.sleep(0.05)
    return _read_ledger(tmp_path)


def test_before_agent_start_injects_off_core_hints_without_leaking_prompt(tmp_path: Path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"skills": ["!~/.agents/skills/**", "+~/.agents/skills/core-pi", "~/.claude/skills-ondemand/tdd"]}),
        encoding="utf-8",
    )
    groups = [
        _group("core-pi", 0.95, "Already configured in Pi settings."),
        _group("tdd", 0.90, "Already configured ondemand in Pi settings."),
        _group("vn-gov-docx", 0.82, "Render Vietnamese government Word document."),
    ]
    srv, port = _make_mock_server(groups=groups)
    try:
        secret = "sk-" + "piTest" + "Secret" + "1234567890"
        prompt = f"Format Vietnamese report with token {secret}"
        driver = f"""
const mod = await import({json.dumps(PLUGIN.as_uri())});
const handlers = {{}};
mod.default({{ on: (ev, fn) => {{ handlers[ev] = fn; }} }});
const ctx = {{ cwd: {json.dumps(str(tmp_path))}, sessionManager: {{ getSessionId: () => "pi-s1" }} }};
const res = await handlers["before_agent_start"]({{ messageType: "user", prompt: {json.dumps(prompt)} }}, ctx);
const resCustom = await handlers["before_agent_start"]({{ messageType: "custom", prompt: "ignored custom" }}, ctx);
const resAgain = await handlers["before_agent_start"]({{ messageType: "user", prompt: {json.dumps(prompt)} }}, ctx);
console.log(JSON.stringify({{ res, resCustom, resAgain }}));
"""
        proc = _run_driver(tmp_path, driver, _base_env(tmp_path, port))
        assert proc.returncode == 0, proc.stderr
        data = json.loads(proc.stdout)
        msg = data["res"]["message"]
        assert msg["customType"] == "skill-concierge"
        assert msg["display"] is False
        assert "vn-gov-docx (0.82)" in msg["content"]
        assert "mcp__skill_search__get_skill/materialize_skill" in msg["content"]
        assert "core-pi" not in msg["content"]
        assert "tdd" not in msg["content"]
        assert "resCustom" not in data and data.get("resCustom") is None
        # No AGY dedup: identical consecutive user turns in Pi still receive hints and never touch agy-seen.
        assert "vn-gov-docx (0.82)" in data["resAgain"]["message"]["content"]
        assert not (tmp_path / "agy-seen").exists()

        raw_log = (tmp_path / "logs" / "skill-invocation-ledger.log").read_text(encoding="utf-8")
        assert secret not in raw_log
        assert "Format Vietnamese report" not in raw_log
        rows = _read_ledger(tmp_path)
        assert len(rows) == 2
        assert rows[0]["harness"] == "pi"
        assert rows[0]["ev"] == "offer"
        assert "q" not in rows[0]
        assert rows[0]["q_len"] == len(prompt)
        assert rows[0]["q_hash"] == hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
    finally:
        srv.shutdown()
        srv.server_close()


def test_before_agent_start_fails_open_when_embedder_slow_or_dead(tmp_path: Path):
    # Slow embedder exceeding bounded Pi timeout (400 ms override) resolves undefined quickly.
    srv, port = _make_mock_server(groups=[_group("vn-gov-docx", 0.90, "desc")], embed_delay_s=2.0)
    try:
        driver = f"""
const mod = await import({json.dumps(PLUGIN.as_uri())});
const handlers = {{}};
mod.default({{ on: (ev, fn) => {{ handlers[ev] = fn; }} }}, {{ timeoutMs: 400, killGraceMs: 100 }});
const t0 = Date.now();
const res = await handlers["before_agent_start"](
  {{ messageType: "user", prompt: "Test slow embedder fail open" }},
  {{ cwd: {json.dumps(str(tmp_path))}, sessionManager: {{ getSessionId: () => "pi-slow" }} }},
);
console.log(JSON.stringify({{ res, elapsed: Date.now() - t0 }}));
"""
        proc = _run_driver(tmp_path, driver, _base_env(tmp_path, port), timeout=5)
        assert proc.returncode == 0, proc.stderr
        data = json.loads(proc.stdout)
        assert "res" not in data and data.get("res") is None
        assert data["elapsed"] < 1200
    finally:
        srv.shutdown()
        srv.server_close()

    # Dead embedder fails open with embed_down row and no exception.
    srv_dead, port_dead = _make_mock_server()
    srv_dead.shutdown()
    srv_dead.server_close()
    dead_dir = tmp_path / "dead"
    dead_dir.mkdir()
    driver_dead = f"""
const mod = await import({json.dumps(PLUGIN.as_uri())});
const handlers = {{}};
mod.default({{ on: (ev, fn) => {{ handlers[ev] = fn; }} }});
const res = await handlers["before_agent_start"](
  {{ messageType: "user", prompt: "Test dead embedder fail open" }},
  {{ cwd: {json.dumps(str(dead_dir))}, sessionManager: {{ getSessionId: () => "pi-dead" }} }},
);
console.log(JSON.stringify({{ res }}));
"""
    proc_dead = _run_driver(dead_dir, driver_dead, _base_env(dead_dir, port_dead), timeout=5)
    assert proc_dead.returncode == 0, proc_dead.stderr
    assert "res" not in json.loads(proc_dead.stdout)
    rows = _wait_ledger(dead_dir, 1)
    assert len(rows) == 1
    assert rows[0]["fallback"] == "embed_down"
    assert rows[0]["harness"] == "pi"


def test_tool_result_logs_four_pi_mcp_tools_without_body_or_query(tmp_path: Path):
    driver = f"""
const mod = await import({json.dumps(PLUGIN.as_uri())});
const handlers = {{}};
mod.default({{ on: (ev, fn) => {{ handlers[ev] = fn; }} }});
const ctx = {{ sessionManager: {{ getSessionId: () => "pi-tool-s" }} }};
const calls = [
  {{ toolName: "mcp__skill_search__search_skills", input: {{ query: "SECRET_QUERY_1" }}, content: [{{ type: "text", text: "BODY_1" }}], isError: false }},
  {{ toolName: "mcp__skill_search__consult_candidates", input: {{ queries: ["SECRET_QUERY_2"] }}, content: [{{ type: "text", text: "BODY_2" }}], isError: false }},
  {{ toolName: "mcp__skill_search__get_skill", input: {{ name: "vn-gov-docx" }}, content: [{{ type: "text", text: "SECRET_BODY_3" }}], isError: false }},
  {{ toolName: "mcp__skill_search__materialize_skill", input: {{ name: "ondemand:tk-create-docx", target_dir: "/secret/path" }}, structuredContent: {{ body: "SECRET_4" }}, isError: false }},
  {{ toolName: "mcp__skill_search__search_skills", input: {{ query: "ignored" }}, isError: true }},
  {{ toolName: "mcp__mnemosyne__search_skills", input: {{ query: "ignored" }}, isError: false }},
  {{ toolName: "bash", input: {{ command: "ls" }}, isError: false }},
];
for (const c of calls) handlers["tool_result"](c, ctx);
"""
    proc = _run_driver(tmp_path, driver, _base_env(tmp_path, 65500))
    assert proc.returncode == 0, proc.stderr
    rows = _wait_ledger(tmp_path, 4)
    assert len(rows) == 4
    raw_log = (tmp_path / "logs" / "skill-invocation-ledger.log").read_text(encoding="utf-8")
    for forbidden in ("SECRET_QUERY_1", "SECRET_QUERY_2", "BODY_1", "BODY_2", "SECRET_BODY_3", "SECRET_4", "/secret/path"):
        assert forbidden not in raw_log
    assert [(r["ev"], r["harness"], r["sid"], r.get("name")) for r in rows] == [
        ("search", "pi", "pi-tool-s", None),
        ("consult", "pi", "pi-tool-s", None),
        ("get_skill", "pi", "pi-tool-s", "vn-gov-docx"),
        ("materialize", "pi", "pi-tool-s", "ondemand:tk-create-docx"),
    ]
