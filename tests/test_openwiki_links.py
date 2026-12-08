"""Every relative link under openwiki/ resolves on disk.

The commit guard (`scripts/openwiki_parity_guard.py`) denies a commit on a broken wiki
link, but only a harness that runs the hook ever asks it. A commit made any other way can
land a broken link, and from then on the guard denies every commit until someone repairs
it. This runs the guard's own link check in the suite, so the break shows before the commit.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_no_broken_relative_link_in_the_wiki():
    spec = importlib.util.spec_from_file_location(
        "openwiki_parity_guard_t", ROOT / "scripts" / "openwiki_parity_guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    assert (ROOT / "openwiki").is_dir()
    assert guard._broken_links(ROOT) == []
