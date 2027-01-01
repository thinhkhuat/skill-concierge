"""ADR-0061 Jev skill router — pinned offline (no network: catalogue, Jev, embed and retrieval
are replaced; main() runs in-process on a stdin fake, exactly as the hook does).

Covered:
  • the offer is the rerank Choice's top 5, in its order (never collapsed to one row, even when
    the Choice is confident — measured: that lowered recall);
  • no candidate's `fits` reaches the floor -> authorized skip, locked "Jev needs-a-skill gate"
    signature, band `jev_skip`;
  • a non-English prompt, no TYPESAFE_API_KEY, ENFORCER_JEV_ROUTER=0 (or the ADR-0060
    ENFORCER_JEV_GATE=0 alias) and a named route never call Jev;
  • any Jev failure or a blown budget -> the embedding path decides, error recorded;
  • embed down -> a Jev verdict still serves the turn;
  • the conversation context comes from the transcript tail;
  • the warm relay falls back to a direct call only when the shim lacks the route or is not
    listening — never after a timeout.
The live calls are exercised by the deploy-time end-to-end check (real key, real API).
"""

import importlib.util
import io
import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENFORCER = ROOT / "hooks" / "scripts" / "enforcer.py"
PROMPT = "please back up settings.json and wire up the new local model"
CATALOG = [("update-config", "Configure the Claude Code harness via settings.json."),
           ("ak-git", "Git operations with conventional commits."),
           ("session-handoff", "Structured end-of-session summary."),
           ("tk-research", "Research a topic into a briefing.")]


