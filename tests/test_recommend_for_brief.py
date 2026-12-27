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


def test_recommend_for_brief_excludes_foreign_roots_by_default_offline(tmp_path):
    env, home = _setup_env_fixture(tmp_path)
    bots_dir = home / ".orca" / "bots"
    rd_dir = bots_dir / "r-d"

    _write_skill(home / ".cline" / "data" / "settings" / "skills", "memory-config", "Cline foreign memory config skill")
    _write_skill(home / ".omp" / "agent" / "managed-skills", "pytest-harness-isolation", "OMP managed pytest harness isolation skill")
    _write_skill(home / ".hermes" / "skills" / "devops", "hermes-only", "Hermes foreign memory config devops skill")
    _write_skill(home / ".codex" / "skills", "codex-only", "Codex foreign memory config skill")
    _write_skill(home / ".config" / "opencode" / "skill-concierge-skills", "opencode-only", "OpenCode foreign memory config skill")
    _write_skill(home / ".zcode" / "skills", "zcode-only", "ZCode foreign memory config skill")
    _write_skill(rd_dir / ".opencode" / "skills", "proj-opencode-only", "Project OpenCode foreign memory config skill")
    # Native Orca bot `.agents/skills` shelf (mislabeled `zcode-project:` by skills_discovery when ZCODE_ROOTS=1)
    _write_skill(rd_dir / ".agents" / "skills", "rules-check-drift", "Native Orca bot drift check memory config skill")
    # Name collision: foreign root appears earlier than `<cwd>/.claude/skills` in SKILL_DIRS.
    _write_skill(home / ".cline" / "data" / "settings" / "skills", "shared-check", "Foreign duplicate memory config check")
    _write_skill(rd_dir / ".claude" / "skills", "shared-check", "Native project memory config check")

    (home / ".hermes" / "config.yaml").write_text("plugins:\n  enabled: []\n", encoding="utf-8")
    (home / ".zcode" / "cli" / "plugins").mkdir(parents=True, exist_ok=True)
    (home / ".zcode" / "cli" / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": []}), encoding="utf-8")
    (home / ".zcode" / "cli" / "config.json").write_text(json.dumps({"plugins": {}}), encoding="utf-8")
    (home / ".claude" / "plugins").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {}}), encoding="utf-8")
    (home / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {}}), encoding="utf-8")
    (home / ".claude.json").write_text(json.dumps({"projects": {}}), encoding="utf-8")

    env.update(
        XDG_CONFIG_HOME=str(home / ".config"),
        SKILL_HERMES_HOME=str(home / ".hermes"),
        SKILL_HERMES_CONFIG=str(home / ".hermes" / "config.yaml"),
        SKILL_OPENCODE_HOME=str(home / ".config" / "opencode"),
        SKILL_ZCODE_INSTALLED_PLUGINS=str(home / ".zcode" / "cli" / "plugins" / "installed_plugins.json"),
        SKILL_ZCODE_CONFIG=str(home / ".zcode" / "cli" / "config.json"),
        SKILL_INSTALLED_PLUGINS=str(home / ".claude" / "plugins" / "installed_plugins.json"),
        SKILL_CLAUDE_SETTINGS=str(home / ".claude" / "settings.json"),
        SKILL_CLAUDE_PROJECTS_FILE=str(home / ".claude.json"),
        SKILL_CODEX_ROOTS="1",
        SKILL_OMP_ROOTS="1",
        SKILL_ZCODE_ROOTS="1",
        SKILL_CLINE_ROOTS="1",
        SKILL_OPENCODE_ROOTS="1",
        SKILL_HERMES_ROOTS="1",
    )

    default_res = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--goal", "memory config pytest harness isolation shared check drift",
            "--bot", "r-d",
            "--top-k", "10",
            "--offline",
        ],
        cwd=str(rd_dir), env=env, capture_output=True, text=True, timeout=30,
    )
    assert default_res.returncode == 0, default_res.stderr + default_res.stdout
    default_data = json.loads(default_res.stdout)
    by_name = {row["name"]: row for row in default_data["results"]}
    for bad in (
        "memory-config",
        "pytest-harness-isolation",
        "hermes-only",
        "codex-only",
        "opencode-only",
        "zcode-only",
        "proj-opencode-only",
    ):
        assert bad not in by_name
    assert "rules-check-drift" in by_name
    assert by_name["shared-check"]["scope"] == f"project:{rd_dir / '.claude' / 'skills'}"
    assert ".cline" not in by_name["shared-check"]["path"]
    assert default_data["include_foreign"] is False

    foreign_res = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--goal", "memory config pytest harness isolation shared check drift",
            "--bot", "r-d",
            "--top-k", "15",
            "--include-foreign",
            "--offline",
        ],
        cwd=str(rd_dir), env=env, capture_output=True, text=True, timeout=30,
    )
    assert foreign_res.returncode == 0, foreign_res.stderr + foreign_res.stdout
    foreign_data = json.loads(foreign_res.stdout)
    assert foreign_data["include_foreign"] is True
    f_by_name = {row["name"]: row for row in foreign_data["results"]}
    assert "memory-config" in f_by_name
    assert "pytest-harness-isolation" in f_by_name
    # Native copy still wins name collision even in --include-foreign mode.
    assert f_by_name["shared-check"]["scope"] == f"project:{rd_dir / '.claude' / 'skills'}"
    assert ".cline" not in f_by_name["shared-check"]["path"]


