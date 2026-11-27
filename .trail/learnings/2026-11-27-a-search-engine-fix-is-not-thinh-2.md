---
title: "A search engine fix is not live until a release, and its tests need the engine's own packages"
author: Thinh
date: 2026-11-27
branch: main
id: l-513ad360
scope: repo
status: active
replaces: l-a14db5e8
src: agent
touches:
  - vendor/skill-search/skill_search/server.py
  - bin/skill-search-mcp
---

## Decided
- `get_skill` returns the skill's folder and resolves a bare name to a catalogue skill, because a skill loaded by reading its body had no way to find its bundled scripts.
- The change was not copied by hand into the shared engine environment: installed harnesses run the engine built from the versioned plugin cache, so only the release order (bump, commit, install) delivers it, and a hand copy would drift from that cache.
## Tried and ruled out
- Running the suite with the shell's default `pytest`: it lacks `fastembed`, so hundreds of tests error on import and look like breakage. The engine venv's Python carries `fastembed`, `pytest` and `pyflakes` and runs the whole suite.
- Naming the new helper `_skill_text`: the server already has a function by that name used for indexing, and the new tests still passed while it was shadowed. Only `pyflakes` reported it.
## Watch out
- Two tests in `tests/test_engine_env.py` fail on any machine that has a live engine settings file; they pass with `SKILL_CONCIERGE_ENGINE_ENV=/nonexistent`. They are not caused by an uncommitted change.
In the code:
- vendor/skill-search/skill_search/server.py (`get_skill`, `_text_with_folder`)
- tests/test_get_skill_folder.py
- bin/skill-search-mcp (engine resync from the plugin cache)