def _load(tmp_path, **env):
    old = dict(os.environ)
    for k in ("ENFORCER_JEV_ROUTER", "ENFORCER_JEV_GATE",    # the router is read at import: an exported
              "ENFORCER_JEV_URL", "ENFORCER_JEV_KEY",        # off switch or this machine's gateway wiring
              "ENFORCER_JEV_MODEL", "ENFORCER_JEV_TIMEOUT",  # must not leak in
              "ENFORCER_JEV_FITS_FLOOR", "FLYWHEEL_LLM_ENDPOINT"):
        os.environ.pop(k, None)
    os.environ.update({"SKILL_CONCIERGE_LOG": str(tmp_path), **env})
    try:
        spec = importlib.util.spec_from_file_location(f"enforcer_router_{abs(hash((str(tmp_path), str(env))))}", ENFORCER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.environ.clear()
        os.environ.update(old)


def _rerank(conf, fits, probs):
    ans = {"which": {"type": "choice", "choice": max(probs, key=probs.get), "confidence": conf,
                     "probabilities": probs}}
    ans.update({f"fits::{i}": {"type": "noul", "noul": f} for i, f in enumerate(fits)})
    return ans


def _wide(names):
    return {"wide::0": {"type": "choice", "confidence": 0.5,
                        "probabilities": {n: round(1 / (i + 2), 3) for i, n in enumerate(names)}}}


def _run(mod, monkeypatch, prompt=PROMPT, rerank=None, jev_error=None, key="test-key",
         embed_error=None, transcript="", answer=None):
    """main() on a fake stdin -> (stdout, jev calls, embed reached, ledger rows)."""
    calls, reached = [], {"embed": False}

    def fake_call(state, questions, tier, key, timeout):
        calls.append((state, sorted(questions)))
        if answer:
            return answer("wide" if any(q.startswith("wide::") for q in questions) else "rerank", tier)
        if jev_error:
            raise jev_error
        if any(q.startswith("wide::") for q in questions):
            return _wide([n for n, _ in CATALOG]), "relay", "jev-1.13.0"
        return rerank, "relay", "jev-1.13.0"

    def fake_embed(_text):
        reached["embed"] = True
        if embed_error:
            raise embed_error
        return [0.0] * 768

    if key is None:
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TYPESAFE_API_KEY", key)
    monkeypatch.setattr(mod, "_jev_catalog", lambda: list(CATALOG))
    monkeypatch.setattr(mod, "_jev_call", fake_call)
    monkeypatch.setattr(mod, "_embed", fake_embed)
    monkeypatch.setattr(mod, "_retrieve", lambda v: [("tk-research", "Research a topic into a briefing.", 0.62),
                                                     ("ak-git", "Git operations.", 0.55)])
    monkeypatch.setattr(mod, "_retrieve_external", lambda v, top=0.0: [])
    monkeypatch.setattr(mod, "_retrieve_foreign", lambda v, top, names: [])
    monkeypatch.setattr(mod, "_intent_conversational", lambda v: False)
    monkeypatch.setattr(mod, "_route_hits", lambda p, keepoff=frozenset(): [])
    payload = {"prompt": prompt, "session_id": "t", "transcript_path": transcript}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    mod.main()
    rows = [json.loads(ln) for ln in mod.LEDGER.read_text(encoding="utf-8").splitlines()] \
        if mod.LEDGER.exists() else []
    return out.getvalue(), calls, reached["embed"], rows


CONFIDENT = _rerank(0.93, [0.9, 0.2, 0.1, 0.1], {"update-config": 0.93, "ak-git": 0.04,
                                                  "session-handoff": 0.02, "tk-research": 0.01})
SPREAD = _rerank(0.40, [0.6, 0.5, 0.4, 0.1], {"update-config": 0.30, "ak-git": 0.45,
                                               "session-handoff": 0.20, "tk-research": 0.05})
NO_FIT = _rerank(0.30, [0.10, 0.12, 0.05, 0.02], {"update-config": 0.4, "ak-git": 0.3,
                                                  "session-handoff": 0.2, "tk-research": 0.1})


def test_confident_choice_still_offers_the_ranked_rows(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    out, calls, _, rows = _run(mod, monkeypatch, rerank=CONFIDENT)
    assert len(calls) == 2                                  # wide, then rerank
    assert [r[0] for r in rows[-1]["offered"]] == ["update-config", "ak-git", "session-handoff", "tk-research"]
    assert rows[-1]["band"] == "offer" and out.index("update-config") < out.index("ak-git")
    assert rows[-1]["jev"]["lead"] == "update-config" and rows[-1]["jev"]["via"] == "relay"
    assert mod.WHOLE_SHELF_HEAD.strip() in out and mod.PREVIEW_HEAD.strip() not in out   # the agent is told what it holds


def test_router_event_records_the_model_and_its_tunable_settings(tmp_path, monkeypatch):
    mod = _load(tmp_path, ENFORCER_JEV_FITS_FLOOR="0.25", ENFORCER_JEV_TIMEOUT="2.0")
    _, _, _, rows = _run(mod, monkeypatch, rerank=CONFIDENT)
    ev = rows[-1]["jev"]
    assert (ev["model"], ev["floor"], ev["to"]) == (mod.JEV_DIRECT_TS_MODEL, 0.25, 2.0)


def test_offer_is_capped_and_in_choice_order(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    monkeypatch.setattr(mod, "JEV_OFFER_ROWS", 3)
    out, _, _, rows = _run(mod, monkeypatch, rerank=SPREAD)
    assert [r[0] for r in rows[-1]["offered"]] == ["ak-git", "update-config", "session-handoff"]
    assert out.index("ak-git") < out.index("update-config") < out.index("session-handoff")
    assert "tk-research" not in out


def test_no_fitting_candidate_takes_the_authorized_skip(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    out, _, _, rows = _run(mod, monkeypatch, rerank=NO_FIT)
    assert "SKILL-CHECK:" in out and "Jev needs-a-skill gate" in out and "0.12 < 0.30" in out
    assert rows[-1]["band"] == "jev_skip" and rows[-1]["jev"]["fit"] == 0.12
    assert rows[-1]["offered"]                              # what retrieval would have shown


@pytest.mark.parametrize("prompt", ["làm ơn sao lưu settings.json rồi cấu hình model mới",
                                    "请帮我备份设置文件然后配置新的模型"])
def test_non_english_prompt_never_calls_jev(tmp_path, monkeypatch, prompt):
    mod = _load(tmp_path)
    _, calls, embed, rows = _run(mod, monkeypatch, prompt=prompt, rerank=CONFIDENT)
    assert not calls and embed and "jev" not in rows[-1]


def test_no_key_kill_switch_and_alias_make_no_call(tmp_path, monkeypatch):
    for sub, env, key in (("nokey", {}, None), ("off", {"ENFORCER_JEV_ROUTER": "0"}, "k"),
                          ("alias", {"ENFORCER_JEV_GATE": "0"}, "k")):
        mod = _load(tmp_path / sub, **env)
        _, calls, embed, rows = _run(mod, monkeypatch, rerank=CONFIDENT, key=key)
        assert not calls and embed and "jev" not in rows[-1], sub


def test_named_route_never_asks_jev(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    started = []
    monkeypatch.setattr(mod, "_jev_start", lambda *a: started.append(a))
    orig = mod.main

    def main_with_route():
        mod._route_hits = lambda p, keepoff=frozenset(): [("tk-research", "desc", 1.0)]
        return orig()
    monkeypatch.setattr(mod, "main", main_with_route)
    _run(mod, monkeypatch, rerank=CONFIDENT)
    assert not started


def test_jev_failure_leaves_the_embedding_path_to_decide(tmp_path, monkeypatch):
    for err in (TimeoutError("slow"), OSError("refused"), KeyError("answers")):
        mod = _load(tmp_path / type(err).__name__)
        out, calls, embed, rows = _run(mod, monkeypatch, jev_error=err)
        assert calls and embed
        assert "Jev needs-a-skill gate" not in out and "tk-research" in out    # retrieval's menu
        assert mod.PREVIEW_HEAD.strip() in out and mod.WHOLE_SHELF_HEAD.strip() not in out   # labelled as a preview
        assert rows[-1]["band"] == "offer" and rows[-1]["jev"]["err"] == type(err).__name__
        assert rows[-1]["jev"]["leg"] == "router"   # tells it from the v0.50.0 leg's unmarked {err, ms}


def test_malformed_rerank_answer_keeps_the_wide_menu(tmp_path, monkeypatch):
    """ADR-0087: a rerank answer the policy refuses no longer drops the turn to the embedding menu; the wide
    pass's own menu stands, and the refusal is still recorded."""
    for bad in (_rerank(1.7, [0.9, 0.1, 0.1, 0.1], {"update-config": 1.0}),          # out of range
                _rerank(0.9, [0.9, 0.1, 0.1, 0.1], {"not-in-shortlist": 1.0})):      # names nothing offered
        mod = _load(tmp_path / str(abs(hash(json.dumps(bad)))))
        _, _, _embed, rows = _run(mod, monkeypatch, rerank=bad)
        jev = rows[-1]["jev"]
        assert rows[-1]["band"] == "offer" and jev["stage"] == "wide"
        assert jev["fell"] == [[mod.JEV_DIRECT_TS_MODEL, "ValueError"]] and "err" not in jev


def test_blown_budget_is_abandoned(tmp_path, monkeypatch):
    mod = _load(tmp_path, ENFORCER_JEV_BUDGET="0.05")
    monkeypatch.setattr(mod, "_jev_route", lambda p, t, *_w: (time.sleep(0.5), {"result": ("offer", [], 0.9)})[1])
    out, _, embed, rows = _run(mod, monkeypatch, rerank=CONFIDENT)
    assert embed and rows[-1]["jev"]["err"] == "BudgetExceeded" and "tk-research" in out
    assert rows[-1]["jev"]["leg"] == "router"


def test_embed_down_still_served_by_jev(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    out, _, _, rows = _run(mod, monkeypatch, rerank=CONFIDENT, embed_error=OSError("shim down"))
    assert "update-config" in out and rows[-1]["band"] == "offer"
    assert rows[-1]["offered"][0][0] == "update-config" and mod.WHOLE_SHELF_HEAD.strip() in out


def test_context_comes_from_the_transcript_tail(tmp_path, monkeypatch):
    tr = tmp_path / "t.jsonl"
    recs = [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Skill", "input": {"skill": "ak:git"}},
                {"type": "text", "text": "Staged three files. Commit them now?"}]}},
            {"type": "assistant", "isSidechain": True, "message": {"content": [
                {"type": "text", "text": "subagent chatter must not leak in"}]}},
            {"type": "user", "message": {"content": "Base directory for this skill: /x/skills/session-handoff\n"}}]
    tr.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    mod = _load(tmp_path / "m")
    _, calls, _, _ = _run(mod, monkeypatch, rerank=CONFIDENT, transcript=str(tr))
    state = calls[0][0]
    assert state["recent_context"] == "Staged three files. Commit them now?"
    assert state["skills_already_loaded_this_session"] == ["ak-git", "session-handoff"]
    assert mod._jev_context(str(tmp_path / "missing.jsonl")) == ("", [])


def test_relay_falls_back_to_direct_only_when_the_route_is_missing(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    seen = []

    def post(url, body, timeout, headers=None):
        seen.append(url)
        if url == mod.JEV_RELAY_URL:
            raise failure
        return {"answers": {"ok": True}}
    monkeypatch.setattr(mod, "_post_json", post)
    for failure, direct in ((mod.urllib.error.HTTPError(mod.JEV_RELAY_URL, 404, "nf", {}, None), True),
                            (mod.urllib.error.URLError(ConnectionRefusedError()), True),
                            (TimeoutError("slow"), False),
                            (mod.urllib.error.HTTPError(mod.JEV_RELAY_URL, 401, "auth", {}, None), False)):
        seen.clear()
        if direct:
            assert mod._jev_call({}, {}, mod._jev_bench()[0], "k", 1.0) [:2] == ({"ok": True}, "direct")
            assert seen == [mod.JEV_RELAY_URL, mod.JEV_URL]
        else:
            with pytest.raises(type(failure)):
                mod._jev_call({}, {}, mod._jev_bench()[0], "k", 1.0)
            assert seen == [mod.JEV_RELAY_URL]


def test_non_finite_probability_keeps_the_wide_menu(tmp_path, monkeypatch):
    for bad in (_rerank(0.9, [float("nan"), 0.5, 0.1, 0.1], {"update-config": 0.9}),
                _rerank(0.9, [0.9, 0.5, 0.1, 0.1], {"update-config": float("inf"), "ak-git": 0.1})):
        mod = _load(tmp_path / str(abs(hash(repr(bad)))))
        out, _, _embed, rows = _run(mod, monkeypatch, rerank=bad)
        jev = rows[-1]["jev"]
        assert rows[-1]["band"] == "offer" and jev["stage"] == "wide" and jev["fell"][0][1] == "ValueError"
        assert mod.WHOLE_SHELF_HEAD.strip() in out, "the wide menu is a whole-shelf ranking"


def test_unexpected_error_in_the_worker_is_contained(tmp_path, monkeypatch):
    mod = _load(tmp_path)

    def broken(_path):
        raise AttributeError("'NoneType' object has no attribute 'get'")
    monkeypatch.setattr(mod, "_jev_context", broken)
    out, _, embed, rows = _run(mod, monkeypatch, rerank=CONFIDENT)
    assert embed and "tk-research" in out and rows[-1]["jev"]["err"] == "AttributeError"
    assert rows[-1]["jev"]["leg"] == "router"   # the thread-boundary error path


def test_outage_served_by_jev_stays_visible_in_the_ledger(tmp_path, monkeypatch):
    mod = _load(tmp_path)
    _, _, _, rows = _run(mod, monkeypatch, rerank=CONFIDENT, embed_error=OSError("shim down"))
    assert rows[-1]["fallback"] == "embed_down" and rows[-1]["jev"]["outage"] == "embed_down"


def test_relay_is_loopback_only(tmp_path):
    assert _load(tmp_path / "lo").JEV_RELAY_URL.startswith("http://127.0.0.1:")
    remote = _load(tmp_path / "remote", EMBED_SHIM_HOST="10.0.0.5")
    assert remote.JEV_RELAY_URL is None


def test_budget_cannot_exceed_the_ceiling(tmp_path):
    assert _load(tmp_path, ENFORCER_JEV_BUDGET="9").JEV_BUDGET_S == 7.8


def test_is_english_matches_the_calibration_rule(tmp_path):
    mod = _load(tmp_path)
    assert mod._is_english("commit now pls, and café is fine")          # one accented letter
    assert not mod._is_english("viết báo cáo")
    assert not mod._is_english("请帮我")


# Card 3058: the `fits` floor is 0.10 when Decision 2 answered the rerank, 0.30 for every other model.
def _fits(best):
    return _rerank(0.30, [best, 0.04, 0.03, 0.02], {"update-config": 0.4, "ak-git": 0.3,
                                                   "session-handoff": 0.2, "tk-research": 0.1})


def _answers(rerank, model, wide_model=None):
    def answer(leg, _tier):
        if leg == "wide":
            return _wide([n for n, _ in CATALOG]), "relay", wide_model or model
        return rerank, "relay", model
    return answer


@pytest.mark.parametrize("model", ["gemini-decision-2", "google/gemini-decision-2", "ocg/gemini-decision-2",
                                   "google/gemini-decision-2-20261201"])
def test_decision_2_offers_at_a_fit_of_015(tmp_path, monkeypatch, model):
    mod = _load(tmp_path)
    out, _, _, rows = _run(mod, monkeypatch, answer=_answers(_fits(0.15), model))
    assert rows[-1]["band"] == "offer" and rows[-1]["jev"]["floor"] == 0.10
    assert "Jev needs-a-skill gate" not in out and "update-config" in out


@pytest.mark.parametrize("embed_error", [None, TimeoutError("down")])   # the normal path and the outage path
def test_decision_2_still_skips_under_010(tmp_path, monkeypatch, embed_error):
    mod = _load(tmp_path)
    out, _, _, rows = _run(mod, monkeypatch, answer=_answers(_fits(0.05), "gemini-decision-2"),
                           embed_error=embed_error)
    assert rows[-1]["band"] == "jev_skip" and rows[-1]["jev"]["floor"] == 0.10
    assert "0.05 < 0.10" in out


@pytest.mark.parametrize("model", ["gemini-decision-1", "ocg/gemini-decision-1", "jev-1.14", "jev-1.16.0",
                                   "some-new-model", None])
def test_every_other_model_keeps_the_030_floor(tmp_path, monkeypatch, model):
    mod = _load(tmp_path)
    out, _, _, rows = _run(mod, monkeypatch, answer=_answers(_fits(0.15), model))
    assert rows[-1]["band"] == "jev_skip" and rows[-1]["jev"]["floor"] == 0.30
    assert "0.15 < 0.30" in out


@pytest.mark.parametrize("wide_model,rerank_model,band,floor", [
    ("gemini-decision-1", "gemini-decision-2", "offer", 0.10),
    ("gemini-decision-2", "jev-1.14", "jev_skip", 0.30),
])
def test_floor_follows_the_rerank_answer_not_the_wide_one(tmp_path, monkeypatch, wide_model, rerank_model,
                                                          band, floor):
    mod = _load(tmp_path)
    _, _, _, rows = _run(mod, monkeypatch, answer=_answers(_fits(0.15), rerank_model, wide_model))
    assert (rows[-1]["band"], rows[-1]["jev"]["floor"]) == (band, floor)


@pytest.mark.parametrize("first,second,band,floor", [
    ("gemini-decision-1", "gemini-decision-2", "offer", 0.10),
    ("gemini-decision-2", "jev-1.14", "jev_skip", 0.30),
])
def test_floor_follows_the_tier_that_took_over(tmp_path, monkeypatch, first, second, band, floor):
    mod = _load(tmp_path)
    monkeypatch.setenv("ENFORCER_JEV_BENCH", f"ts:{first} ts:{second}")

    def answer(leg, tier):
        if leg == "rerank" and tier["model"] == first:
            raise TimeoutError("first tier died before its rerank")
        return (_wide([n for n, _ in CATALOG]) if leg == "wide" else _fits(0.15)), "relay", tier["model"]

    _, _, _, rows = _run(mod, monkeypatch, answer=answer)
    assert (rows[-1]["band"], rows[-1]["jev"]["floor"], rows[-1]["jev"]["tier"]) == (band, floor, 1)


def test_an_explicit_floor_setting_holds_for_decision_2_too(tmp_path, monkeypatch):
    mod = _load(tmp_path, ENFORCER_JEV_FITS_FLOOR="0.25")
    out, _, _, rows = _run(mod, monkeypatch, answer=_answers(_fits(0.15), "gemini-decision-2"))
    assert rows[-1]["band"] == "jev_skip" and rows[-1]["jev"]["floor"] == 0.25
    assert "0.15 < 0.25" in out
