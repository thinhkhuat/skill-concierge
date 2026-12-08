---
title: "A reindex deletes another session's points only on proof, and the proof for a project is a mounted volume"
author: Thinh
date: 2026-12-08
branch: thinhkhuat/bristlemouth
cost: { minutes: 1, tokens: 4328 }
id: l-e6f6d8e7
scope: repo
status: active
replaces: l-e9d45e3f
src: agent
touches:
  - vendor/skill-search/skill_search/skills_discovery.py
  - vendor/skill-search/skill_search/server.py
  - vendor/skill-search/tests/test_incremental_reindex.py
  - docs/caveats.md
---

## Decided
A reindex prunes a scope nobody can own again only on proof, never because something could not be found. A project scope is pruned when its root is missing from a volume that is mounted; the mount point is recorded at index time, because the filesystem cannot tell a deleted folder from one on an ejected drive after the fact. A catalog scope is pruned when a config that can be read no longer names the alias; an absent config removes nothing.

## Tried and ruled out
- Calling a project deleted when `os.stat` says the root does not exist. A blind review caught it: a project on an unmounted volume gives the same answer, so any reindex while the drive was away deleted a live session's points.
- Deciding from the present filesystem alone, by walking up to the nearest folder that still exists. A removed worktree and an ejected drive leave exactly the same picture (a missing chain under a folder that exists), and an unmounted drive either takes its mount point with it or leaves an empty folder. No check on what is left can separate the two, so something has to be written down while the root is still there.
- Recording the device number instead of the mount point. Device numbers are handed out again at every mount and can change across a reboot, so a project deleted after a reboot would never be pruned and a reused number could match the wrong disk.
- Treating an absent `catalog-roots.json` as "no catalogs configured". The test suite itself pins the config to a path that does not exist, and a config on a drive that is away looks the same. On the live index that reading would have deleted every catalog point.

## Watch out
The volume is asked before and after the look at the root. A drive still mounting at login answers "no such folder" and then "mounted"; a drive being ejected answers in the other order. Each check alone lets one of those through, and each has a test that fails when it is removed.

Points indexed before the record existed have no entry and are never pruned by a plain reindex (119 points of one deleted project on the live index). A full rebuild drops them. The record names a mount point, not a disk, so a different disk mounted at the same place is taken for the original.

In the code:
- `vendor/skill-search/skill_search/skills_discovery.py`: `orphaned_scopes`, `volume_of`, `project_volume`, `_configured_catalog_aliases`
- `vendor/skill-search/skill_search/server.py`: `PROJECT_VOLUMES_PATH`, `_read_project_volumes`, `_record_project_volumes`, `build_index`
- `vendor/skill-search/tests/test_incremental_reindex.py`, `docs/caveats.md` §38
