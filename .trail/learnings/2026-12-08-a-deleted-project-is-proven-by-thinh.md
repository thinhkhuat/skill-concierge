---
title: "A deleted project is proven by its own volume being mounted, told apart by creation time or filesystem UUID, and deletes run before the embedder is asked"
author: Thinh
date: 2026-12-08
branch: thinhkhuat/bristlemouth
cost: { minutes: 1, tokens: 3486 }
id: l-5e5bce69
scope: repo
status: active
replaces: l-e6f6d8e7
src: agent
touches:
  - vendor/skill-search/skill_search/skills_discovery.py
  - vendor/skill-search/skill_search/server.py
  - vendor/skill-search/tests/test_incremental_reindex.py
  - docs/caveats.md
---

## Decided
The proof that a project was deleted is its root missing from its own volume, mounted where it was. Each build records the mount point and an identity of the volume: the creation time of the volume's root folder plus the volume's size where the OS reports one, else the filesystem UUID that udev links to the device. A volume with no identity gets no record and is never pruned. The delete phase of a reindex now runs before anything asks the embedder, and a full rebuild asks the embedder before it drops the collection.

## Tried and ruled out
- Recording only the mount point. A second review mounted another disk image at the same mount point and the away project's points were deleted.
- The device number as identity. Measured: two disk images mounted in turn at one mount point on macOS both got `st_dev` 16777241, and two Linux servers both report 2049 for `/`. The kernel hands the number to whichever disk is mounted next.
- `statvfs` `f_fsid`. On macOS it equals the device number, and on Linux some filesystems derive it from the device too, with nothing to say which.
- Creation time alone on FAT and exFAT. macOS reports 0.0 for both, so those volumes get no identity instead of a shared one.
- Trusting "delete first" because the delete sat above the embed loop. The dimension guard and the embed identity above it both probe the embedder in a process that has not cached the vector size. The existing test passed only because the suite pins that size.

## Watch out
A test suite that pins a value the production process has to fetch hides every failure in the fetch. To test an outage as a fresh process meets it, unpin `SKILL_VECTOR_SIZE` and clear `server._vsize` and `server._embed_identity`.

A dimension mismatch on a plain reindex now raises after the deletes, not before them.

In the code:
- `vendor/skill-search/skill_search/skills_discovery.py`: `volume_identity`, `volume_record`, `_recorded_volume_is_mounted`, `orphaned_scopes`
- `vendor/skill-search/skill_search/server.py`: `build_index` (phase 1 and phase 2), `_read_project_volumes`
- `vendor/skill-search/tests/test_incremental_reindex.py` (`_embedder_down`, the `volume` fixture), `docs/caveats.md` §38
