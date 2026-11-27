"""`get_skill` is the only way to load an external-catalogue skill. It must say which folder the
skill lives in (bundled scripts and references are relative to it), and a skill moved into a
catalogue must still answer to its bare name.

Each case runs the engine in a subprocess with its own HOME: the discovery roots are fixed at
import time, and a test must never read the machine's skills or its live index."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "vendor" / "skill-search"

# `indexed` stands in for the index fast path: the payload carries only the SKILL.md path.
PROBE = """
import json, sys
from skill_search import server
names, indexed = json.loads(sys.argv[1]), json.loads(sys.argv[2])
if indexed:
    server._qdrant.retrieve = lambda coll, ids: [{"payload": {"path": indexed}}]
print(json.dumps([server.get_skill(n) for n in names]))
"""


def _skill(folder: Path, name: str, body: str = "Run `scripts/run.sh`.") -> Path:
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "run.sh").write_text("echo hi\n")
    md = folder / "SKILL.md"
    md.write_text(f"---\nname: {name}\ndescription: d\n---\n\n{body}\n")
    return md


def _get(home: Path, names, catalogs=("ondemand",), blocked=(), indexed=None):
    (home / ".claude" / "skill-concierge").mkdir(parents=True, exist_ok=True)
    roots = home / ".claude" / "skill-concierge" / "catalog-roots.json"
    roots.write_text(json.dumps({a: {"path": str(home / "catalog" / a)} for a in catalogs}))
    (roots.parent / "blocklist.json").write_text(json.dumps({"blocked": list(blocked)}))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SKILL_", "HERMES_"))}
    env.update(HOME=str(home), PYTHONPATH=str(ENGINE), SKILL_QDRANT_URL="http://127.0.0.1:9",
               SKILL_VECTOR_SIZE="384", SKILL_META_PATH=str(home / "meta.json"),
               SKILL_TRIGGERS=str(home / "none.json"), SKILL_CONCIERGE_CATALOG_ROOTS=str(roots))
    done = subprocess.run([sys.executable, "-c", PROBE, json.dumps(list(names)), json.dumps(indexed)],
                          env=env, capture_output=True, text=True, timeout=120, cwd=str(home))
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_text_names_the_folder_that_holds_the_bundled_files(tmp_path):
    folder = tmp_path / "catalog" / "ondemand" / "demo"
    _skill(folder, "demo")
    [text] = _get(tmp_path, ["ondemand:demo"])
    assert f"Skill folder: `{folder}`" in text
    assert text.startswith("---\nname: demo\n")          # frontmatter stays first
    assert text.index("Skill folder:") < text.index("Run `scripts/run.sh`.")


def test_the_index_fast_path_names_the_folder_too(tmp_path):
    folder = tmp_path / "elsewhere" / "demo"
    md = _skill(folder, "demo")
    [text] = _get(tmp_path, ["demo"], indexed=str(md))
    assert f"Skill folder: `{folder}`" in text


def test_a_moved_skill_answers_to_its_bare_name(tmp_path):
    _skill(tmp_path / "catalog" / "ondemand" / "demo", "demo", body="FROM CATALOGUE")
    [bare, slashed] = _get(tmp_path, ["demo", "/demo"])
    assert "FROM CATALOGUE" in bare and bare == slashed


def test_the_folder_name_works_when_it_differs_from_the_frontmatter_name(tmp_path):
    _skill(tmp_path / "catalog" / "ondemand" / "dir-name", "front-name", body="FOUND")
    [text] = _get(tmp_path, ["dir-name"])
    assert "FOUND" in text


def test_an_installed_skill_wins_the_bare_name(tmp_path):
    _skill(tmp_path / ".claude" / "skills" / "demo", "demo", body="INSTALLED")
    _skill(tmp_path / "catalog" / "ondemand" / "demo", "demo", body="FROM CATALOGUE")
    [text] = _get(tmp_path, ["demo"])
    assert "INSTALLED" in text and "FROM CATALOGUE" not in text


def test_a_bare_name_two_catalogues_share_lists_both(tmp_path):
    for alias in ("one", "two"):
        _skill(tmp_path / "catalog" / alias / "demo", "demo")
    [text] = _get(tmp_path, ["demo"], catalogs=("one", "two"))
    error = json.loads(text)["error"]
    assert "one:demo" in error and "two:demo" in error


def test_blocking_the_qualified_name_blocks_the_bare_request(tmp_path):
    _skill(tmp_path / "catalog" / "ondemand" / "demo", "demo", body="SECRET")
    [text] = _get(tmp_path, ["demo"], blocked=["ondemand:demo"])
    assert "SECRET" not in text and "blocklist" in json.loads(text)["error"]


def test_an_unknown_name_is_still_an_error(tmp_path):
    (tmp_path / "catalog" / "ondemand").mkdir(parents=True)
    [text] = _get(tmp_path, ["nope"])
    assert json.loads(text)["error"] == "skill 'nope' not found"
