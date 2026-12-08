---
title: "Reindex compares stored payloads directly, and prunes only scopes nobody can own again"
author: Thinh
date: 2026-12-08
branch: thinhkhuat/bristlemouth
cost: { minutes: 13, tokens: 36365 }
id: l-e9d45e3f
scope: repo
status: active
src: agent
touches:
  - plans/reports/hardening-261208-0650-search-reindex-health-audit.md
  - vendor/skill-search/skill_search/server.py
  - vendor/skill-search/skill_search/skills_discovery.py
  - vendor/skill-search/tests/test_incremental_reindex.py
---

## Decided
An incremental reindex now rewrites a point when its stored payload differs from the one discovery wants, and it prunes two kinds of scope that no session can see any more: a catalog alias the config no longer names, and a project whose root folder does not exist.

## Tried and ruled out
- Folding the description or the path into the point's `content_hash`. It would have fixed the drift, but every stored hash changes at once, so the first reindex after release re-embeds the whole index (about 45k points through a remote embedder). Comparing a digest of the stored payload needs no migration: a write-free dry run on the live index rewrote 376 points and skipped 12,430.
- Changing `_prunable` itself to treat a missing project root as prunable. An existing test stands a made-up path in for a live foreign project, so it would have had to change. The orphan rule lives in its own function and is added to the scope set instead.
- Pruning a harness scope whose flag is off (codex-*, omp-*, ...). Two sessions with different flags would delete and re-embed each other's points in turn. The comments that promise this prune are wrong; the behaviour stays.
- Pruning a catalog whose folder is missing while the config still names it, or while the config cannot be parsed. That is a moved clone or a half-edited file, not a decision, and pruning would cost a re-embed of the whole catalogue.

## Watch out
"Not there" and "not allowed to look" are different answers. A sandboxed reindex gets a permission error for another project's folder; only a definite missing-path error may count as gone, or a live session's points get deleted.

Blocked skills still take result slots in `search_skills`. A consult test pins the same order of operations, so that is a design decision left for the owner, not a defect to reverse quietly.

In the code:
- `vendor/skill-search/skill_search/server.py`: `_payload_digest`, `_existing_points`, `_point_changed`, `build_index`
- `vendor/skill-search/skill_search/skills_discovery.py`: `orphaned_scopes`, `_configured_catalog_aliases`
- `vendor/skill-search/tests/test_incremental_reindex.py`
