"""doctor.py's "Retrieval health" row when `skill-search --health` dies instead of reporting.

The row's detail is the only thing the operator reads, and it is cut to 200 characters. A
Python traceback puts the cause on its LAST line, so cutting from the front printed the
traceback header and a file path, and dropped the exception that says what is wrong.
"""
import importlib.util
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

TRACEBACK = (
    "Traceback (most recent call last):\n"
    '  File "/Users/someone/.claude/skill-concierge/venv/bin/skill-search", line 8, in <module>\n'
    "    sys.exit(main())\n"
    '  File "/Users/someone/.claude/skill-concierge/venv/lib/python3.12/site-packages/skill_search/'
    'server.py", line 1792, in main\n'
    "    report = _health()\n"
    "RuntimeError: vector store at http://127.0.0.1:6333 is not answering\n"
)


@pytest.fixture()
def dr():
    spec = importlib.util.spec_from_file_location("doctor_health_crash_t", ROOT / "scripts" / "doctor.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_crashed_health_run_names_the_exception_not_the_traceback_header(dr, tmp_path, monkeypatch):
    engine = tmp_path / "skill-search"
    engine.write_text("")
    monkeypatch.setattr(dr, "SS_BIN", engine)
    monkeypatch.setattr(dr, "_health_run",
                        lambda: types.SimpleNamespace(stdout="", stderr=TRACEBACK, returncode=1))

    row = dr.check_engine_health()

    assert row["status"] == dr.FAIL
    assert "RuntimeError: vector store at http://127.0.0.1:6333 is not answering" in row["detail"]


def test_a_silent_unparseable_health_run_still_says_so(dr, tmp_path, monkeypatch):
    engine = tmp_path / "skill-search"
    engine.write_text("")
    monkeypatch.setattr(dr, "SS_BIN", engine)
    monkeypatch.setattr(dr, "_health_run",
                        lambda: types.SimpleNamespace(stdout="not json", stderr="", returncode=1))

    row = dr.check_engine_health()

    assert row["status"] == dr.FAIL
    assert row["detail"] == "could not parse --health output"
