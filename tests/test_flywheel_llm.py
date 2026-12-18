"""Offline tests for flywheel_llm.chat()'s 9Router Caller Contract (R-028).

Background (2026-12-18). 9Router v0.6.3 defaults an omitted `stream` field to a
mislabelled SSE path (`chunks/8895.js`: `aT = (!!aS || !1 !== a.stream)` -> `true`
unless `Accept: application/json` arrives without `text/event-stream`). Valid
`200 application/json` replies from `clinepass`/`opencode-go` legs are then stamped
`Content-Type: text/event-stream`, logged as `[Empty streaming response]` with
`tokens: {0, 0}`, discarded by combo `empty-peek`, and the call falls through to
metered `commandcode` (`51.08s` omitted vs `6.28s` with `"stream": false`).

These tests capture the outgoing `urllib.request.Request` with a monkeypatched
`urlopen` (100% offline) and assert the contract on the wire: explicit
`"stream": False` in the JSON body, `Accept: application/json` header, and a
`max_tokens` that cannot starve DeepSeek reasoning tokens (HTTP 500 on tiny caps).
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import flywheel_llm


class _FakeResponse:
    """Minimal stand-in for the object urlopen() yields as a context manager."""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _completion(content: str = '{"ok": true}') -> dict:
    return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    """chat() sleeps rate_s between calls; keep the suite fast."""
    monkeypatch.setattr(flywheel_llm.time, "sleep", lambda *_: None)


def _capture(monkeypatch):
    """Patch urlopen to record the outgoing Request and return a valid completion."""
    captured = {}

    def _spy(req, *a, **k):
        captured["req"] = req
        return _FakeResponse(_completion())

    monkeypatch.setattr(flywheel_llm.urllib.request, "urlopen", _spy)
    return captured


def _assert_caller_contract(req):
    body = json.loads(req.data.decode("utf-8"))
    assert "stream" in body and body["stream"] is False, (
        "9Router Caller Contract (R-028): chat() must send explicit \"stream\": false"
    )
    assert req.get_header("Accept") == "application/json"
    assert req.get_header("Content-type") == "application/json"
    assert body["max_tokens"] >= 1024
    return body


def test_chat_sends_explicit_stream_false_and_accept_header(monkeypatch):
    captured = _capture(monkeypatch)
    assert flywheel_llm.chat("sys", "user", rate_s=0) == {"ok": True}
    _assert_caller_contract(captured["req"])


def test_chat_with_schema_sends_explicit_stream_false(monkeypatch):
    captured = _capture(monkeypatch)
    flywheel_llm.chat("sys", "user", rate_s=0, schema={"type": "object"})
    _assert_caller_contract(captured["req"])
