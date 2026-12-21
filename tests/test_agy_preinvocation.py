"""Tests for hooks/scripts/agy_preinvocation.py (Antigravity PreInvocation concierge hook)."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "hooks" / "scripts" / "agy_preinvocation.py"
SCRIPTS_DIR = ROOT / "hooks" / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import agy_preinvocation  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_ledger_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every test (including in-process run_hook calls) off the live ledger."""
    log_dir = tmp_path / "logs"
    monkeypatch.setenv("SKILL_CONCIERGE_LOG", str(log_dir))
    if agy_preinvocation._ledger is not None:
        monkeypatch.setattr(agy_preinvocation._ledger, "LOG_DIR", log_dir)
        monkeypatch.setattr(agy_preinvocation._ledger, "LEDGER", log_dir / "skill-invocation-ledger.log")


def _write_skill(skills_root: Path, name: str, desc: str = "desc") -> None:
    d = skills_root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")


def _make_mock_server(
    *,
    groups: list[dict[str, Any]] | None = None,
    embed_delay_s: float = 0.0,
    qdrant_delay_s: float = 0.0,
    embed_dim: int = 768,
    embed_status: int = 200,
    qdrant_status: int = 200,
    body_trickle_delay_s: float = 0.0,
):
    hits_log: list[dict[str, Any]] = []
    lock = threading.Lock()
    default_groups = groups if groups is not None else []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw_body.decode("utf-8"))
            with lock:
                hits_log.append({"path": self.path, "body": body})
            if self.path == "/embed":
                if embed_delay_s > 0:
                    time.sleep(embed_delay_s)
                if embed_status != 200:
                    self._send(embed_status, {"error": "embed down"})
                    return
                if body_trickle_delay_s > 0:
                    raw = json.dumps({"vector": [0.1] * embed_dim}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    time.sleep(body_trickle_delay_s)
                    try:
                        self.wfile.write(raw)
                    except OSError:
                        pass
                    return
                self._send(200, {"vector": [0.1] * embed_dim})
                return
            if qdrant_delay_s > 0:
                time.sleep(qdrant_delay_s)
            if qdrant_status != 200:
                self._send(qdrant_status, {"error": "qdrant down"})
                return
            self._send(200, {"result": {"groups": default_groups}})

        def _send(self, code: int, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                pass

        def log_message(self, fmt, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port, hits_log


def _group(name: str, score: float, description: str, scope: str = "personal", tier: str = "") -> dict[str, Any]:
    pl: dict[str, Any] = {"name": name, "description": description, "scope": scope}
    if tier:
        pl["tier"] = tier
    return {"id": name, "hits": [{"score": score, "payload": pl}]}


def _run_subprocess(payload: dict[str, Any] | str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=raw,
        text=True,
        env=env,
        capture_output=True,
        timeout=5,
    )


def _base_env(tmp_path: Path, port: int) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("SKILL_", "EMBED_", "ENFORCER_"))
    }
    env.update(
        HOME=str(home),
        EMBED_SHIM_HOST="127.0.0.1",
        EMBED_SHIM_PORT=str(port),
        SKILL_QDRANT_URL=f"http://127.0.0.1:{port}",
        SKILL_CONCIERGE_LOG=str(tmp_path / "logs"),
        SKILL_CONCIERGE_AGY_STATE_DIR=str(tmp_path / "agy-seen"),
        SKILL_CONCIERGE_BLOCKLIST=str(tmp_path / "blocklist.json"),
    )
    return env


def _read_ledger(tmp_path: Path) -> list[dict[str, Any]]:
    p = tmp_path / "logs" / "skill-invocation-ledger.log"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_wire_envelope_exact_inject_steps_and_ledger_row(tmp_path):
    groups = [
        _group("vn-gov-docx", 0.8123, "Render any Vietnamese government-styled Word document (.docx). Extra sentence ignored."),
        _group("ondemand:tk-create-docx", 0.7538, "Convert a markdown document into a clean, readable .docx.", scope="catalog:ondemand", tier="external"),
        _group("vn-vanban-hanhchinh", 0.6410, "Write a Vietnamese administrative document following Decree 30/2020/ND-CP guidelines."),
        _group("extra-fourth", 0.5500, "Fourth qualifying off-core skill."),
        _group("extra-fifth", 0.5200, "Fifth qualifying skill must be capped out."),
    ]
    srv, port, hits = _make_mock_server(groups=groups)
    try:
        ws = tmp_path / "workspace"
        ws.mkdir()
        env = _base_env(tmp_path, port)
        payload = {
            "conversationId": "conv-wire-1",
            "invocationNum": 0,
            "initialNumSteps": 4,
            "lastUserInput": "Audit Vietnamese docx formatting under Decree 30",
            "workspacePaths": [str(ws)],
        }
        res = _run_subprocess(payload, env)
        assert res.returncode == 0
        assert res.stderr == ""

        out = json.loads(res.stdout)
        # Exact context-gate/internal/wire/wire.go protojson contract: injectSteps (NOT steps).
        assert list(out.keys()) == ["injectSteps"]
        assert len(out["injectSteps"]) == 1
        assert list(out["injectSteps"][0].keys()) == ["systemMessage"]
        assert list(out["injectSteps"][0]["systemMessage"].keys()) == ["systemMessage"]
        msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "vn-gov-docx (0.81)" in msg
        assert "ondemand:tk-create-docx (0.75)" in msg
        assert "vn-vanban-hanhchinh (0.64)" in msg
        assert "extra-fourth (0.55)" in msg
        assert "extra-fifth" not in msg
        assert "call bot-mcps_skill-search get_skill/materialize_skill" in msg
        assert "Extra sentence ignored" not in msg

        # Verify direct embed + Qdrant calls (no _staleness_warning / server import path).
        assert [h["path"] for h in hits] == ["/embed", "/collections/claude_skills/points/query/groups"]
        assert hits[1]["body"]["score_threshold"] == 0.50

        # Verify concierge ledger row emitted with harness="agy" and analyze.py-compatible shape.
        rows = _read_ledger(tmp_path)
        assert len(rows) == 1
        row = rows[0]
        assert row["ev"] == "offer"
        assert row["band"] == "offer"
        assert row["harness"] == "agy"
        assert row["sid"] == "conv-wire-1"
        assert row["fallback"] is None
        q_text = "Audit Vietnamese docx formatting under Decree 30"
        assert "q" not in row
        assert row["q_len"] == len(q_text)
        assert row["q_hash"] == hashlib.sha256(q_text.encode("utf-8")).hexdigest()[:12]
        assert row["offered"] == [
            ["vn-gov-docx", 0.8123],
            ["ondemand:tk-create-docx", 0.7538],
            ["vn-vanban-hanhchinh", 0.641],
            ["extra-fourth", 0.55],
        ]
        assert isinstance(row["embed_ms"], int)
        assert isinstance(row["qdrant_ms"], int)

        # Verify state directory/file permissions mirror agyseen.go (0700 dir, 0600 file).
        seen_dir = tmp_path / "agy-seen"
        assert stat.S_IMODE(seen_dir.stat().st_mode) == 0o700
        seen_files = list(seen_dir.glob("*.json"))
        assert len(seen_files) == 1
        assert stat.S_IMODE(seen_files[0].stat().st_mode) == 0o600
    finally:
        srv.shutdown()
        srv.server_close()


def test_turn_start_dedup_fires_once_per_new_user_turn(tmp_path):
    groups = [_group("vn-gov-docx", 0.80, "Render Vietnamese government docx.")]
    srv, port, hits = _make_mock_server(groups=groups)
    try:
        env = _base_env(tmp_path, port)
        # Turn 1, invocation 0 -> fires (2 HTTP calls: embed + qdrant).
        p1 = {"conversationId": "conv-dedup", "invocationNum": 0, "initialNumSteps": 0, "lastUserInput": "Check Decree 30 formatting"}
        r1 = _run_subprocess(p1, env)
        assert "injectSteps" in json.loads(r1.stdout)
        assert len(hits) == 2

        # Turn 1, intermediate tool-loop call (invocationNum > 0) -> silent, 0 new HTTP calls.
        p1_cont = {**p1, "invocationNum": 1}
        r1_cont = _run_subprocess(p1_cont, env)
        assert r1_cont.stdout == "{}\n"
        assert r1_cont.stderr == ""
        assert len(hits) == 2

        # Turn 1, repeated invocationNum == 0 with same step count and same prompt -> silent, 0 new HTTP calls.
        r1_dup = _run_subprocess(p1, env)
        assert r1_dup.stdout == "{}\n"
        assert len(hits) == 2

        # Turn 2, new prompt & higher step count -> fires again.
        p2 = {"conversationId": "conv-dedup", "invocationNum": 0, "initialNumSteps": 6, "lastUserInput": "Review SSH tunnel failure"}
        r2 = _run_subprocess(p2, env)
        assert "injectSteps" in json.loads(r2.stdout)
        assert len(hits) == 4

        # Turn 3, same prompt text on a later turn (higher step count) -> fires again.
        p3 = {"conversationId": "conv-dedup", "invocationNum": 0, "initialNumSteps": 12, "lastUserInput": "Review SSH tunnel failure"}
        r3 = _run_subprocess(p3, env)
        assert "injectSteps" in json.loads(r3.stdout)
        assert len(hits) == 6

        # Turn 4, step count drop (after /compact) -> fires again.
        p4 = {"conversationId": "conv-dedup", "invocationNum": 0, "initialNumSteps": 2, "lastUserInput": "Review SSH tunnel failure"}
        r4 = _run_subprocess(p4, env)
        assert "injectSteps" in json.loads(r4.stdout)
        assert len(hits) == 8

        # Turn 5, new prompt when initialNumSteps is omitted (0) -> fires again, repeat skips.
        p5 = {"conversationId": "conv-dedup-nostep", "invocationNum": 0, "lastUserInput": "Draft a press release"}
        assert "injectSteps" in json.loads(_run_subprocess(p5, env).stdout)
        assert len(hits) == 10
        assert _run_subprocess(p5, env).stdout == "{}\n"
        assert len(hits) == 10
        p5b = {"conversationId": "conv-dedup-nostep", "invocationNum": 0, "lastUserInput": "Inspect Qdrant collection"}
        assert "injectSteps" in json.loads(_run_subprocess(p5b, env).stdout)
        assert len(hits) == 12
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("prompt", [
    "/compact",
    "/goal run full suite",
    "  /plan migrate db",
    "",
    "   ",
    "ok",
    "thanks!",
    "LGTM",
    "hi",
    "<task-notification>done</task-notification>",
    "<agent-message from='x'>hello</agent-message>",
    "This session is being continued from a previous conversation",
])
def test_slash_trivial_and_synthetic_turns_bypass_with_zero_network_calls(tmp_path, prompt):
    groups = [_group("vn-gov-docx", 0.95, "Should never be returned on bypass.")]
    srv, port, hits = _make_mock_server(groups=groups)
    try:
        env = _base_env(tmp_path, port)
        res = _run_subprocess(
            {"conversationId": "conv-skip", "invocationNum": 0, "lastUserInput": prompt},
            env,
        )
        assert res.returncode == 0
        assert res.stdout == "{}\n"
        assert res.stderr == ""
        assert hits == []
        assert _read_ledger(tmp_path) == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_subagent_turn_skipped_with_zero_network_calls(tmp_path):
    srv, port, hits = _make_mock_server(groups=[_group("vn-gov-docx", 0.90, "desc")])
    try:
        env = _base_env(tmp_path, port)
        for extra in (
            {"agent_id": "sub-123"},
            {"transcriptPath": "/tmp/conv/subagents/child.jsonl"},
            {"parentSession": "parent-1"},
        ):
            res = _run_subprocess(
                {"conversationId": "conv-sub", "invocationNum": 0, "lastUserInput": "Audit docx formatting", **extra},
                env,
            )
            assert res.returncode == 0
            assert res.stdout == "{}\n"
        assert hits == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_off_core_filter_excludes_workspace_core_blocklist_and_twins(tmp_path):
    ws = tmp_path / "bot-r-d"
    _write_skill(ws / ".agents" / "skills", "core-skill")
    _write_skill(ws / ".agents" / "skills", "twin-skill")

    # Home ~/.agents/skills must NOT be mistaken for a bot's trimmed core.
    home_global = tmp_path / "home" / ".agents" / "skills"
    _write_skill(home_global, "global-only-skill")

    (tmp_path / "blocklist.json").write_text(
        json.dumps({"blocked": ["blocked-bare", "ondemand:blocked-qualified"]}),
        encoding="utf-8",
    )
    groups = [
        _group("core-skill", 0.95, "Already installed in bot core."),
        _group("ondemand:twin-skill", 0.93, "Twin of skill already installed in bot core."),
        _group("blocked-bare", 0.92, "Bare blocklisted skill."),
        _group("ondemand:blocked-bare", 0.91, "Qualified twin of bare blocklisted skill."),
        _group("ondemand:blocked-qualified", 0.90, "Qualified blocklisted skill."),
        _group("keep-twin", 0.78, "Preferred higher-scoring twin."),
        _group("ondemand:keep-twin", 0.74, "Lower-scoring twin must be deduplicated."),
        _group("global-only-skill", 0.70, "Present in global home pool only."),
    ]
    srv, port, _hits = _make_mock_server(groups=groups)
    try:
        env = _base_env(tmp_path, port)
        # First check with bot workspace: excludes core-skill, ondemand:twin-skill, and blocklist.
        res = _run_subprocess(
            {
                "conversationId": "conv-filter",
                "invocationNum": 0,
                "lastUserInput": "Need a specialized skill for this task",
                "workspacePaths": [str(ws)],
            },
            env,
        )
        assert res.returncode == 0
        msg = json.loads(res.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "core-skill" not in msg
        assert "twin-skill" not in msg
        assert "blocked-bare" not in msg
        assert "blocked-qualified" not in msg
        assert "ondemand:keep-twin" not in msg
        assert "- keep-twin (0.78)" in msg
        assert "- global-only-skill (0.70)" in msg

        # Second check with cwd == HOME: must NOT exclude global-only-skill.
        res_home = _run_subprocess(
            {
                "conversationId": "conv-filter-home",
                "invocationNum": 0,
                "lastUserInput": "Need a specialized skill for this task",
                "cwd": str(tmp_path / "home"),
            },
            env,
        )
        msg_home = json.loads(res_home.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "- global-only-skill (0.70)" in msg_home
        assert "- core-skill (0.95)" in msg_home
        assert "blocked-bare" not in msg_home
    finally:
        srv.shutdown()
        srv.server_close()


def test_score_threshold_keeps_0_50_and_drops_below(tmp_path):
    groups = [
        _group("exact-threshold", 0.50, "Exactly at 0.50 threshold."),
        _group("just-below", 0.4999, "Below 0.50 threshold."),
    ]
    srv, port, _hits = _make_mock_server(groups=groups)
    try:
        env = _base_env(tmp_path, port)
        res = _run_subprocess(
            {"conversationId": "conv-thr-1", "invocationNum": 0, "lastUserInput": "Run semantic boundary test"},
            env,
        )
        msg = json.loads(res.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "exact-threshold (0.50)" in msg
        assert "just-below" not in msg
    finally:
        srv.shutdown()
        srv.server_close()

    # When nothing clears 0.50, emit silence {} and log getaway row.
    srv2, port2, _hits2 = _make_mock_server(groups=[_group("low-score", 0.49, "Too low.")])
    try:
        env2 = _base_env(tmp_path / "low", port2)
        res2 = _run_subprocess(
            {"conversationId": "conv-thr-2", "invocationNum": 0, "lastUserInput": "Run low score turn"},
            env2,
        )
        assert res2.returncode == 0
        assert res2.stdout == "{}\n"
        assert res2.stderr == ""
        rows = _read_ledger(tmp_path / "low")
        assert len(rows) == 1
        assert rows[0]["band"] == "getaway"
        assert rows[0]["offered"] == []
        assert rows[0]["fallback"] is None
        assert rows[0]["harness"] == "agy"
    finally:
        srv2.shutdown()
        srv2.server_close()


def test_1000ms_fail_open_timeout_and_connection_errors(tmp_path):
    assert agy_preinvocation.TOTAL_BUDGET_S == 1.000
    assert agy_preinvocation.MIN_REMAINING_S == 0.005

    # Case 0: embed latency of 600 ms (previously dropped at 400 ms) now succeeds within 1000 ms.
    srv_mid, port_mid, _hits_mid = _make_mock_server(
        groups=[_group("vn-gov-docx", 0.80, "Render Vietnamese docx.")],
        embed_delay_s=0.60,
    )
    try:
        res_mid = _run_subprocess(
            {"conversationId": "conv-mid-1", "invocationNum": 0, "lastUserInput": "Audit docx layout formatting"},
            _base_env(tmp_path / "mid-embed", port_mid),
        )
        assert res_mid.returncode == 0
        assert res_mid.stderr == ""
        assert "vn-gov-docx (0.80)" in json.loads(res_mid.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        rows_mid = _read_ledger(tmp_path / "mid-embed")
        assert len(rows_mid) == 1
        assert rows_mid[0]["fallback"] is None
        assert rows_mid[0]["embed_ms"] >= 500
    finally:
        srv_mid.shutdown()
        srv_mid.server_close()

    # Case 1: embed server hangs past 1000 ms -> hook exits 0 silently within ~1.55 s total (including Python startup).
    srv, port, _hits = _make_mock_server(embed_delay_s=2.0)
    try:
        env = _base_env(tmp_path / "slow-embed", port)
        t0 = time.monotonic()
        res = _run_subprocess(
            {"conversationId": "conv-slow-1", "invocationNum": 0, "lastUserInput": "Trigger embed timeout test"},
            env,
        )
        elapsed = time.monotonic() - t0
        assert res.returncode == 0
        assert res.stdout == "{}\n"
        assert res.stderr == ""
        assert elapsed < 1.55, f"hook exceeded fail-open budget: {elapsed:.3f}s"
        rows = _read_ledger(tmp_path / "slow-embed")
        assert len(rows) == 1
        assert rows[0]["fallback"] == "embed_timeout"
        assert rows[0]["harness"] == "agy"
    finally:
        srv.shutdown()
        srv.server_close()

    # Case 2: embed server sends headers promptly then stalls body read -> still capped at explicit budget_s.
    srv_t, port_t, _hits_t = _make_mock_server(embed_delay_s=0.15, body_trickle_delay_s=1.5)
    try:
        t0 = time.monotonic()
        out = agy_preinvocation.run_hook(
            json.dumps({"conversationId": "conv-trickle", "invocationNum": 0, "lastUserInput": "Trickle body test"}).encode(),
            state_dir=tmp_path / "trickle-seen",
            embed_url=f"http://127.0.0.1:{port_t}/embed",
            qdrant_url=f"http://127.0.0.1:{port_t}/collections/claude_skills/points/query/groups",
            budget_s=0.400,
        )
        elapsed = time.monotonic() - t0
        assert out == "{}\n"
        assert elapsed < 0.55, f"in-process run_hook exceeded 400ms cap: {elapsed:.3f}s"
    finally:
        srv_t.shutdown()
        srv_t.server_close()

    # Case 3: connection refused -> immediate silent fail-open with embed_down ledger row.
    srv_closed, port_closed, _ = _make_mock_server()
    srv_closed.shutdown()
    srv_closed.server_close()
    env_down = _base_env(tmp_path / "down", port_closed)
    res_down = _run_subprocess(
        {"conversationId": "conv-down", "invocationNum": 0, "lastUserInput": "Trigger connection refused test"},
        env_down,
    )
    assert res_down.returncode == 0
    assert res_down.stdout == "{}\n"
    assert res_down.stderr == ""
    assert _read_ledger(tmp_path / "down")[0]["fallback"] == "embed_down"

    # Case 4: wrong embedding dimension (non-Option-B) -> silent fail-open.
    srv_dim, port_dim, _ = _make_mock_server(embed_dim=384)
    try:
        env_dim = _base_env(tmp_path / "dim", port_dim)
        res_dim = _run_subprocess(
            {"conversationId": "conv-dim", "invocationNum": 0, "lastUserInput": "Trigger wrong dim test"},
            env_dim,
        )
        assert res_dim.returncode == 0
        assert res_dim.stdout == "{}\n"
        assert res_dim.stderr == ""
        assert _read_ledger(tmp_path / "dim")[0]["fallback"] == "embed_down"
    finally:
        srv_dim.shutdown()
        srv_dim.server_close()

    # Case 5: Qdrant HTTP 500 -> silent fail-open with qdrant_down ledger row.
    srv_q, port_q, _ = _make_mock_server(qdrant_status=500)
    try:
        env_q = _base_env(tmp_path / "q500", port_q)
        res_q = _run_subprocess(
            {"conversationId": "conv-q500", "invocationNum": 0, "lastUserInput": "Trigger qdrant error test"},
            env_q,
        )
        assert res_q.returncode == 0
        assert res_q.stdout == "{}\n"
        assert res_q.stderr == ""
        assert _read_ledger(tmp_path / "q500")[0]["fallback"] == "qdrant_down"
    finally:
        srv_q.shutdown()
        srv_q.server_close()


def test_corrupt_stdin_and_unwritable_ledger_fail_silent(tmp_path):
    groups = [_group("vn-gov-docx", 0.85, "Render Vietnamese docx.")]
    srv, port, _ = _make_mock_server(groups=groups)
    try:
        # Place a regular file where the ledger directory should be so mkdir fails.
        blocker = tmp_path / "not-a-dir"
        blocker.write_text("x", encoding="utf-8")
        env = _base_env(tmp_path, port)
        env["SKILL_CONCIERGE_LOG"] = str(blocker)

        res_bad = _run_subprocess("{not json", env)
        assert res_bad.returncode == 0
        assert res_bad.stdout == "{}\n"
        assert res_bad.stderr == ""

        res_ok = _run_subprocess(
            {"conversationId": "conv-ledger-err", "invocationNum": 0, "lastUserInput": "Audit Vietnamese docx layout"},
            env,
        )
        assert res_ok.returncode == 0
        assert res_ok.stderr == ""
        assert "vn-gov-docx (0.85)" in json.loads(res_ok.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_skill_blocklist_kill_switch_and_env_bot_core(tmp_path):
    bots_dir = tmp_path / "bots"
    _write_skill(bots_dir / "vgp" / ".agents" / "skills", "vgp-daily-count")
    (tmp_path / "blocklist.json").write_text(json.dumps({"blocked": ["off-blocked"]}), encoding="utf-8")
    groups = [
        _group("vgp-daily-count", 0.90, "Daily VGP count."),
        _group("off-blocked", 0.80, "Blocklisted off-core skill."),
    ]
    srv, port, _ = _make_mock_server(groups=groups)
    try:
        env = _base_env(tmp_path, port)
        env["SKILL_ORCA_BOTS_DIR"] = str(bots_dir)
        env["SKILL_CONCIERGE_BOT"] = "vgp"
        env["SKILL_BLOCKLIST"] = "0"
        res = _run_subprocess(
            {"conversationId": "conv-killswitch", "invocationNum": 0, "lastUserInput": "Run daily count report"},
            env,
        )
        msg = json.loads(res.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "vgp-daily-count" not in msg
        assert "off-blocked (0.80)" in msg
    finally:
        srv.shutdown()
        srv.server_close()


def test_ledger_omits_raw_prompt_and_secret_token(tmp_path):
    fake_secret = "sk-" + "test" + "Fake" + "9x7Z" + "0123456789" + "abcdef"
    prompt = f"Rotate credential token {fake_secret} for staging gateway"
    srv, port, _hits = _make_mock_server(groups=[_group("vn-gov-docx", 0.72, "Helper desc.")])
    try:
        res = _run_subprocess(
            {"conversationId": "conv-secret-1", "invocationNum": 0, "lastUserInput": prompt},
            _base_env(tmp_path, port),
        )
        assert res.returncode == 0
        assert res.stderr == ""
        ledger_path = tmp_path / "logs" / "skill-invocation-ledger.log"
        raw_ledger = ledger_path.read_text(encoding="utf-8")
        rows = _read_ledger(tmp_path)
        assert len(rows) == 1
        row = rows[0]
        assert fake_secret not in raw_ledger
        assert "Rotate credential" not in raw_ledger
        assert "staging gateway" not in raw_ledger
        assert "q" not in row
        assert row["q_len"] == len(prompt.strip())
        assert row["q_hash"] == hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()[:12]
        assert row["harness"] == "agy"
    finally:
        srv.shutdown()
        srv.server_close()