def test_recommend_for_brief_semantic_filters_foreign_and_sends_qdrant_filter(tmp_path):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    env, _home = _setup_env_fixture(tmp_path)
    captured_payloads: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/embed":
                resp = {"vector": [0.1] * 768}
            else:
                captured_payloads.append(body)
                resp = {
                    "result": {
                        "groups": [
                            {"id": "memory-config", "hits": [{"score": 0.96, "payload": {"name": "memory-config", "description": "c", "scope": "cline-personal", "tier": "installed", "path": "/Users/u/.cline/data/settings/skills/memory-config/SKILL.md"}}]},
                            {"id": "pytest-harness-isolation", "hits": [{"score": 0.94, "payload": {"name": "pytest-harness-isolation", "description": "o", "scope": "omp-managed", "tier": "installed", "path": "/Users/u/.omp/agent/managed-skills/pytest-harness-isolation/SKILL.md"}}]},
                            {"id": "dup-skill", "hits": [{"score": 0.93, "payload": {"name": "dup-skill", "description": "f", "scope": "cline-personal", "tier": "installed", "path": "/Users/u/.cline/data/settings/skills/dup-skill/SKILL.md"}}]},
                            {"id": "dup-skill", "hits": [{"score": 0.71, "payload": {"name": "dup-skill", "description": "n", "scope": "personal", "tier": "installed", "path": "/Users/u/.claude/skills/dup-skill/SKILL.md"}}]},
                            {"id": "proj-opencode", "hits": [{"score": 0.90, "payload": {"name": "proj-opencode", "description": "op", "scope": "opencode-project:/repo/.opencode/skills", "tier": "installed", "path": ""}}]},
                            {"id": "proj-zcode", "hits": [{"score": 0.89, "payload": {"name": "proj-zcode", "description": "zc", "scope": "zcode-project:/repo/.zcode/skills", "tier": "installed", "path": ""}}]},
                            {"id": "sneaky-opencode", "hits": [{"score": 0.88, "payload": {"name": "sneaky-opencode", "description": "sn", "scope": "personal", "tier": "installed", "path": "/Users/u/.config/opencode/skill-concierge-skills/sneaky-opencode/SKILL.md"}}]},
                            {"id": "rules-check-drift", "hits": [{"score": 0.74, "payload": {"name": "rules-check-drift", "description": "rd", "scope": "zcode-project:/Users/u/.orca/bots/r-d/.agents/skills", "tier": "installed", "path": ""}}]},
                            {"id": "mnemosyne-ops", "hits": [{"score": 0.70, "payload": {"name": "mnemosyne-ops", "description": "m", "scope": "personal", "tier": "installed", "path": "/Users/u/.claude/skills/mnemosyne-ops/SKILL.md"}}]},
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
        res_default = subprocess.run(
            [
                sys.executable, str(SCRIPT),
                "--goal", "audit memory config and drift",
                "--bot", "r-d",
                "--top-k", "5",
                "--qdrant-url", f"http://127.0.0.1:{port}",
                "--embed-port", str(port),
            ],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert res_default.returncode == 0, res_default.stderr + res_default.stdout
        d_def = json.loads(res_default.stdout)
        def_by_name = {r["name"]: r for r in d_def["results"]}
        assert set(def_by_name) == {"mnemosyne-ops", "rules-check-drift", "dup-skill"}
        assert def_by_name["dup-skill"]["scope"] == "personal"
        assert def_by_name["dup-skill"]["path"] == "/Users/u/.claude/skills/dup-skill/SKILL.md"
        assert d_def["include_foreign"] is False
        assert captured_payloads[0]["limit"] == max(40, 5 * 8)
        must_not = captured_payloads[0]["filter"]["must_not"]
        assert {"key": "tier", "match": {"value": "external"}} in must_not
        scope_clauses = [c for c in must_not if c.get("key") == "scope"]
        assert len(scope_clauses) == 1
        excluded = set(scope_clauses[0]["match"]["any"])
        assert {"cline-personal", "omp-managed", "hermes-personal", "codex-plugin", "opencode-personal", "zcode-personal", "zcode-plugin", "dsh-personal", "commandcode-personal"} <= excluded

        res_foreign = subprocess.run(
            [
                sys.executable, str(SCRIPT),
                "--goal", "audit memory config and drift",
                "--bot", "r-d",
                "--top-k", "10",
                "--include-foreign",
                "--qdrant-url", f"http://127.0.0.1:{port}",
                "--embed-port", str(port),
            ],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert res_foreign.returncode == 0, res_foreign.stderr + res_foreign.stdout
        d_for = json.loads(res_foreign.stdout)
        assert d_for["include_foreign"] is True
        must_not_for = captured_payloads[1]["filter"]["must_not"]
        assert all(c.get("key") != "scope" for c in must_not_for)
        for_by_name = {r["name"]: r for r in d_for["results"]}
        assert "pytest-harness-isolation" in for_by_name
        assert for_by_name["dup-skill"]["scope"] == "personal"
    finally:
        srv.shutdown()
        srv.server_close()


def test_recommend_for_brief_gives_no_path_for_a_live_pstack_orca_row(tmp_path):
    """A path would let a bot read the upstream file without the fleet banner get_skill adds."""
    env, home = _setup_env_fixture(tmp_path)
    root = tmp_path / "snapshot"
    playbooks = root / "skills" / "poteto-mode" / "playbooks"
    playbooks.mkdir(parents=True)
    (playbooks / "hillclimb.md").write_text(
        "### Hillclimb\n\nImprove one measurable metric by iterating.\n", encoding="utf-8")
    resolver = home / ".local" / "bin" / "pstack-orca-root"
    resolver.parent.mkdir(parents=True)
    resolver.write_text(f"#!/bin/sh\nprintf '%s\\n' '{root}'\n", encoding="utf-8")
    resolver.chmod(0o755)
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "--goal", "hillclimb improve one measurable metric",
         "--bot", "r-d", "--top-k", "5", "--include-external", "--offline"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    rows = {row["name"]: row for row in json.loads(res.stdout)["results"]}
    assert rows["pstack-orca:hillclimb"]["path"] == ""
    assert all(row["path"] for name, row in rows.items() if not name.startswith("pstack-orca:"))


def test_recommend_for_brief_live_index_gives_no_path_for_a_pstack_orca_row(tmp_path):
    """Same rule as the offline test above, on the branch that reads rows from the live index."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    env, _home = _setup_env_fixture(tmp_path)
    indexed = [
        ("pstack-orca:hillclimb", "catalog:pstack-orca", "external", "/snapshot/playbooks/hillclimb.md"),
        ("mnemosyne-ops", "personal", "installed", "/home/u/.claude/skills/mnemosyne-ops/SKILL.md"),
    ]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path == "/embed":
                resp = {"vector": [0.1] * 768}
            else:
                resp = {"result": {"groups": [
                    {"id": name, "hits": [{"score": 0.8, "payload": {
                        "name": name, "description": "d", "scope": scope, "tier": tier, "path": path}}]}
                    for name, scope, tier, path in indexed]}}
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
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--goal", "hillclimb improve one measurable metric",
             "--bot", "r-d", "--top-k", "5", "--include-external",
             "--qdrant-url", f"http://127.0.0.1:{port}", "--embed-port", str(port)],
            env=env, capture_output=True, text=True, timeout=30,
        )
    finally:
        srv.shutdown()
        srv.server_close()
    assert res.returncode == 0, res.stderr + res.stdout
    data = json.loads(res.stdout)
    assert data["backend"] == "semantic"
    rows = {row["name"]: row for row in data["results"]}
    assert rows["pstack-orca:hillclimb"]["path"] == ""
    assert rows["mnemosyne-ops"]["path"] == "/home/u/.claude/skills/mnemosyne-ops/SKILL.md"
