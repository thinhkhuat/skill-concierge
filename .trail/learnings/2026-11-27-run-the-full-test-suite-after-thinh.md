---
title: "Run the full test suite after the version bump is committed, not between the bump and the commit"
author: Thinh
date: 2026-11-27
branch: main
id: l-6c937330
scope: repo
status: active
src: agent
touches:
  - ".claude-plugin/plugin.json"
  - adapters/lib/sync.sh
  - tests/test_codex_installer.py
---

## Decided
- During a release, commit the version bump first (still unpushed), then run the full suite on that committed tree.
- The reason: the installer tests run the real installers, and those refuse to install while the plugin manifest's version differs from the last commit's.
## Tried and ruled out
- Running the suite after the bump but before committing it: about twenty installer tests failed, which looks like the release broke the installers. All passed once the bump was committed, with no other change.
## Watch out
- The failure message that names the real cause is inside the test's assertion output, not in the short summary lines.
- If a failure remains after the commit, it is a real one.
In the code:
- adapters/lib/sync.sh (the check that compares the manifest with HEAD)
- tests/test_codex_installer.py, tests/test_installer_staging_cleanup.py
- AGENTS.md "Release order"
