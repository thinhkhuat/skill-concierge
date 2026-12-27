---
title: A rule-fixing rewrite of third-party skill text must refuse the body when the sentence it fixes changes
author: Thinh
date: 2026-12-27
branch: thinhkhuat/no-fable-arena-override
cost: { minutes: 18, tokens: 340536 }
id: l-45e9fbd9
scope: repo
status: active
src: agent
touches:
  - README.md
  - vendor/skill-search/skill_search/pstack_orca.py
  - vendor/skill-search/tests/test_pstack_orca.py
  - CHANGELOG.md
  - docs/runtime-flags.md
  - vendor/skill-search/VENDORED.md
  - vendor/skill-search/skill_search/server.py
---

## Decided
Fleet rules are applied when third-party skill text is served: the one skill whose own wording breaks them is rewritten, and every body from that source carries a stronger banner. If a sentence the rewrite targets is gone, the body is refused instead of served. The plugin snapshot updates on its own, and a rewrite that silently stops matching brings the old default back.

## Tried and ruled out
- Refusing only when a banned word (Fable, a temp path) survived outside the rewrites. Two independent reviews showed that a reworded model default containing neither word was served untouched.

## Watch out
- Serve-time rewrites cannot enforce "no default may lead to Fable". Served bodies send readers to plugin files on disk that still default to it, and the plugin's own model resolver returns it when nothing is configured. Only the banner covers those; the real fix belongs in the plugin.
- The engine environment has no parallel-test plugin, so a serial-run `-n 0` flag fails there. Add the plugin to a scratch folder on the import path, not to the shared environment.

In the code:
- vendor/skill-search/skill_search/pstack_orca.py: `_REWRITES`, `sanitize_body`; server.py: `_pstack_text`
- In the pstack-orca plugin: docs/harness/runtime.md, skills/poteto-mode/model-defaults.json, skills/poteto-mode/scripts/resolve-models.ts (flags `--host`, `--project`)
- `uv pip install --target <scratch> --no-deps pytest-xdist execnet`, then `PYTHONPATH=<scratch> ~/.claude/skill-concierge/venv/bin/python -m pytest -p no:randomly -n 0 <files>`
