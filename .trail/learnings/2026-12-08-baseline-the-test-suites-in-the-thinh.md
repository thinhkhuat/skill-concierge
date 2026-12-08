---
title: "Baseline the test suites in the operator's own shell and in a folder without spaces"
author: Thinh
date: 2026-12-08
branch: thinhkhuat/bristlemouth
cost: { minutes: 27, tokens: 423859 }
id: l-1736874f
scope: repo
status: active
src: agent
touches:
  - vendor/skill-search/tests/test_discovery.py
  - CHANGELOG.md
  - vendor/skill-search/VENDORED.md
  - vendor/skill-search/skill_search/server.py
  - vendor/skill-search/tests/test_store_errors.py
  - vendor/skill-search/tests/test_search_inputs.py
  - vendor/skill-search/tests/test_incremental_reindex.py
  - tests/conftest.py
  - tests/test_engine_env.py
  - vendor/skill-search/skill_search/skills_discovery.py
---

## Decided
Before changing the engine, run both suites (root `tests/` and `vendor/skill-search/tests/`) from the operator's own shell and read every failure as a finding. At 968bf48 the vendored suite failed 14 tests and the root suite 2, all because a test fixture read the live machine: the Hermes plugin shelf under `~/.hermes/plugins`, and `~/.claude/skill-concierge/engine-env.json`. Both seams are now pinned and each has a guard that fails on any machine.

## Tried and ruled out
- A second baseline in a scratch checkout under `~/Library/Application Support/...`: 12 extra failures in the JS adapter harness tests, because bun resolves the module path with `%20` for the space. Those are an artifact of the folder, not of the commit.
- Reading a suite that was still running while I edited engine files as a baseline. An edit made mid-run voids the run.

## Watch out
A guard that asserts "discovery finds nothing outside the temp root" only fails on a machine that has something in the unpinned place. Record what discovery ASKS for (the glob patterns) and assert on that, so the guard fails everywhere.

In the code:
- `vendor/skill-search/tests/conftest.py` `_isolate_harness_roots`, `tests/conftest.py`
- `vendor/skill-search/tests/test_discovery.py` `test_discovery_globs_nothing_outside_the_tmp_root`
- `tests/test_engine_env.py` `test_the_machine_local_engine_file_is_never_the_operators_own_under_tests`
