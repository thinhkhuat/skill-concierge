"""`scripts/calibrate_jev_gate.py` cache and snapshot integrity — offline (Jev, the corpus and the
catalogue are replaced; every path points into tmp_path).

Covered:
  • a keyless `wide` run that has rows left to score exits WITHOUT touching the catalogue snapshot
    (it used to overwrite W24's baseline before checking the key);
  • a run that scores keeps one snapshot file per catalogue hash; only a replay points W24's snapshot
    at it (`wide` scores recall, not the policy W22 relies on);
  • `curve`/`fit`/`rank`/`policy` fail loudly when no cached record matches today's catalogue,
    naming the catalogues the cache does hold, and `--catalog-hash` scores a named one;
  • cached answers are reused only while the live builders ask the same questions (wording,
    description cuts, chunk size); records from before the shape was stored count as LEGACY_SHAPE.
"""

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import calibrate_jev_gate as C  # noqa: E402

CATALOG = [["a", "first skill"], ["b", "second skill"]]
ROW = {"uuid": "u1", "prompt": "do the thing", "final_names": ["a"], "ts_local": "2026-09-30T10:00:00+07:00"}


def _real_enforcer(tmp_path):
    old = dict(os.environ)
    os.environ["SKILL_CONCIERGE_LOG"] = str(tmp_path)
    try:
        spec = importlib.util.spec_from_file_location("enforcer_cal_cache", ROOT / "hooks" / "scripts" / "enforcer.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.environ.clear()
        os.environ.update(old)


@pytest.fixture
def cal(tmp_path, monkeypatch):
    enf = _real_enforcer(tmp_path / "log")
    monkeypatch.setattr(enf, "_jev_catalog", lambda: [tuple(x) for x in CATALOG])
    monkeypatch.setattr(C, "load_enforcer", lambda: enf)
    monkeypatch.setattr(C, "CAL_DIR", tmp_path)
    monkeypatch.setattr(C, "CATALOG_SNAPSHOT", tmp_path / "invocable-catalog.json")
    monkeypatch.setattr(C, "WIDE_CACHE", tmp_path / "wide-scores.jsonl")
    monkeypatch.setattr(C, "CACHE", tmp_path / "suite-scores.jsonl")
    monkeypatch.setattr(C, "load_corpus", lambda path: [])
    monkeypatch.setattr(C, "pick", lambda enf, corpus, n, seed: ([ROW], []))
    return enf


def _args(**kw):
    base = dict(corpus=Path("x"), model="jev-1.13.0", unlabelled=0, seed=1, shelf="wide", variant="ctx",
                jobs=1, timeout=1.0, endpoint="ts", catalog_hash=None, holdout_from="2026-09-01", target=0.03)
    return types.SimpleNamespace(**(base | kw))


def test_keyless_wide_with_rows_to_score_leaves_the_snapshot_alone(cal, tmp_path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    C.CATALOG_SNAPSHOT.write_text(json.dumps([["kept", "baseline"]]))
    with pytest.raises(SystemExit):
        C.cmd_wide(_args())
    assert json.loads(C.CATALOG_SNAPSHOT.read_text()) == [["kept", "baseline"]]
    assert not list(tmp_path.glob("catalog-*.json"))


def test_a_scoring_run_keeps_one_snapshot_per_catalogue_hash(cal, tmp_path, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "dummy")
    ans = {"wide::0": {"type": "choice", "probabilities": {"a": 0.9, "b": 0.1}}}
    monkeypatch.setattr(C, "call", lambda *a, **k: (ans, 5, None, None))
    assert C.cmd_wide(_args()) == 0
    h = C.catalog_hash(CATALOG)
    assert json.loads((tmp_path / f"catalog-{h}.json").read_text()) == CATALOG
    assert not C.CATALOG_SNAPSHOT.exists()      # `wide` holds recall only: W24's baseline moves on a replay
    rec = json.loads(C.WIDE_CACHE.read_text().splitlines()[0])
    assert rec["qs"] == C.question_shape(cal)


def _rerank_record(cat, qs=None):
    rec = {"k": f"k-{cat}", "variant": "ctx", "model": "jev-1.13.0", "uuid": "u1", "src": "wide", "cat": cat,
           "shelf": ["a", "b"], "ans": {}}
    return rec | ({"qs": qs} if qs else {})


def test_zero_matching_records_fail_loudly_and_name_the_cached_catalogues(cal):
    C.CACHE.write_text(json.dumps(_rerank_record("f65af73783c60a68")) + "\n")
    with pytest.raises(SystemExit) as e:
        C.scored(cal, _args())
    assert "f65af73783c60a68" in str(e.value) and "--catalog-hash" in str(e.value)


def test_catalog_hash_scores_the_named_catalogue(cal):
    C.CACHE.write_text(json.dumps(_rerank_record("f65af73783c60a68")) + "\n")
    P, U, n_pos, _ = C.scored(cal, _args(catalog_hash="f65af73783c60a68"))
    assert [r["uuid"] for r, _ in P] == ["u1"] and n_pos == 1


def test_answers_are_reused_only_for_the_same_question_shape(cal, monkeypatch):
    shape = C.question_shape(cal)
    assert C.usable({"qs": shape}, shape)
    assert C.usable({}, C.LEGACY_SHAPE) and not C.usable({}, "other")
    monkeypatch.setattr(cal, "JEV_WIDE_DESC", cal.JEV_WIDE_DESC + 40)
    assert C.question_shape(cal) != shape                     # a longer wide cut is a new shape
    monkeypatch.setattr(cal, "JEV_WIDE_DESC", cal.JEV_WIDE_DESC - 40)
    monkeypatch.setattr(cal, "JEV_CHOICE_INSTRUCTIONS", "Pick one.")
    assert C.question_shape(cal) != shape                     # new wording is a new shape
    C.CACHE.write_text(json.dumps(_rerank_record(C.catalog_hash(CATALOG), qs="stale-shape")) + "\n")
    with pytest.raises(SystemExit):                           # stale answers are never scored
        C.scored(cal, _args())


# --- model-aware fits floor (item 3087 / card 3058) ----------------------------------------------

def _policy_rec(uid, best_fit, rmodel, model="gemini-decision-2", include_rmodel=True, shape=None):
    rec = {
        "k": f"k-{uid}",
        "variant": "ctx",
        "model": model,
        "uuid": uid,
        "src": "wide",
        "cat": C.catalog_hash(CATALOG),
        "shelf": ["a", "b"],
        "ans": {
            "which": {"type": "choice", "confidence": 0.9, "probabilities": {"a": 0.8, "b": 0.2}},
            "fits::0": {"type": "noul", "noul": best_fit},
            "fits::1": {"type": "noul", "noul": 0.01},
        },
    }
    if shape is not None:
        rec["qs"] = shape
    if include_rmodel:
        rec["rmodel"] = rmodel
    return rec


@pytest.mark.parametrize("rmodel", [
    "gemini-decision-2",
    "google/gemini-decision-2",
    "ocg/gemini-decision-2",
    "google/gemini-decision-2-20261201",
])
def test_policy_uses_010_floor_for_decision_2(cal, capsys, rmodel):
    shape = C.question_shape(cal)
    C.CACHE.write_text(json.dumps(_policy_rec("u1", 0.15, rmodel, shape=shape)) + "\n")
    assert C.cmd_policy(_args(model="gemini-decision-2")) == 0
    out = capsys.readouterr().out
    assert "fits floor 0.10" in out and "false NO 0/1" in out

    C.CACHE.write_text(json.dumps(_policy_rec("u1", 0.05, rmodel, shape=shape)) + "\n")
    assert C.cmd_policy(_args(model="gemini-decision-2")) == 0
    out = capsys.readouterr().out
    assert "fits floor 0.10" in out and "false NO 1/1" in out


@pytest.mark.parametrize("rmodel", [
    "gemini-decision-1",
    "ocg/gemini-decision-1",
    "jev-1.14",
    "jev-1.16.0",
    "some-new-model",
    None,
])
def test_policy_uses_030_floor_for_other_models(cal, capsys, rmodel):
    shape = C.question_shape(cal)
    C.CACHE.write_text(json.dumps(_policy_rec("u1", 0.15, rmodel, model="gemini-decision-2", shape=shape)) + "\n")
    assert C.cmd_policy(_args(model="gemini-decision-2")) == 0
    out = capsys.readouterr().out
    assert "fits floor 0.30" in out and "false NO 1/1" in out


def test_policy_reports_mixed_floors_and_missing_rmodel(cal, monkeypatch, capsys):
    row2 = {**ROW, "uuid": "u2"}
    monkeypatch.setattr(C, "pick", lambda enf, corpus, n, seed: ([ROW, row2], []))
    shape = C.question_shape(cal)
    r1 = _policy_rec("u1", 0.15, "gemini-decision-2", shape=shape)
    r2 = _policy_rec("u2", 0.15, None, include_rmodel=False, shape=shape)
    C.CACHE.write_text(json.dumps(r1) + "\n" + json.dumps(r2) + "\n")
    assert C.cmd_policy(_args(model="gemini-decision-2")) == 0
    out = capsys.readouterr().out
    assert "fits floor 0.10, 0.30" in out and "false NO 1/2" in out


@pytest.mark.parametrize("rmodel,best_fit,expected", [
    ("gemini-decision-2", 0.15, "offer"),
    ("google/gemini-decision-2-20261201", 0.15, "offer"),
    ("gemini-decision-2", 0.05, "skip"),
    ("gemini-decision-1", 0.15, "skip"),
    ("jev-1.14", 0.15, "skip"),
    ("jev-1.16.0", 0.15, "skip"),
    ("some-new-model", 0.15, "skip"),
    (None, 0.15, "skip"),
])
def test_decide_rec_follows_response_rmodel(cal, rmodel, best_fit, expected):
    rec = _policy_rec("u1", best_fit, rmodel, model="gemini-decision-2")
    verdict, _names = C.decide_rec(cal, rec, dict(CATALOG))
    assert verdict == expected


def test_decide_rec_ignores_config_model_when_rmodel_missing(cal):
    rec = _policy_rec("u1", 0.15, None, model="gemini-decision-2", include_rmodel=False)
    verdict, _names = C.decide_rec(cal, rec, dict(CATALOG))
    assert verdict == "skip"


def test_gate_call_and_call_preserve_contract_and_return_rmodel(cal, monkeypatch):
    monkeypatch.setattr(C.jev_client, "ask", lambda *a, **k: (
        {"which": {}}, {"ms": 12, "model": ["google/gemini-decision-2-20261201"],
                        "per_key_model": {"which": "google/gemini-decision-2-20261201",
                                          "fits::0": "google/gemini-decision-2-20261201"}}))
    ans, ms, err, rmodel = C.gate_call({"timeout": 1.0}, {}, {})
    assert (ans, ms, err, rmodel) == ({"which": {}}, 12, None, "google/gemini-decision-2-20261201")

    monkeypatch.setattr(C.jev_client, "ask", lambda *a, **k: (
        {"which": {}}, {"ms": 12, "model": ["gemini-decision-2", "jev-1.14"],
                        "per_key_model": {"which": "gemini-decision-2", "fits::0": "jev-1.14"}}))
    assert C.gate_call({"timeout": 1.0}, {}, {})[3] is None

    monkeypatch.setattr(cal, "_post_json", lambda *a, **k: {"answers": {"ok": 1}, "model": "google/gemini-decision-2-20261201"})
    monkeypatch.setenv("TYPESAFE_API_KEY", "dummy")
    tier = {"ep": "ts", "model": "gemini-decision-2", "url": cal.JEV_URL, "timeout": 1.0}
    res4 = C.call(cal, tier, {}, {}, 1.0)
    assert len(res4) == 4 and res4[0] == {"ok": 1} and res4[3] is None


def test_cmd_replay_records_response_rmodel(cal, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "dummy")
    monkeypatch.setattr(cal, "_post_json", lambda *a, **k: {
        "answers": {"which": {"probabilities": {"a": 1.0}}, "fits::0": {"noul": 0.15}},
        "model": "google/gemini-decision-2-20261201",
    })
    monkeypatch.setattr(C, "shelf", lambda enf, prompt: [("a", "first skill")])
    args = _args(model="gemini-decision-2", shelf="mpnet", variants=["ctx"])
    assert C.cmd_replay(args) == 0
    rec = json.loads(C.CACHE.read_text().splitlines()[0])
    assert rec["rmodel"] == "google/gemini-decision-2-20261201"

    # jevd path records the answering model returned by _jev_call
    monkeypatch.setattr(C, "tier_for", lambda enf, a: {"ep": "jevd", "name": "gemini-decision",
                                                        "model": "gemini-decision-2", "timeout": 1.0})
    monkeypatch.setattr(cal, "_jev_key", lambda tier: True)
    monkeypatch.setattr(cal, "_jev_call", lambda *a, **k: (
        {"which": {"probabilities": {"a": 1.0}}, "fits::0": {"noul": 0.15}},
        "jevd", "ocg/gemini-decision-2-20261215"))
    C.CACHE.write_text("")
    assert C.cmd_replay(args) == 0
    rec = json.loads(C.CACHE.read_text().splitlines()[0])
    assert rec["rmodel"] == "ocg/gemini-decision-2-20261215"
