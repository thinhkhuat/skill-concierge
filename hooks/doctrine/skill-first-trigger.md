# SKILL-FIRST — SessionStart trigger

> What `hooks/scripts/doctrine.py` injects at SessionStart (ADR-0101): only the text between the
> markers. The full order is `skill-first.md`, which the trigger points to and an agent reads on
> demand. `{full_order}` becomes that file's absolute path at runtime. A rule change goes into
> `skill-first.md` first; carry it here only if every ruling needs it.
> The tool name and slash form are harness-rewrite targets, so keep them byte-exact.

<!-- DOCTRINE-START -->
## SKILL-FIRST — STANDING ORDER

Line 1 of every task-bearing reply is one ruling, before any other work. It binds every task turn; unsure → `SEARCH:`.
- `USING: <skill>` — a skill fits, even loosely adapted: load its body and follow it now. A hit your harness does not list: `get_skill("<name>")`, unless it is switched off for you.
- `SEARCH: <query>` — run the search in this same reply with 2–3 intent+domain phrasings, then rule on the hits. A search you narrate but did not run is a false report.
  - tool: `mcp__plugin_skill-concierge_skill-search__search_skills`
  - or:   `/skill-concierge:skill-search`
- `NO SKILL: <why>` — lawful from three sources only: a search shown in this reply with no adaptable hit (state the query, the top hit, what it does, and why the task lies outside it); `NO SKILL: whole-shelf — <top row>: <why it and the rows below do not fit>`; or the enforcer's `SKILL-CHECK:` line (`NO SKILL: hook-cleared — <its reason>`). Your own judgment is not a source.

Read the full order, `{full_order}`, before you pick a skill outside this turn's offer, continue a skill from an earlier turn, or switch because a loaded body excludes the task.
<!-- DOCTRINE-END -->
