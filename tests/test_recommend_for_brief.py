"""Tests for scripts/recommend_for_brief.py: deterministic JSON helper for owner-lens --mode compile-brief."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "recommend_for_brief.py"


def _write_skill(root: Path, name: str, desc: str) -> None:
    sdir = root / name
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n{desc}\n", encoding="utf-8")


def _setup_env_fixture(tmp_path: Path) -> tuple[dict[str, str], Path]:
    home = tmp_path / "home"
    skills = home / ".claude" / "skills"
    ondemand = home / ".claude" / "skills-ondemand"
    _write_skill(skills, "tdd", "Test-driven development red-green-refactor workflow")
    _write_skill(skills, "verification-before-completion", "Run verification checks and confirm output before completion")
    _write_skill(skills, "ak-cook", "Implement features, plans and fixes with structured checks")
    _write_skill(skills, "mnemosyne-ops", "Recall and store semantic memory in mnemosyne")
    _write_skill(skills, "writing-for-agents", "Write clear positive agent instructions and skills")
    _write_skill(skills, "blocked-skill", "Blocked skill that must never appear in recommendations")
    _write_skill(ondemand, "ondemand-audit", "Offloaded audit checklist for deep verification")

    sc_dir = home / ".claude" / "skill-concierge"
    sc_dir.mkdir(parents=True, exist_ok=True)
    (sc_dir / "blocklist.json").write_text(json.dumps({"blocked": ["blocked-skill"]}), encoding="utf-8")
    (sc_dir / "catalog-roots.json").write_text(json.dumps({"ondemand": str(ondemand)}), encoding="utf-8")

    bots_dir = home / ".orca" / "bots"
    cos = bots_dir / "chief-of-staff" / ".orca"
    cos.mkdir(parents=True)
    (cos / "bot-profiles.json").write_text(
        json.dumps({
            "schema_version": 1,
            "core_floor": {"mcps": ["skill-search"], "skills": ["verification-before-completion"]},
            "profiles": {"dev": {"extra_mcps": [], "extra_skills": ["ak-cook", "tdd"]}},
            "bots": {
                "r-d": {"runtime": "antigravity", "profile": "dev", "managed": True, "extra_skills": ["mnemosyne-ops"]},
                "butler": {"runtime": "pi", "profile": "domain", "managed": True, "extra_skills": ["writing-for-agents"]},
            },
        }),
        encoding="utf-8",
    )
    (bots_dir / "r-d").mkdir(parents=True)
    (bots_dir / "r-d" / "bot.json").write_text(json.dumps({"name": "r-d", "agent": "antigravity"}), encoding="utf-8")
    (bots_dir / "butler").mkdir(parents=True)
    (bots_dir / "butler" / "bot.json").write_text(json.dumps({"name": "butler", "agent": "pi"}), encoding="utf-8")

    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("SKILL_", "HERMES_", "OMP", "CODEX", "ZCODE", "DSH", "CLINE"))
    }
    env.update(
        HOME=str(home),
        SKILL_EMBED_MODEL="embeddinggemma-2:270m",
        SKILL_VECTOR_SIZE="768",
        SKILL_CONCIERGE_CATALOG_ROOTS=str(sc_dir / "catalog-roots.json"),
        SKILL_ONDEMAND_DIR=str(ondemand),
        SKILL_ORCA_BOTS_DIR=str(bots_dir),
        SKILL_ORCA_BOT_PROFILES=str(cos / "bot-profiles.json"),
        SKILL_BLOCKLIST_PATH=str(sc_dir / "blocklist.json"),
        SKILL_CODEX_ROOTS="0",
        SKILL_COMMANDCODE_ROOTS="0",
        SKILL_OMP_ROOTS="0",
        SKILL_ZCODE_ROOTS="0",
        SKILL_DSH_ROOTS="0",
        SKILL_CLINE_ROOTS="0",
        SKILL_OPENCODE_ROOTS="0",
        SKILL_HERMES_ROOTS="0",
        SKILL_SYNCED_ROOTS="0",
    )
    return env, home


def test_recommend_for_brief_offline_deterministic_json_and_role_ranking(tmp_path):
    env, _home = _setup_env_fixture(tmp_path)
    cmd = [
        sys.executable, str(SCRIPT),
        "--goal", "Implement memory sync with tdd verification checks",
        "--bot", "r-d",
        "--top-k", "4",
        "--offline",
    ]
    r1 = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
    r2 = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
    assert r1.returncode == 0, r1.stderr + r1.stdout
    assert r1.stdout == r2.stdout

    data = json.loads(r1.stdout)
    assert data["ok"] is True
    assert data["bot"] == "r-d"
    assert data["bot_profile"] == "dev"
    assert data["bot_runtime"] == "antigravity"
    assert data["embed_model"] == "embeddinggemma-2:270m"
    assert data["option_b_compliant"] is True
    assert data["backend"] == "lexical-fallback"
    assert len(data["recommended_skills"]) <= 4
    assert "blocked-skill" not in data["recommended_skills"]
    assert "mnemosyne-ops" in data["recommended_skills"]
    assert data["compile_brief_args"] == [
        arg for s in data["recommended_skills"] for arg in ("--skills", s)
    ]


def test_recommend_for_brief_include_external_surfaces_ondemand(tmp_path):
    env, _home = _setup_env_fixture(tmp_path)
    res = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--goal", "offloaded audit checklist deep verification",
            "--bot", "r-d",
            "--top-k", "5",
            "--include-external",
            "--offline",
        ],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    data = json.loads(res.stdout)
    names = [row["name"] for row in data["results"]]
    assert "ondemand:ondemand-audit" in names


def test_recommend_for_brief_rejects_non_option_b_model(tmp_path):
    env, _home = _setup_env_fixture(tmp_path)
    env["SKILL_EMBED_MODEL"] = "BAAI/bge-m3"
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "--goal", "test option b enforcement", "--offline"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res.returncode != 0
    data = json.loads(res.stdout)
    assert data["ok"] is False
    assert data["option_b_compliant"] is False


def test_recommend_for_brief_semantic_mode_uses_mock_http_servers(tmp_path):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    env, _home = _setup_env_fixture(tmp_path)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/embed":
                assert body["text"] == "sync memory and run checks"
                resp = {"vector": [0.1] * 768}
            else:
                resp = {
                    "result": {
                        "groups": [
                            {"id": "generic", "hits": [{"score": 0.72, "payload": {"name": "generic", "description": "d", "scope": "personal", "tier": "installed"}}]},
                            {"id": "mnemosyne-ops", "hits": [{"score": 0.70, "payload": {"name": "mnemosyne-ops", "description": "m", "scope": "personal", "tier": "installed"}}]},
                        ]
                    }
                }
            raw = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, fmt, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        res = subprocess.run(
            [
                sys.executable, str(SCRIPT),
                "--goal", "sync memory and run checks",
                "--bot", "r-d",
                "--top-k", "2",
                "--qdrant-url", f"http://127.0.0.1:{port}",
                "--embed-port", str(port),
            ],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert res.returncode == 0, res.stderr + res.stdout
        data = json.loads(res.stdout)
        assert data["backend"] == "semantic"
        assert data["recommended_skills"] == ["mnemosyne-ops", "generic"]
    finally:
        srv.shutdown()
        srv.server_close()
