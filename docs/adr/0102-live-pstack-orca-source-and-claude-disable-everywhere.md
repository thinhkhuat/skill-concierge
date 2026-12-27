# 0102 — A curated live pstack-orca source, and Claude's plugin off-switch reaches the other caches

- Status: accepted
- Date: 2026-12-28
- Deciders: Thinh
- Supersedes: none (extends ADR-0028/0052 enablement and ADR-0031 external catalogues)

## Context

Bots needed the principles, playbooks and workflows of the `pstack-orca` Orca plugin. Its folder is
named by a content hash that changes on every update, so an entry in `catalog-roots.json` cannot
name it, and a copy would drift. Part of its text also contradicts fleet rules (raw
`worker-start`, locked model tiers).

The retired `pstack@pstack-claude` plugin kept appearing in search although it is `false` in
Claude's settings: Claude's cache was filtered, but the Codex cache is globbed whole and Codex
still enables the plugin (70 rows in the live index).

## Decision

1. `skill_search/pstack_orca.py` is a built-in external catalogue, alias `pstack-orca`. It asks
   `~/.local/bin/pstack-orca-root` for the snapshot on every read and indexes an explicit
   allowlist. Nothing is copied or linked. A missing or failing resolver yields an empty source;
   its indexed rows are kept. Search and consult never run the resolver, their staleness check
   included: the server runs tools inline, so a slow script there would stall the call. The source
   is therefore left out of the disk signature.
2. `get_skill` serves these names from the live file, never from the indexed path, under a two-line
   fleet banner. `materialize_skill` refuses them, so no copy exists without the banner.
3. A bare name answered by another catalogue resolves to that catalogue; the built-in source only
   answers a bare name nothing else does.
4. A plugin Claude's settings switch off (the ADR-0052 union rule) is left out of the Codex, OMP
   and ZCode plugin caches too, except the ids in `CLAUDE_OFF_SWITCH_EXEMPT` (`palate@palate`: on
   the owner's always-on list and enabled in Codex). `SKILL_PLUGIN_DISABLE_EVERYWHERE=0` restores
   the old rule.

## Consequences

- Upstream edits to an allowlisted file are served at once by `get_skill`; search text follows at
  the next reindex, with no "skills changed" warning before it. A new upstream item stays out until it is added to the allowlist, and an
  unlisted principle is logged.
- A harness that has a Claude-disabled plugin enabled loses it from semantic search (it still
  lists the plugin itself), unless the plugin is exempt. Measured on 2026-12-28 by reindexing a
  copy of the live index, before the exemption: 74 skills left it, `pstack` (70), `palate` and
  `smgrep` (1 each) from the Codex cache, `effort-gate` (1) from OMP and `session-report` (1) from
  ZCode; no other skill lost a point. The exemption keeps `palate`.
- During a resolver outage the rows stay searchable and in the hook's external annex, and
  `get_skill` answers that the source is unavailable. After uninstalling the Orca plugin, set
  `SKILL_PSTACK_ORCA=0` machine-wide and reindex.
- A resolver that names a half-removed snapshot prunes the missing items until the next reindex,
  the same as a real upstream removal.
- `scripts/recommend_for_brief.py` hands out no file path for these rows, so the banner cannot be
  skipped by reading the file.
- An MCP server still running the previous engine treats the new rows as orphaned if its `reindex`
  is called; restart sessions after install.
- The rows are external-tier: they reach `search_skills`, `consult_candidates` and the external
  annex, never the installed offer or the whole-shelf ranking.
