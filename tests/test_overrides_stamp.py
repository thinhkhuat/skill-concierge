"""The overrides self-heal throttles on its own stamp, not the one releases up to 0.77.0 used.

Those releases' applier deletes `skillOverrides` entries it does not manage, and a session that
was already running keeps its old plugin path until it restarts. A future-dated
`.auto-overrides-stamp` stops every such copy for good; the current hook must run past it and
never touch it.
"""

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks" / "scripts"))
sys.path.insert(0, str(ROOT / "scripts"))
import auto_overrides as ao  # noqa: E402
import smoke  # noqa: E402

LEGACY = ".auto-overrides-stamp"


def test_the_future_dated_legacy_stamp_does_not_pause_this_release(tmp_path, monkeypatch):
    later = int(time.time()) + 10 * 365 * 86400
    legacy = tmp_path / LEGACY
    legacy.write_text("paused")
    os.utime(legacy, (later, later))
    applier = tmp_path / "apply-overrides.py"
    applier.write_text("")
    spawned = []
    monkeypatch.setattr(ao, "PY_BIN", Path(sys.executable))
    monkeypatch.setattr(ao, "APPLIER", applier)
    monkeypatch.setattr(ao, "LOGDIR", tmp_path)
    monkeypatch.setattr(ao, "STAMP", tmp_path / ao.STAMP.name)
    monkeypatch.setattr(ao, "LOGFILE", tmp_path / "auto-overrides.log")
    monkeypatch.setattr(ao.subprocess, "Popen", lambda *a, **k: spawned.append(a))

    assert ao.main() == 0
    assert spawned, "the legacy pause must not stop the current reconcile"
    assert legacy.stat().st_mtime == later and legacy.read_text() == "paused"


def test_smoke_throttles_both_the_current_and_the_legacy_hook(tmp_path, monkeypatch):
    """Smoke gives each harness an empty log folder: an old copy it runs must stay throttled too."""
    monkeypatch.setattr(smoke.tempfile, "tempdir", str(tmp_path))
    logs = smoke._workdir("claude") / "logs"
    assert ao.STAMP.name != LEGACY
    assert (logs / ao.STAMP.name).is_file()
    assert (logs / LEGACY).is_file()
