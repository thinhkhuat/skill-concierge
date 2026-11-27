---
title: "A release can install cleanly and still run the old copy, so check what each harness really loads"
author: Thinh
date: 2026-11-27
branch: main
id: l-d0476206
scope: repo
status: active
src: agent
touches:
  - adapters/install-all.sh
  - adapters/omp/install.sh
  - adapters/claude-code/install.sh
---

## Decided
- After a release, read each harness's live registry and links, not the installer's success line. An installer's exit status is not proof.
- Push soon after installing. Claude Code's marketplace for this plugin auto-updates from GitHub, so a locally installed but unpushed version is rolled back by the next session.
## Tried and ruled out
- Trusting the install-then-push order alone: Claude Code reported the new version, and about three minutes later was back on the previous one, because the remote still carried it.
- Re-running the OMP installer to refresh OMP: it said "already current" while OMP's package entry, the one that loads the extension, still linked to the previous version. Running OMP's own plugin upgrade command re-linked it.
## Watch out
- The OMP installer and doctor only look at the marketplace record, not the package link, so both stay green with the old extension loaded. This gap is not fixed yet.
- An OMP upgrade rewrites the activation lock; check that the plugin is still enabled afterwards.
In the code:
- adapters/omp/install.sh (`_current`)
- ~/.omp/plugins/node_modules/skill-concierge, ~/.omp/plugins/omp-plugins.lock.json
- ~/.claude/plugins/known_marketplaces.json (`autoUpdate`)
