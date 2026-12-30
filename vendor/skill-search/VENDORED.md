# Vendored: skill-search

This directory is a **vendored copy** of the upstream skill-search MCP engine, carried
into `skill-concierge` so the plugin is self-contained and portable.

- **Upstream:** <https://github.com/sowhan/skill-search>  (PyPI: `skill-search-mcp` 0.1.0)
- **Author / © :** Sowhan Mohammed — **MIT License** (preserved at `./LICENSE`)
- **Vendored:** 2026-06-26, from the local study clone (`CLONED/skill-search-tools`).

## What this provides
The semantic retriever: `skill_search/server.py` (MCP tools `search_skills`, `get_skill`,
`reindex`, `health`), `skills_discovery.py` (single discovery source of truth),
`generate_overrides.py` (name-only budget overrides). Deps (`mcp[cli]`, `fastembed`, `requests`,
`numpy`; `qdrant-client` was dropped by vector-store Track B) are NOT vendored — `setup.sh` installs them into a **stable** venv
at `~/.claude/skill-concierge/venv` (outside the plugin cache, so it survives reinstalls
— see `docs/adr/0004-bundled-mcp-launcher-stable-venv.md`).

> ⚠ **The `eval/` here is calibrated to the upstream author's environment** — its recall@k
> measures a skill universe this deployment deliberately excludes. See
> `eval/README-LOCAL.md` and `docs/adr/0001-index-model-invocable-skills-only.md`.

## Local customizations (layered at the plugin level, NOT changes to this source)
- **Embedder:** `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` (768-dim,
  multilingual) instead of the upstream default `bge-small-en` — fixes EN-query→VN-skill misses.
- **Vector store:** Qdrant **server** tier (Docker `skill-search-qdrant` @ localhost:6333),
  not the embedded single-process store — allows concurrent Claude sessions.
- **Budget overrides:** curated keep-on set written to `~/.claude/settings.json` (global
  single source). NOTE: do **not** run upstream `skill-search-overrides` — it writes
  `settings.local.json` and reverts the hand-curated keep-on allowlist (see deployment readme).
- These are applied via the plugin's own `.mcp.json` env + `setup.sh` + `scripts/apply-overrides.py`,
  keeping this vendored source unmodified for clean upstream diffs.

## Engine-code patches (DIRECT edits to the vendored source — re-apply after re-vendoring)
Unlike the plugin-level layer above, these modify the vendored engine and must be re-applied if
upstream is re-vendored:
- **EmbeddingGemma-2 task-instruction prefixes (fa9f1fa, 2026-11-06):** `server.py` prepends the
  prefixes the model card specifies — documents and trigger phrases embed as
  `title: {title} | text: {content}`, queries as `task: search result | query: {q}`. Gated on the
  configured `EMBED_MODEL`, not a new flag: any other embedder (mpnet included) gets the text
  unchanged, so a model swap stays a config change. Measured on this catalogue over 30 graded
  probes: recall@1 0.267→0.433, recall@6 0.533→0.733, MRR 0.402→0.552, NDCG@6 0.325→0.466, up in
  EN, VI and code. **Index-shaping:** documents embed differently, so deploying it requires a
  rebuild. Covered by `vendor/skill-search/tests/test_eg2_prefixes.py`. Not upstream: re-apply on
  re-vendor. *(This entry was added late — the commit shipped without it.)*
- **Embedder is a real config switch (e23345a, 2026-11-06):** `setup.sh` no longer hardcodes
  `SKILL_EMBED_BACKEND=fastembed` and no longer starts the index owner without forwarding the
  embedder, which had made the owner fall back to its own bare-start default. Both matter because
  `paraphrase-multilingual-mpnet-base-v2` and `embeddinggemma-2` both emit 768 dimensions, so the
  owner's dimension guard cannot distinguish a wrong model from a right one. Not upstream:
  re-apply on re-vendor. *(Added late.)*
- **Embedder provenance stamp (ADR-0098, 2026-11-07):** `server.py` gains `embedder_identity()`,
  `current_embed_identity()` and `EMBED_ENDPOINT`; every point payload carries
  `"provenance": <12-hex>`; `_existing_points()` reads it back and `_point_changed()` gains a third
  arm so a point stamped by a different embedder is re-embedded by the ORDINARY reindex (a legacy
  point with no stamp is re-embedded once). `_Store` gains `count(c, filter)` and `_health()` reports
  `embedder_provenance: {current, stale_points, total_points, ok}`. The manifest also records
  `endpoint` and `provenance`. It exists because the only embedder guard was a DIMENSION check: two
  embedders emitting the same number of floats (one model on two hosts, nvfp4 vs Q8_0) passed it, so
  a backend swap left every stored vector built by the old embedder while queries embedded on the
  new one — retrieval worked and health stayed green because it probes the query backend. Covered by
  `vendor/skill-search/tests/test_provenance.py`. Not upstream: re-apply on re-vendor.
- **Bearer token for a protected embedder (v0.74.0, ADR-0097, 2026-11-07):** `server.py` reads
  `SKILL_EMBED_TOKEN` and sends it as `Authorization: Bearer …` on both Ollama paths — the batch
  `/api/embed` and the legacy single-item `/api/embeddings` — through one `_embed_headers()` helper.
  Empty is the default and sends **no** header, so a bare local Ollama is untouched. The key is
  listed in `scripts/engine_env.py`'s `ENGINE_ENV_KEYS`, but that list only forwards values the
  process environment or `.mcp.json` already carry — and this key is deliberately kept OUT of
  `.mcp.json`. Until v0.76.1/.2 it therefore reached a reindex only through a shell that had
  sourced `~/.config/harness-env.sh`, so background runs fell back to `localhost` with no token.
  Fixed by reading `~/.claude/skill-concierge/engine-env.json` in both `scripts/engine_env.py`
  and `bin/skill-search-mcp` (ADRs 0098, 0099; caveats §33, §34). It exists because the
  engine previously had no way to authenticate: pointing `SKILL_OLLAMA_URL` at a bearer-gated proxy
  returned 401 on every embed and the reindex failed. Covered by
  `vendor/skill-search/tests/test_embed_token.py`. Not upstream: re-apply on re-vendor.
- **Multi-vector MAX-pool retrieval (v0.10.0, ADR-0012):** `server.py` (`search_skills` groups query;
  `build_index` base + per-trigger layer) and `skills_discovery.py`. Gated by `SKILL_MULTIVECTOR`.
- **Plugin self-prefix guard (v0.10.2):** `skills_discovery._namespaced_name` skips the plugin-id prefix
  when a skill's frontmatter `name:` already starts with `<plugin_id>:` (prevents `ck:ck:…` for plugins
  like ClaudeKit that self-namespace).
- **Body-derived trigger points (v0.12.0, ADR-0016):** `skills_discovery.py` adds `_extract_body_triggers`
  + a `body_triggers` field on the parsed dict — short phrases mined from the body's LABELED decision
  sections (`## When to Use`, `Triggers:`, `Use when:`, `Examples:`, …; a `Do NOT use` block ends the
  section so exclusions don't leak). `server.py` adds `_trigger_phrases`, which folds those into the SAME
  MAX-pool trigger layer as the description phrases — deduped against the description and capped COMBINED at
  `_TRIG_MAX` (per-skill triggers never exceed the same 12-slot ceiling as before; growth is bounded, though
  the total point count does rise as body phrases fill previously-empty slots — measured 2231→3570, +60%, far
  under full-body chunking's 2-4×). Gated by `SKILL_BODY_TRIGGERS` (default on;
  `=0` + reindex reverts to description-only, byte-identical to before). Extends ADR-0012's trigger layer;
  base vectors are untouched (no MEAN/centroid). **Requires re-copy into the stable venv
  (`pip install vendor/skill-search`) + a reindex to deploy.**

- **Trigger-purity lint (v0.14.0, ADR-0023):** `skills_discovery.py` adds a purity predicate
  (`_is_impure_trigger`) at the body-trigger EXTRACTION site — it flags workflow-SUMMARY phrases
  (numbered-step leads; `runs|generates|produces|creates … pipeline|workflow|report|steps`) that embed
  near generic process-prose instead of user intent, so they don't pollute the MAX-pool trigger surface
  and bury the skill. Applies superpowers' SDO law (a trigger must be a trigger-CONDITION). Gated by
  `SKILL_TRIGGER_PURITY` (states `shadow|active|off`, default **`shadow`**). `shadow` LOGS would-drops
  `(skill, phrase)` and drops nothing — the index is **byte-identical** to pre-H4; `off` skips the
  predicate (also byte-identical); `active` drops impure phrases. Deliberately conservative (only
  unambiguous summaries flag). **ACTIVATION (`active`) needs a FULL reindex** (`--reindex --force`), NOT
  the incremental path: the per-phrase `content_hash` reindex is correct for body edits but WRONG for a
  filter-logic change — unchanged skills would keep their old unfiltered phrases, leaving a mixed-purity
  index. Extends ADR-0016's body-trigger layer; base vectors untouched. **Requires re-copy into the
  stable venv (`pip install vendor/skill-search`) + reindex + MCP restart to take effect.**

- **Staleness signal = content, not mtime (v0.14.1, ADR-0024):** `server.py` `_disk_signature` now
  fingerprints each skill's CONTENT (`_content_hash(_skill_text(s))`, keyed by deduped skill name) — the
  SAME signal `build_index` skips on — instead of `(path, mtime)`. Root-cause fix for the chronic false
  `disk changed since last index` FAIL: a mtime-only event (`/plugin update` re-materializing cache dirs,
  a re-clone, `touch`, a formatting-only save) no longer moves the signature, so the detector and the
  reindex skip logic finally agree on "changed"; it also collapses the all-cached-versions path churn
  (measured 852 paths) to the deduped indexed set (~530). Removed the now-unused `discover_skill_paths`
  import. **Requires re-copy into the stable venv + a reindex to deploy** (the reindex rewrites the
  manifest signature into the new content format).

- **LLM-utterance trigger points (v0.16.0, ADR-0026):** `server.py` adds a third source to the SAME MAX-pool
  trigger layer — the offline-generated per-skill utterance phrases (`eval/triggers.json` `llm_triggers`
  block, produced by `scripts/llm_triggers.py`). New `SKILL_LLM_TRIGGERS` flag (default **OFF** =
  byte-identical to today) + `_llm_utterance_phrases(name)` loader (cached; keyed on the SAME `name` the
  index/`build_triggers.py` use) + a rewritten `_trigger_phrases` that layers sources in QUALITY order:
  utterances FIRST, then description, then (`SKILL_BODY_TRIGGERS`) body — deduped case-insensitively and
  capped COMBINED at `_TRIG_MAX`. Utterances-first means the best phrases win the capped slots; raise
  `TRIGGERS_MAX` (e.g. 16) to add slots instead of evicting. Loader default path is a dev-tree
  convenience — the DEPLOYED venv copy must be given `SKILL_TRIGGERS=<repo>/eval/triggers.json`
  explicitly at reindex. **Mirror status:** engine-only, like ADR-0016's body-trigger fold. `build_triggers.py`
  is a *producer* (writes the base prose-phrase block) with no `_trigger_phrases` twin to sync; its only
  overlapping twin is `split_phrases`≡`_split_phrases`, left UNCHANGED. Extends ADR-0012/0016's trigger
  layer; base vectors untouched. **Requires re-copy into the stable venv (`pip install vendor/skill-search`)
  + `SKILL_LLM_TRIGGERS=1` reindex (shadow first) to deploy.**

- **Installed + enabled plugin scoping (`skills_discovery.py`):** `PLUGIN_GLOB`'s `**` matched *every*
  version directory the plugin cache has ever held, and every plugin regardless of whether the user still
  has it enabled. Measured on a live install: 587 `SKILL.md` collapsed to 256 unique `(plugin, skill)`
  pairs, 89 of them served by more than one version; dedup is first-writer-wins over glob order, which
  pinned `skill-concierge:doctor` and `:skill-search` to **0.3.0** while **0.18.1** was installed (31
  versions cached). Disabled plugins were indexed too — `superpowers:systematic-debugging` was being
  offered while `enabledPlugins` had it `False`, i.e. a result Claude Code cannot invoke. Both are the
  same class of pollution `PLUGIN_GLOB` already avoids for `marketplaces/`.
  Fix: new `_installed_plugin_roots()` reads Claude Code's own manifests —
  `~/.claude/plugins/installed_plugins.json` (`plugins[<id>@<mkt>][].installPath`) and
  `~/.claude/settings.json` (`enabledPlugins[<id>@<mkt>]`, absent ⇒ enabled) — and `_plugin_paths()`
  keeps only cache paths under an installed **and** enabled root. **Fails open**: unreadable manifests, or
  a filter that matches nothing, fall back to the unfiltered cache and log a warning — an index with no
  plugin skills is worse than a stale one. Escape hatch `SKILL_PLUGIN_FILTER=0` restores prior behaviour.
  Test seams: `SKILL_INSTALLED_PLUGINS`, `SKILL_CLAUDE_SETTINGS`. Deployed result: 548 → 427 indexed
  skills, 206 points pruned, zero in-use skills lost. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex from a fresh process** —
  long-lived MCP servers hold the old module in memory (ADR-0018).
  Also hardened the `SKILL_DIRS` comment: those globs are deliberately **one level deep**. A `**` there
  would walk the whole project tree (on the dev machine: 6,334 `SKILL.md` under `CLONED/`, 8,163
  workbench-wide). Guarded by `test_project_glob_is_not_recursive`.

- **Scope-tagged points + scope-bounded prune + scope-filtered query (`skills_discovery.py`,
  `server.py`):** Claude Code spawns one MCP server per session, each with its own CWD, and they all
  write ONE Qdrant collection — while `SKILL_DIRS[1]` is `Path.cwd()/.claude/skills`. So each session
  saw a different skill set, and `build_index`'s `removed = [pid for pid in existing if pid not in
  desired]` deleted whatever the *other* session's project contributed. Observed live: a reindex from
  `LANDING_ZONE/...` reported `deleted: 32`, wiping the project points a reindex from `MY-WORKBENCH`
  had just written; last writer won, forever, on a 30-minute hook throttle.
  Fix: `_scope_for(path)` tags every skill `personal` | `plugin` | `project:<root>`; `visible_scopes()`
  names what this process owns. `build_index` writes `scope` into every point payload;
  `_existing_points()` returns `(content_hash, scope)`; `_point_changed()` re-embeds when the text OR
  the scope changed (this is what migrates legacy scope-less points — a description that never changed
  would otherwise keep a scope-less payload forever and be filtered out of every search); `_prunable()`
  deletes only ids that are gone from disk **and** owned by a visible scope, so a foreign project's
  points are "not mine", not "deleted". `search_skills` and `_indexed_names` apply `_scope_filter()`
  (visible scopes ∪ `scope is null`, the null arm keeping legacy points searchable until the migrating
  reindex lands). Filtering `_indexed_names` is also what killed the chronic false
  `4 skill(s) on disk but not indexed` — `health()` was diffing a CWD-scoped disk view against a
  globally shared index, and that false alarm is what invited a destructive reindex in the first place.
  Verified live: reindex from the owning CWD → `deleted: 0`, 27 project points written; reindex from a
  foreign CWD → `deleted: 0`, all 27 survive; `health()` from the owner → `status: ok, dark: none`;
  a project-scoped skill ranks #1 for its own query in the owning session and is absent in a foreign one.

- **Per-project index manifest (`server.py` `META_PATH`, `skills_discovery.manifest_key()`):** the
  manifest stores `_disk_signature()`, which is CWD-scoped, but the file was global. Two sessions with
  different project roots therefore overwrote each other's signature and both reported a permanent
  `skills changed on disk since last index`. `META_PATH` now defaults to
  `~/.cache/skill-search/index_meta-<md5(PROJECT_ROOT)[:8]>.json`. `SKILL_META_PATH` still overrides.
  `hooks/scripts/auto_flywheel.py::_meta_path()` mirrors the derivation (same CWD ⇒ same file).

- **YAML scalar unwrapping (v0.20.6):** `skills_discovery.py` adds `_unwrap_scalar`, applied to both
  `description:` and `when_to_use:`. The regex capture returns a frontmatter value exactly as authored,
  scalar syntax included — so `description: >-` kept the literal `">-"` plus every continuation line's
  newline and indent, and `description: "…"` kept its surrounding quotes. All of that went into the
  embedded base vector, so the retriever scored skills partly on punctuation. Measured 210 of 416 skills
  affected, 25 of them in the always-on set; after the fix, 0. Handles the three shapes frontmatter
  actually uses — block scalars (`|`/`>` with chomping and indent indicators; literal keeps line breaks,
  folded folds them to spaces on paragraph boundaries), quoted flow scalars (quotes stripped, `\"` and
  `''` unescaped), and plain wrapped scalars (newline+indent folded to one space). Deliberately not a
  YAML parser — this module is dependency-free by contract. Distinct from the v0.20.4 terminator fix,
  which stopped hyphenated NEXT KEYS being swallowed; this one cleans the value's own syntax. Pinned by
  `tests/test_discovery.py::test_parse_skill_description_unwraps_yaml_scalars`. **Requires re-copy into
  the stable venv + a FORCED reindex** (`--reindex --force`): the parsed text changes while the file
  content hash does not, so the incremental path would skip every skill.

- **Engine-build identity (v0.20.6, extended v0.20.7):** `server.py` adds `_engine_build()` and the
  module-level `_ENGINE_BUILD` — an md5 over `server.py` + `skills_discovery.py`, computed **at import
  on purpose**. A long-lived MCP server keeps executing the bytes it imported at start, so when the venv
  engine is replaced underneath it, that server and every fresh process parse the same `SKILL.md` files
  with different parsers and derive different `_disk_signature()` values from an UNCHANGED disk;
  whichever writes the manifest last hands the other a permanent false `disk changed since last index`.
  Computing the id lazily would hash the NEW bytes the process is not running, making the whole
  mechanism inert. `_write_manifest` stamps it as `engine`; `_engine_drift()` compares, treating a
  missing key or an `"unknown"` sentinel on either side as "cannot tell", never as drift. On a mismatch
  `_health()` sets `stale` to `None` (unknowable across builds, not false) and names the remedy —
  **restart**, not reindex.
  *(This entry was missing for v0.20.6 and is recorded here retroactively; re-vendoring would have
  silently dropped the mechanism.)*
  **v0.20.7 extends it two ways.** (1) `_health()` now emits `engine_build {running, index_written_by}`
  on **every** report rather than only under drift — which build a process runs is a fact about that
  process, and the one reader that needs a *healthy* process's build could not otherwise get it without
  re-deriving `_engine_build()`'s hashing rule in a second copy free to stop agreeing. Consumers key on
  `index_written_by` being non-null; mere presence no longer means drift. (2) New `SERVER_RECORDS`
  (seam `SKILL_SERVER_RECORDS`, default `~/.cache/skill-search/servers/`) and `_record_server_build()`,
  called only from `main()`'s `mcp.run()` branch: each live server writes `<pid>.json` = `{pid, build,
  started_at}` so an external reader can look up which build a running server executes instead of
  inferring it from file timestamps — which cannot work, because `setup.sh` re-copies the engine on
  every run and moves those timestamps without moving the bytes (see `docs/caveats.md` §17).
  Best-effort and exception-swallowing by contract: it sits on the server's startup path, where losing
  a diagnostic is acceptable and failing to start is not. The write is write-then-`os.replace` because
  the file is read by a concurrent process by design — a truncating write would let a reader see a torn
  file and report the build as unknown. It prints nothing (stdout would corrupt the stdio handshake)
  and catches `Exception`, not `BaseException`, so `KeyboardInterrupt` still propagates. Pinned by
  `tests/test_indexing.py::test_health_reports_drift_not_false_disk_changed`,
  `::test_health_always_reports_running_engine_build`,
  `::test_health_reports_running_build_even_without_a_manifest`,
  `::test_server_records_its_own_build_for_live_lookup`, `::test_server_build_record_never_raises`,
  `::test_cli_paths_write_no_server_record`. The seam is pinned in `.mcp.json` so the reader
  resolves the same directory the writer used — see `docs/caveats.md` §17.
  **v0.20.8 reworded both drift emitters** (`_staleness_warning`, `_health`). One symptom hides two
  causes with opposite remedies — a server still live on the old build (restart; a reindex hands the
  mismatch back) versus a manifest merely left over from the previous release (reindex; it re-stamps
  and clears) — and an engine process can see neither, since it knows its own build and nothing about
  other processes. The earlier text asserted the first while **every** engine upgrade lands in the
  second, because `_ENGINE_BUILD` hashes these two modules and so changes whenever either does. Both
  emitters now state the observation, name **no** remedy, and route to doctor, whose `_drift_remedy`
  holds the live-server evidence and decides. They must not offer one either: both strings are read
  by the MODEL, and `reindex()` runs INSIDE the process whose build is in question — if that build is
  the older one, reindexing there re-stamps the manifest backward and fights the session-start
  rebuild. Do not re-add a remedy here, unconditional or conditional — see `docs/caveats.md` §18.
  Pinned by `::test_drift_text_never_rules_out_a_reindex`,
  `::test_drift_text_never_orders_a_reindex_from_the_suspect_process`, and
  `::test_drift_text_never_asserts_a_live_old_server`.
  **`_write_manifest` is write-then-`os.replace`** for the same reason the records are: the
  SessionStart reindex rewrites it while a live server reads it, and a truncating write let that
  reader parse nothing and report "never indexed" on a healthy index.

- **Next-skills chain-hint sidecar (ADR-0029):** `skills_discovery.parse_skill` reads an optional
  `next-skills:` frontmatter value (comma/space separated successor names — must match catalogue
  ids exactly, namespaced for plugin skills) into a `next_skills` list on the parsed dict; unauthored
  skills carry `[]`, never a missing key, because the READER (the plugin's `enforcer.py` hook) uses
  key presence as catalogue membership. `server.build_index` calls `_write_next_skills_sidecar`
  unconditionally: it writes `~/.claude/skill-concierge/next-skills.json`
  (seam `SKILL_CONCIERGE_NEXT_SKILLS`) as `{scope: {name: [successors]}}` with EVERY indexed skill
  keyed — a per-scope MERGE, not replace (each session writes only `skills_discovery.visible_scopes()`,
  the same ownership rule `_prunable` enforces for points, so concurrent sessions with different CWDs
  cannot last-writer-wins each other — ADR-0028's incident class), write-then-`os.replace`, best-effort
  (a sidecar failure logs and never fails the index). No Qdrant payload carriage and nothing embedded:
  `_fuse_ranked` renders `{name,command,description,score}` only and `get_skill` already returns the
  full SKILL.md frontmatter, so the sidecar is the single delivery surface. The consumer flag
  `ENFORCER_CHAIN_HINT` lives plugin-side and gates only the hook's read — the sidecar content is
  flag-independent, so there is no producer/consumer drift to forward (contrast the ADR-0026
  `.mcp.json` gap). Pinned by `tests/test_discovery.py::test_parse_skill_next_skills_list` and the
  enforcer selftest §9. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex to deploy** (the
  sidecar is written by the index path, so it appears only after the new engine rebuilds).

- **External catalog roots (ADR-0031, v0.22.0):** `skills_discovery.py` adds `CATALOG_ROOTS_PATH`
  (seam `SKILL_CONCIERGE_CATALOG_ROOTS`, default `~/.claude/skill-concierge/catalog-roots.json`),
  `catalog_roots()` (validated, fail-open `{}` — absence IS the off-switch), `_catalog_skills()`
  (one-level glob per root, per-root include/exclude dirname globs, name minted `<alias>:<dirname>`,
  scope `catalog:<alias>`), and folds catalogs into `discover_skills()` LAST (installed name always
  wins; a catalog SKILL.md whose realpath equals an already-found skill — a promoted symlink — is
  suppressed) and into `visible_scopes()` (machine-wide config → every session sees the same set, so
  the existing scope-visibility prune handles root removal). `server.build_index` stamps
  `tier: "external"` on every catalog point (base + trigger) — the plugin-side enforcer excludes the
  tier with one `must_not` (search-only tier) — and `_write_next_skills_sidecar` SKIPS catalog scopes
  (chain hints are preview-layer; externals are search-only). `_fuse_ranked` marks catalog hits with
  `external: <alias>` + a get_skill consumption note and drops the `/command` field (not installed).
  `generate_overrides.py` excludes catalog scopes (no dead skillOverrides). Pinned by
  `tests/test_discovery.py` catalog cases + enforcer selftest case 10. **Requires re-copy into the
  stable venv + a reindex to deploy.**

- **Dual-harness Codex discovery (ADR-0033, v0.24.0):** `skills_discovery.py` adds
  `CODEX_PERSONAL_ROOT` (`~/.codex/skills`), `CODEX_PROJECT_ROOT` (`{cwd}/.codex/skills`), and
  `CODEX_PLUGIN_GLOB` (`~/.codex/plugins/cache/**/skills/*/SKILL.md`), folded into `SKILL_DIRS`
  and `_plugin_paths()` — both harnesses' skills index into ONE shared Qdrant collection under
  DISTINCT scopes (`codex-personal` | `codex-plugin` | `codex-project:{root}`) so neither
  harness's reindex prunes the other's points (extends ADR-0028's scope system). Codex cache hits
  are UNFILTERED (Codex tracks enablement in config.toml — TOML, not stdlib-parseable on the
  3.10 floor). One-var revert: `SKILL_CODEX_ROOTS=0` (default on) drops every Codex path + scope,
  byte-identical to the pre-dual-harness engine; a reindex prunes the codex points.
  `tests/conftest.py` gains an autouse fixture pinning the Codex seams to a temp path — imported
  only AFTER the env-pinning block, because this module reads its env seams at import time (an
  early import captures the operator's live catalog-roots config). Plugin-side companion:
  `enforcer.py` chain-hint scope mirror reads the codex scopes under the same flag. Pinned by
  the existing discovery suite running green on a machine with a populated `~/.codex`.
  **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex to deploy.**

- **ZCode quintuple-harness discovery (ADR-0042, v0.34.0):** `skills_discovery.py` adds
  `ZCODE_*` roots — `~/.zcode/skills` (`zcode-personal`), `{cwd}/.zcode/skills` +
  `{cwd}/.agents/skills` (`zcode-project:{root}`), and ZCode plugin-cache paths
  (`zcode-plugin`) — folded into `SKILL_DIRS`, `_plugin_paths()`, `_scope_for()` (the
  `.zcode` check sits INSIDE the shared `/plugins/cache/` block BEFORE the generic
  `plugin` fallthrough, so a ZCode plugin skill can never land in Claude's scope), and
  `visible_scopes()`. ZCode plugin paths are REGISTRY-ENUMERATED (`_zcode_plugin_roots()`
  reads the LIST-shaped `~/.zcode/cli/plugins/installed_plugins.json` installPaths plus
  newest builtin version dirs, enablement-filtered via `~/.zcode/cli/config.json`
  `plugins.enabledPlugins`/`suppressedBuiltins`), never a wholesale cache glob — the
  append-only-cache pollution class. `~/.agents/skills` is deliberately NOT a root (it
  symlinks to `~/.claude/skills` on the reference machine and would dedup into
  `personal`; per-session invocability is the enforcer's twin check). One-var revert:
  `SKILL_ZCODE_ROOTS=0` (default on) drops every ZCode path + scope, byte-identical;
  a reindex prunes the zcode points. Plugin-side companions: `enforcer.py` zcode identity
  + twin tests + chain-hint scope mirror under the same flag; `auto_reindex._mcp_env()`
  forwards the flag defensively. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex to deploy.**

- **Durable-home default for `_LLM_TRIG_PATH` (v0.37.0, utterance-canonicalization):** `server.py`
  `_LLM_TRIG_PATH` default moves from `<cwd4>/eval/triggers.json` (never populated in deployed
  copies — the plugin-cache tree has no `eval/`) to `~/.claude/skill-concierge/triggers.json`, the
  operator-owned canonical corpus. Env `SKILL_TRIGGERS` still wins when set. The old default made a
  bare env-less `skill-search --reindex` silently rebuild the trigger layer WITHOUT utterances
  (pruning the layer); the durable-home default makes the bare path safe by construction. Mirrors
  the script-side defaults (`build_triggers.py`/`enrich_index.py`/`llm_triggers.py`/`flywheel.py`)
  and doctor's durable-home-first seam. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex to deploy.**

- **Blocklist query-time filter (ADR-0046, v0.39.0):** `server.py` adds `_BLOCKLIST_PATH`
  (seam `SKILL_CONCIERGE_BLOCKLIST`, default `~/.claude/skill-concierge/blocklist.json`) and
  `_blocked(name)` — read LIVE at each call because this server is long-lived (the hook
  processes are per-turn), so `blocklist.py` edits apply with no restart of the CLI and no
  reindex; absent file = empty = no-op; `SKILL_BLOCKLIST=0` is the shared kill-switch
  (guard + enforcer + engine). `search_skills` filters blocked rows from the fused results;
  `get_skill` refuses to serve a blocked skill's body (external-catalog deep pulls included —
  search-filtering without body-refusal would leak the skill through the other lane).
  Matching mirrors the guard/enforcer: exact entry, or a BARE entry catching every qualified
  twin (`origin:name`). INDEX-NEUTRAL by design — the blocklist never touches points, so
  unlike every patch above there is **no reindex step**; unblocking is instant and leaves
  the index untouched. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) to deploy; long-lived MCP
  servers keep executing the old bytes until restarted (ADR-0018 class).**

- **Catalog tier parity reverted (ADR-0047, v0.40.0):** the ADR-0045 engine hunks (v0.38.0)
  are backed out — `_write_next_skills_sidecar` again SKIPS `catalog:*` scopes (chain hints
  return to installed-only; a live sidecar carrying parity-era catalog keys is pruned once at
  deploy, the enforcer never reads them), and the `skills_discovery.py` tier comment returns
  to the ADR-0031 wording. The ADR-0031 entry above is authoritative again as written.
  `search_skills`/`get_skill` are untouched (externals were always searchable/pullable).
  **Requires re-copy into the stable venv + a reindex is NOT needed (no point payloads
  changed); long-lived MCP servers keep the old sidecar-writing bytes until restarted.**

- **Consult sieve + capsule attachment (ADR-0049, v0.42.0):** new `consult_candidates(queries, top_n)`
  MCP tool — the deliberated-lane sibling of `search_skills` (which stays byte-identical). Same
  MAX-pool fusion, but: one query per sub-goal (up to 5), `top_n` up to 40, externals first-class
  with the standard read-inline marking (no annex gating — consult is the deliberate lane),
  `_fuse_ranked` grows a `with_paths` param (default False keeps `search_skills` rows
  byte-identical) so installed rows carry their payload `path` for the analyst's deep Read, and
  per-row `capsule` dossiers attach from the corpus at `SKILL_CAPSULES` (default
  `~/.claude/skill-concierge/capsules.json`, `scripts/llm_capsules.py` output) read LIVE at call
  time (the blocklist pattern — an edit applies with no restart; absent corpus = rows degrade to
  description-only). `SKILL_CONSULT=0` is the tool kill-switch. Blocklist-filtered like
  `search_skills`. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) to deploy; long-lived MCP
  servers keep executing the old bytes until restarted (ADR-0018 class). No reindex needed —
  capsules are payload enrichment, never index points.**

- **Row provenance — `origin` + `disabled_in` (ADR-0058, v0.48.0):** `server.py` adds `_origin(scope)`
  (harness family a scope belongs to — `claude`, `codex`, `commandcode`, `omp`, `zcode`, `dsh`,
  `cline`, or `claude-synced`, 8 total), `_claude_disabled_plugin_ids()` (ids installed in Claude Code's
  `installed_plugins.json` whose every installed key is switched off in the merged `enabledPlugins`
  layers, user → cwd `.claude/settings.json` → `.claude/settings.local.json` — the enforcer's own
  invocability rule; unreadable registry = no signal; synced rows list every non-Claude harness), and `ROW_NOTE`. `_fuse_ranked` drops the slash `command` field on every
  non-catalog row and adds `origin` + (when applicable) `disabled_in`; `search_skills` and
  `consult_candidates` each add one response-level `note` when any row carries provenance. Read
  PER CALL via `SKILL_ROW_ORIGIN` (default `1`) — this is query-time, not index-shaping, so it is
  **not** part of the `ENGINE_ENV_KEYS` forwarding list below. Catalog rows (`external`/`note`) are
  byte-identical to before. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) to deploy; long-lived MCP servers
  keep executing the old row shape until restarted (ADR-0018 class). No reindex needed — provenance
  is computed at query time, never written to a point payload.**

- **Operator-curated trigger layer (ADR-0058, v0.48.0):** `server.py` adds `_load_curated()` /
  `_curated_phrases()`, reading `triggers-curated.json` beside `SKILL_TRIGGERS` (no env var of its
  own — its path derives from the corpus path) into `{"<skill>": ["phrase", …]}`. `_trigger_phrases()`
  takes curated phrases FIRST, ahead of the LLM-utterance layer, within the existing combined
  `TRIGGERS_MAX` cap; a malformed file catches broadly and fails open with one stderr line, and the
  cache is reset at the top of every `build_index()` so an edit lands on the next reindex. Absent
  file = byte-identical to before. **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex to deploy.**

- **Claude account-synced discovery, default OFF (ADR-0058, v0.48.0):** `skills_discovery.py` adds
  `SYNCED_ROOT` (`~/.claude/skills/synced/`), `SYNCED_NAMESPACE` (`anthropic-skills`), and
  `_synced_paths()` — gated on `SKILL_SYNCED_ROOTS` (default `0`), discovers
  `<bucket>/<name>/SKILL.md` at EXACTLY that depth, only for names the bucket's own `manifest.json`
  lists, only when the file's real path resolves inside the real synced root (a symlink escape is
  rejected). A hit is namespaced `anthropic-skills:<name>`, scoped `claude-synced`, and carries
  `creatorType`/`source` from the manifest as `synced_meta` payload. Folded into
  `discover_skill_paths()` (excluded from the plain personal-root glob so a synced file is never
  double-discovered), `_scope_for()`, `visible_scopes()`, and `discover_skills()`'s namespacing step.
  Plugin-side companions: `enforcer.py` adds `claude-synced` to every non-Claude `_foreign_scopes()`
  tuple, excludes it from `_retrieve_foreign`'s scope filter, and gates it in `_plugin_gate_ok` on
  SCOPE not name; `apply-overrides.py` excludes the scope from `skillOverrides` discovery;
  `build_triggers.py` excludes it from third-party utterance/capsule generation. Revert after a flip-on:
  set `SKILL_SYNCED_ROOTS=0`, then remove the points with a Qdrant filter delete on `scope=claude-synced` and drop the `claude-synced` key from `~/.claude/skill-concierge/next-skills.json` — a plain reindex with the flag at `0` only hides them from `search_skills` (the prune step skips scopes the session cannot see), while a stale harness enforcer querying Qdrant directly would still offer them.
  **Requires re-copy into the stable venv
  (`pip install --force-reinstall --no-deps vendor/skill-search`) + a reindex to deploy — inert
  while the flag ships OFF.**

The only non-code file added under `vendor/` beyond the upstream source is `eval/README-LOCAL.md`
(a local caveat note). If upstream changes, re-vendor from the same source and re-apply BOTH the
plugin-level customization layer and these engine patches.
- **`mcp` capped below 2 (v0.51.0, 2026-09-26):** `pyproject.toml` pins `mcp[cli]>=1.2,<2`. The unbounded
  `>=1.2` let a fresh install (the embed-shim Docker build) resolve `mcp` 2.x, which renamed `FastMCP` to
  `MCPServer` and removed `mcp.server.fastmcp`; `server.py` imports that path, so the image build failed at
  the model-bake step. Existing venvs (1.29.0) were unaffected. Lift the cap only together with a port of
  `server.py` to the 2.x API (upstream migration guide:
  https://py.sdk.modelcontextprotocol.io/v2/migration/#fastmcp-renamed-to-mcpserver).
- **Stdlib store client replaces `qdrant-client`; embedded mode deleted (vector-store Track B):**
  `server.py` adds `_Store`, a small `urllib` client for the Qdrant REST subset the local index
  owner serves (`GET/PUT/DELETE /collections/{c}`, `points/scroll`, `PUT points?wait=true`,
  `points/delete?wait=true`, `points/query/groups`, `POST points` fetch-by-ids). It returns plain
  dicts, so every former `qdrant-client` call site reads `payload`/`hits`/`score`/collection
  config by key. Writes carry `wait=true` (read-your-write) and a 60 s timeout; reads 10 s. The
  `create_payload_index` call is dropped (the owner searches exactly without indexes; an existing
  Qdrant collection keeps its indexes). The embedded on-disk mode (`SKILL_QDRANT_PATH`,
  `QdrantClient(path=…)`) is deleted: `SKILL_QDRANT_URL` defaults to `http://localhost:6333`.
  `qdrant-client` leaves `pyproject.toml`. The engine tests pin `SKILL_QDRANT_URL` to their own
  ephemeral index owner (or to `SKILL_TEST_QDRANT_URL` when set) with a per-run scratch collection.
  Re-vendoring from upstream must re-apply this, or `server.py` regains the qdrant-client import.
- **Index owner (`skill_search/index_owner.py`, vector-store Track B):** a new engine module,
  run as `python -m skill_search.index_owner` from the shared venv. One process serves the
  Qdrant REST subset listed in its docstring on `SKILL_OWNER_QUERY_PORT` (default 6333) and
  `/embed` + `/health` on `SKILL_OWNER_EMBED_PORT` (default 6363), on `127.0.0.1` and `::1`.
  It stores points in one SQLite file (`SKILL_INDEX_DB`, default
  `~/.cache/skill-search/index.sqlite`) guarded by an exclusive `fcntl` lock on `<db>.lock`,
  and searches exactly with numpy over normalized float32 vectors (group_by best point, score
  desc then group value asc; points score desc then id asc; filters must/must_not/should,
  match.value/any, is_null present-and-null). Writes commit before replying and mark the
  collection's snapshot stale; the next read rebuilds it under the write lock (read-your-write
  without a full-matrix rebuild per write, which peaked at several GB during a reindex). Host-header (403) and JSON content-type (415)
  guards on every request; bodies capped at 16 MB. A rewritten venv stamp at an equal or higher
  version makes it drain and exit; a lower one is logged and ignored. `SKILL_OWNER_NO_MODEL=1`
  serves without a model (test seam); `SKILL_OWNER_LOG`, `SKILL_OWNER_STAMP`,
  `SKILL_OWNER_STAMP_INTERVAL` override its log, stamp path and check interval. `numpy` is now a
  declared dependency. The engine tests start one on free ports with a temp SQLite file
  (`tests/conftest.py`, `owner_factory`); `tests/test_index_owner.py` covers it, with
  `tests/fixtures/qdrant_exact_groups.json` exported from live Qdrant exact search. `_Store`
  sends `Content-Type: application/json` on every non-GET request. Not upstream: re-apply on
  re-vendor.

- **Owner normalize rule matches Qdrant's (vector-store Track B):** `Store._normalize` keeps a zero
  or already-unit vector (|‖v‖² − 1| ≤ 1e-6) exactly as sent and divides the rest by a float32
  norm, following Qdrant's cosine preprocess (`is_length_zero_or_normalized`). Vectors copied out
  of Qdrant therefore land bit-for-bit (`tests/test_index_owner.py::test_unit_vectors_are_stored_bit_for_bit`).
  Not upstream: re-apply on re-vendor.
- **Query vectors from the owner's `/embed` (vector-store Track B):** `server.py`
  adds `embed_queries()`, used by `search_skills`, `consult_candidates`, `health` and the
  `vector_size` probe. It asks `http://$EMBED_SHIM_HOST:$EMBED_SHIM_PORT` (default
  `127.0.0.1:6363`) for query vectors when that service's `/health` names the engine's own
  `SKILL_EMBED_MODEL`, and falls back to the in-process model otherwise (other model, not
  answering, or any error) as long as the store still answers; with the store down too it raises
  instead, since loading a 1.4 GB model for a search that cannot run helps nobody. A search
  process then never loads the model: measured 54 MB vs 1,483 MB, identical results. Before the
  switch to the owner, port 6363 is the Docker embed shim, which names the same model, so
  searches embed there (vectors within 2.5e-7 of in-process, cosine 0.99999994). Reindex keeps
  `embed_batch` in-process. The engine tests point `EMBED_SHIM_*` at their model-less test owner;
  `tests/test_query_embed.py` covers each path. The owner also answers
  `GET /collections/{c}/exists`, which engines older than the owner call on every reindex.
  Not upstream: re-apply on re-vendor.
- **`/jev` relay ported from the retired Docker embed shim (ADR-0061, vector-store Track B):**
  `index_owner.py` adds `_jev_relay()` and `Handler._jev()` on the embed port — a straight port of
  `scripts/embed_server.py`'s `_jev_relay`/`Handler._jev`, byte-identical contract, so the Jev skill
  router's warm connection to `api.typesafe.ai/v1/systemone` survives the shim's retirement. A pooled
  `http.client.HTTPSConnection` (module-level `_JEV_POOL`, a `queue.LifoQueue` — thread-safe under the
  owner's per-request threads with no extra lock) is reused across requests; a pooled connection the
  server has since closed retries ONCE on a fresh connection (never a second pooled one); a timeout is
  never retried (the request may already be billed). `POST /jev` requires `Authorization: Bearer …`
  (401 otherwise) and forwards it verbatim to TypeSafe — never stored, never logged, and never touched
  by the owner's generic error logger, since `_jev()` maps every relay failure to a 502
  `{"error": "<ExceptionClassName>"}` itself. `X-Jev-Timeout` (capped at `JEV_MAX_TIMEOUT`, 10s) sets
  the per-call socket timeout, same as the shim. The route needs neither the store nor the model, so
  it answers even while `owner.ready` is `False`. Covered by
  `tests/test_owner_jev_relay.py`: the shim's four pool/retry/timeout cases against `_jev_relay`
  directly, plus an end-to-end POST /jev against a real `Handler` on a real loopback socket (not
  `owner_factory`/`OwnerProc`, which run the owner in a subprocess an in-process HTTPS mock cannot
  reach — see that test file's module docstring). Not upstream: re-apply on re-vendor.

- **Track B review fixes (M3, L1-L4, L7, L9):** `/health`'s 200 response regained
  `"routes": ["embed", "jev"]` (an old harness copy's `setup.sh` greps for `"jev"` to decide
  whether the Docker embed shim is still needed) and a new `stamp_version` field. `Owner` now
  keeps `loaded_version` (set once at startup, immutable) separately from `self.stamp` (mutable
  change-detection bookkeeping, including the intentional downgrade dedup); `code_version` reports
  `loaded_version` — the code actually running — so doctor's `check_owner` (which compares
  `/health`'s `code_version` against the on-disk venv stamp) still catches a downgrade instead of
  reading `code == stamp` as healthy by construction. `_probe` now counts a connection the foreign
  listener ACCEPTS and then resets/closes as `"other"`, never `"nobody"` — only `ConnectionRefusedError`
  means nobody, closing the shadow-listener gap `bindtest.py`/probe `[4]` demonstrated.
  `Store.upsert`/`delete_points` wrap their `executemany` in `with self.db:`, so a mid-batch
  failure rolls back instead of leaving rows a later unrelated `commit()` would persist.
  `QUERY_PORT`/`EMBED_PORT` now derive from `SKILL_QDRANT_URL`'s port / `EMBED_SHIM_PORT` before
  falling back to 6333/6363 — the same derivation doctor.py, the launcher and the enforcer already
  use — so a non-default configured port is honored on a standalone owner start. `log()` skips the
  stderr echo when fd 2 is already `LOG_PATH` (compares `os.fstat`'s dev/inode), so a launcher that
  redirects the owner's stderr into the same log file no longer sees every line twice; `LOG_PATH`
  also now follows `SKILL_CONCIERGE_LOG` (a directory), matching doctor's `OWNER_LOG` rule exactly,
  with `SKILL_OWNER_LOG` (a full path) still winning when set. Removed the unused `parse_qs` import.
  Covered by `tests/test_index_owner.py`'s "track B review fixes" section. Not upstream: re-apply
  on re-vendor.
- **Malformed-port fallback (v0.54.2):** the `QUERY_PORT`/`EMBED_PORT` derivation above
  (`int(...)` over `SKILL_OWNER_QUERY_PORT`/`SKILL_QDRANT_URL`'s port/`SKILL_OWNER_EMBED_PORT`/
  `EMBED_SHIM_PORT`) used to raise at import on a non-numeric value, crashing the owner before
  it could log anything. Both derivations now catch the parse failure, print one line to stderr
  naming the bad value, and fall back to 6333/6363 — the same fallback `scripts/doctor.py`'s
  `OWNER_PORTS` now uses for the same `SKILL_QDRANT_URL` port, so a malformed value lands the
  owner and doctor on the same port instead of doctor crashing first. Covered by
  `tests/test_index_owner.py::test_malformed_port_env_falls_back_instead_of_crashing_at_import`.
  Not upstream: re-apply on re-vendor.
- **Out-of-range port fallback (v0.54.2, same commit as the malformed-port fallback above,
  previously undocumented here):** a *numeric but out-of-range* value (`"70000"`, `"-5"`, `"0"`)
  used to pass the bare `int(...)` parse and reach `socket.bind()`, crashing the owner there
  instead of at import. `_valid_port(value)` (`1 <= value <= 65535`) gates both derivations the
  same way the malformed-value `try`/`except` does, falling back to 6333/6363 on either failure
  mode. Covered by `tests/test_index_owner.py::test_out_of_range_port_env_falls_back_instead_of_crashing_at_bind`.
  Not upstream: re-apply on re-vendor.
- **Strict ASCII-digit port grammar (v0.54.2):** the two checks above still accepted
  every value Python's bare `int()` accepts — leading/trailing whitespace, a leading `+`/`-`
  sign, an underscore digit-group separator (`"7_363"`), and full-width Unicode decimal digits
  (`"７３６３"`) — while `scripts/doctor.py`, `hooks/scripts/enforcer.py`, and the bash callers
  (`bin/skill-search-mcp`, `setup.sh`) all reject those forms. A single misconfigured env var
  could therefore make the owner bind one port while every other caller derived a different
  one from the identical value. The grammar now lives in ONE module inside this package,
  `skill_search/ports.py` (stdlib only): `index_owner.py` and `server.py` import it directly,
  and every other caller in the repo puts `vendor/skill-search` on `sys.path` and imports the
  same module, so there is no second copy to drift. The rule: ASCII digits only, the whole
  string (`re.fullmatch`), 1-5 characters, 1-65535; a URL keeps IPv6 brackets when rebuilt,
  and a URL with no usable port falls back to 443 for `https`, else the caller's default.
  `tests/test_port_env_guard.py` fails if any other Python file reads one of the four port
  settings from the environment, or any shell script expands one outside its `_safe_port`
  derivation line. Covered by `tests/test_ports.py` and `tests/test_port_agreement.py` (one
  shared case table driving every caller's real code, bash included). Not upstream: re-apply
  on re-vendor.

- **Findability at the root (ADR-0074, 2026-09-27):**
  - **Exclusion-sentence trigger drop:** `server._split_phrases` drops an exclusion sentence rather
    than indexing it as a positive trigger point. `_TRIG_NEGATIVE_RE` reuses
    `skills_discovery._BODY_NEGATIVE_RE`'s exact pattern (never hand-copied) plus a "not for" arm
    the body-side rule never needed. Under `SKILL_DECLARED_TRIGGERS`.
  - **Declared list-form when_to_use triggers:** `skills_discovery.parse_skill` full-parses
    `when_to_use` (`_parse_when_to_use`) — a genuine YAML block sequence, or a guarded single-line
    comma list (≥3 items, median ≤5 words, no item over 8 words, no item opening like a sentence
    fragment), yields `when_to_use_items` (never an ordinary prose scalar containing commas) and
    joins with "; " for the description append instead of the old naive flow-scalar space-join.
    `server._declared_trigger_phrases` promotes a qualifying list into its own trigger phrases
    (min 2 words, order preserved, deduped, capped at `DECLARED_TRIG_MAX = 8`), layered in
    `_trigger_phrases` AFTER the base layer's own `_TRIG_MAX` cap so they can only ADD slots, never
    evict a curated/LLM/description/body one.
  - Both mechanisms above share **one flag, `SKILL_DECLARED_TRIGGERS`**, read independently by
    `skills_discovery.py` and `server.py` (this module stays dependency-free by contract). **Ships
    OFF by default** (v0.55.0 release evidence found the gain too small — name-word top-3 35->36 —
    to clear the precision bar on its own, since the dominant cause of name-word misses is
    dense-only retrieval, which the keyword-trigger channel addresses; it stays pending a combined
    gate with that channel in v0.56.0, keeping the index byte-identical and opening no new epoch)
    — `SKILL_DECLARED_TRIGGERS=1` turns it on; `=0`/unset restores the byte-identical pre-fix text
    and phrases.
  - **`search_skills` external-row complement (`SKILL_SEARCH_COMPLEMENT`, default OFF):** between installed and external-catalog
    rows, via two SEPARATE queries (`_installed_only_filter`/`_external_only_filter`, mirroring the
    enforcer's `_retrieve`/`_retrieve_external`) fused per tier by the existing `_fuse_ranked`, then
    merged pairwise by `_arrange_tiers` — a per-row rule, not a single installed-top threshold: an
    installed row is placed ahead of an external row only when its score is within
    `EXTERNAL_MARGIN` (0.08, a fixed constant, not env-configurable, pre-registered before the
    release evidence ran) of that external's; a clearly better external (by more than the margin)
    keeps its place, still marked external. `consult_candidates` is untouched. Query-time only
    (`_search_complement_on`, read live like `_row_origin_on`/`_blocked` — this server is
    long-lived). **Ships OFF by default** (v0.55.0 release evidence found the rule the dominant
    cause of the one precision bar the release did not clear; it stays pending a combined judgment
    with the keyword-trigger channel) — `SKILL_SEARCH_COMPLEMENT=1` turns it on;
    `SKILL_SEARCH_COMPLEMENT=0`/unset restores today's single mixed-tier query and pure-score order
    byte-identically. `findability.complement_rank`/`search_skills_rank` read the same
    `srv._search_complement_on()`, so the sweep and evaluation harness see exactly what
    `search_skills` serves.
  - **Findability sweep hook:** `build_index` launches a detached
    `python -m skill_search.findability --sweep` (`_launch_findability_sweep`) whenever a build
    actually changed the index (`embedded + deleted > 0`), from a fixed cwd (`Path.home()`), stdio
    silenced, fail-silent. `SKILL_FINDABILITY=0` disables it (default OFF in every test via
    `tests/conftest.py`, since the sibling `skill_search.findability` module is owned separately).
  - **Test hermeticity fix (unrelated to the items above, discovered while proving them):**
    `tests/conftest.py`'s autouse `_isolate_harness_roots` fixture pinned every non-Claude harness
    root but never Claude's own (`SKILL_DIRS`/`PLUGIN_GLOB`/`PERSONAL_ROOT`), so any unmocked
    `discover_skills()`/`build_index()` call — the one true end-to-end test included — silently
    walked the operator's REAL `~/.claude` catalog (measured: 1,830+ real `SKILL.md` paths on the
    dev machine). Now pinned to `tmp_path`-scoped defaults like every other harness; the e2e test
    itself now builds over a small fixture tree (also exercising the two trigger-phrase fixes
    above through the real embedder) instead of the whole machine, dropping its runtime from ~150s
    to under 1s and removing a live-machine race that could flip its incremental assertion.
  Not upstream: re-apply on re-vendor.

- **`findability.py` — new module (ADR-0074, v0.55.0, design plans/260927-1450-findability-at-the-root):**
  a whole new file, `skill_search/findability.py`, not a patch to any upstream file — it never
  needs re-applying on re-vendor, but it DOES depend on `hooks/scripts/enforcer.py` living
  beside this vendored tree (dynamically loaded, exactly as `scripts/calibrate_jev_gate.py`'s
  `load_enforcer` already does), so a re-vendor that changes this package's on-disk layout
  relative to `hooks/` would need `_load_enforcer`'s `parents[3]` root computation re-checked.
  `python -m skill_search.findability --sweep` measures whether each installed, non-catalog,
  claude-invocable skill can be found by its OWN words — a name-word probe (primary) in the
  `search_skills` SHAPE and a leave-one-out own-phrase score (secondary) in the enforcer's
  installed-only shape — and ratchets the result into `~/.claude/skill-concierge/findability.json`
  (`SKILL_FINDABILITY_PATH` overrides), throttled to one sweep per 10 minutes via a lock file,
  pinned to a fixed `~` cwd and the `claude` harness regardless of the caller's own environment.
  Owner URLs are derived the SAME malformed-value-tolerant way `index_owner.py` derives its OWN
  bind ports (`urlsplit(SKILL_QDRANT_URL).port or 6333`; `int(EMBED_SHIM_PORT) or 6363`), not
  `server.py`'s simpler whole-URL default, since this module talks to the owner directly. The
  engine's own `_scope_filter()` (server.py) and skill enumeration (`skills_discovery.py`) are
  reused, never re-derived by hand. `scripts/doctor.py`'s Findability row and
  `scripts/precision_eval.py`'s `--mode findability` (the pre-registered W/C/D/N/G evaluation
  harness) both reuse this module's `probe_token`/`document_frequency`/`name_word_rank`/
  `_installed_skills` directly rather than duplicating the name-word rule. `SKILL_FINDABILITY=0`
  (read by the engine's `build_index` hook, not by this module) disables the detached sweep
  launch entirely; doctor's row is always read-only regardless. Covered by
  `tests/test_findability.py` (ratchet math pure; the leave-one-out exclusion and the name-word
  rank query proven against a real ephemeral owner from `owner_factory`) and, at the repo root,
  `tests/test_findability_doctor.py` + `tests/test_precision_eval_sets.py`. Not upstream.

- **`server.py` `build_index` resets `_LLM_TRIG_CACHE` (v0.57.0, phase 3 of plans/261003-1601-jev-fit-matrix-trigger-filter-router-history):**
  `_llm_utterance_phrases` fills `_LLM_TRIG_CACHE` once per process and nothing reset it, so an
  in-process reindex (the MCP server's `reindex` tool) re-embedded the utterance corpus it read at
  first use, not the file on disk. After the trigger-filter backfill rewrites `triggers.json`
  that would re-embed the pre-backfill phrases. `build_index` now sets `_LLM_TRIG_CACHE = None`
  beside the existing `_CURATED_TRIG_CACHE = None`. Covered by
  `tests/test_llm_trigger_cache_reset.py`. Not upstream: re-apply on re-vendor.

- **`server.py` consult sieve flags `SKILL_CONSULT_SLOTS` and `SKILL_CONSULT_RRF` (plans/261003-1907-consult-sieve-recall-fixes, phase 2):**
  two query-time flags on `consult_candidates`, both default OFF and read on every call (like
  `SKILL_SEARCH_COMPLEMENT`); neither is in `scripts/engine_env.py`'s `ENGINE_ENV_KEYS`, because
  neither shapes a point. `SKILL_CONSULT_SLOTS=1` runs one installed-only (`must_not tier=external`)
  and one external-only (`must tier=external`) query per vector (vectors embedded once), reserves
  `max(1, round(CONSULT_INSTALLED_SHARE * top_n))` installed slots (a short tier lends its unused
  slots to the other), returns installed rows then externals, and adds `blocks: {installed, external}`
  counted after the blocklist filter. `SKILL_CONSULT_RRF=1` orders each tier by reciprocal-rank
  fusion (`_rrf_order`, k = `CONSULT_RRF_K`) instead of best raw score; `score` stays the best raw
  score. `CONSULT_INSTALLED_SHARE = 0.7` and `CONSULT_RRF_K = 60` are pre-registered plain constants,
  never tuned. `_fuse_ranked` and `search_skills` are unchanged; both flags off runs today's path.
  Deployment: the shared-venv resync (automatic on a plugin version bump, `bin/skill-search-mcp`, or
  `pip install --force-reinstall --no-deps vendor/skill-search`) plus an MCP restart; no reindex.
  Covered by `tests/test_consult_slots.py` and `tests/test_consult_rrf.py`. Not upstream: re-apply
  on re-vendor.

- **`index_owner.py` `/jev` relay serves Command Code too (ADR-0081, 2026-10-06):**
  the relay is now a small fixed table `JEV_DESTS` (`ts` = `api.typesafe.ai` `/v1/systemone`, `cc` =
  `api.commandcode.ai` `/provider/v1/systemone`), one URL path each: `POST /jev` stays TypeSafe, `POST /jev/cc` is
  Command Code. A path, not a header, picks the destination, so an owner that predates this change answers 404
  on `/jev/cc` and the hook calls Command Code directly; a Command Code key never reaches TypeSafe. One pool
  per destination; `_jev_alive` checks a pooled connection is still open before reuse; `_JEV_SEND_STALE` limits
  the single re-send to errors raised while WRITING onto a pooled connection, never after the whole request was
  sent (the old relay re-sent then and could bill twice); the User-Agent is `skill-concierge` (Command Code's
  Cloudflare front refuses Python's default, error 1010). `_jev_warm_loop` ticks every 30 s and, for a
  destination used in the last 30 minutes, keeps one open connection with a keyless GET (refused 401, nothing
  billed; a TCP+TLS-only connection is dropped within 15 s); a pooled connection idle over 180 s is replaced.
  Covered by `tests/test_owner_jev_relay.py`. Not upstream: re-apply on re-vendor.

- **`skills_discovery.py` + `server.py` OpenCode v2 roots (ADR-0085, 2026-10-08):**
  adds the eighth harness's discovery roots behind `SKILL_OPENCODE_ROOTS` (default ON,
  one-var revert): `~/.config/opencode/skills` (XDG_CONFIG_HOME-aware, `SKILL_OPENCODE_HOME`
  override) → scope `opencode-personal`, and `<cwd>/.opencode/skills` →
  `opencode-project:<dir>` — the exact ADR-0051 Cline pattern. `SKILL_DIRS`, `_scope_for_path`,
  `visible_scopes`, and `server.py` `_ORIGIN_HEADS` (`"opencode": "opencode"`) all grew the pair.
  OpenCode's compatibility reads of `~/.claude/skills` / `~/.agents/skills` change nothing on the
  index side (`personal` stays the Claude-root scope; the ADR-0042 `.agents` non-indexing rule
  holds) — invocability is decided session-side by the enforcer's `opencode` branch. The flag
  joins `scripts/engine_env.py`'s `ENGINE_ENV_KEYS` and is pinned in the plugin `.mcp.json`.
  Covered by `tests/test_opencode_adapter.py`. Not upstream: re-apply on re-vendor.

- **`skills_discovery.py` OpenCode concierge skills root (ADR-0089, 2026-10-09):** adds
  `OPENCODE_CONCIERGE_ROOT` = `<opencode home>/skill-concierge-skills` to `SKILL_DIRS` (behind the same
  `SKILL_OPENCODE_ROOTS` flag) and classifies paths under it as `opencode-personal`. The OpenCode installer
  copies the plugin's own skills there and registers the folder in `opencode.json` `skills`, because
  `~/.config/opencode/skills` is often a symlink to `~/.claude/skills`. Covered by
  `tests/test_opencode_adapter.py`. Not upstream: re-apply on re-vendor.

- **`skills_discovery.py` + `server.py` quieter reindex logs (2026-10-11):** a shadow-mode
  trigger-purity would-drop is now logged per phrase at DEBUG, and `discover_skills()` logs one INFO
  summary per pass (`trigger-purity shadow: N would-drop phrases across M skills`). The `--reindex` /
  `--rebuild` CLI path sets the `httpx` logger to WARNING, so each store request no longer logs an INFO
  line. Both had grown the background `auto-reindex.log` to 237 MB and `auto-flywheel.log` to 69 MB by
  2026-10-11 (the hooks now also rotate those logs, `hooks/scripts/selfheal.py` `rotate_log`). Index
  output is unchanged. Covered by `tests/test_discovery.py` (`test_purity_shadow_*`). Not upstream:
  re-apply on re-vendor.

- **`skills_discovery.py` + `server.py` Hermes Agent roots (ADR-0100, 2026-11-08):** adds the ninth
  harness's discovery roots behind `SKILL_HERMES_ROOTS` (default ON, one-var revert):
  `$HERMES_HOME/skills` → scope `hermes-personal`, `<cwd>/.hermes/skills` →
  `hermes-project:<dir>`, and the plugin shelf `$HERMES_HOME/plugins/<plugin>/skills/<name>/SKILL.md`
  → `hermes-plugin` (what `ctx.register_skill` serves as `<plugin>:<name>` without copying it).
  Two Hermes-specific shapes: (a) `discover_skill_paths()` runs the two-depth pass
  (`_glob_both_depths`) for `_HERMES_SHELF_DIRS` only, because Hermes groups skills into category
  directories the way a plugin cache does — every other harness shelf stays flat, and the tuple is
  derived so the vendored tests' single `monkeypatch.setattr(sd, "SKILL_DIRS", ...)` stays hermetic;
  (b) `_hermes_plugin_paths()` filters the shelf by `plugins.enabled` in `$HERMES_HOME/config.yaml`,
  read with a tolerant stdlib block scanner (`hermes_enabled_plugins()`) because there is no YAML
  dependency in the engine — an unreadable block means NO filter, the fail-open direction. `SKILL_DIRS`,
  `_scope_for`, `visible_scopes` and `server.py` `_ORIGIN_HEADS` (`"hermes": "hermes"`) all grew the
  pair. `SKILL_HERMES_ROOTS`, `SKILL_HERMES_HOME` and `SKILL_HERMES_CONFIG` join
  `scripts/engine_env.py`'s `ENGINE_ENV_KEYS` and are pinned in `.mcp.json`. Covered by
  `tests/test_hermes_adapter.py` (the adapter) and `tests/test_foreign_scope_completeness.py` (the
  scopes). Not upstream: re-apply on re-vendor.

- **`server.py` `get_skill` names the skill's folder and finds a moved skill (2026-11-27):** the
  returned text carries one `Skill folder:` line after the frontmatter, because `get_skill` is the only
  way to load an external-catalogue skill and its bundled `scripts/` and `references/` were unreachable
  without the path (13 skills moved into a catalogue lost them). A bare name that no skill has exactly now
  resolves to the one catalogue skill `<alias>:<name>` (frontmatter or folder name); two catalogues
  sharing it return an error naming both, and a blocklist entry on the qualified name still blocks.
  Covered by `tests/test_get_skill_folder.py`. Not upstream: re-apply on re-vendor.

- **`server.py` `_health()` survives an unreachable embedder (2026-12-08):** the provenance block
  called `current_embed_identity()` both in its `try` and in its `except`. That call needs a live
  embed whenever the vector size is not cached (`SKILL_VECTOR_SIZE` unset, fresh process), so with
  the embedder down the handler itself raised and `--health` ended in a traceback. The identity is
  now resolved once, inside the guard; on failure the block reports `{"current": null, "error": …}`.
  Covered by `tests/test_provenance.py`
  (`test_health_reports_an_unreachable_embedder_instead_of_raising`, store up and store down).
  Not upstream: re-apply on re-vendor.

- **`server.py` incremental reindex compares the whole payload (2026-12-08):** `_point_changed`
  looked at `content_hash`, `scope` and `provenance` only. A base point's `path` is not part of the
  hashed text, and a trigger point's hash covers its own phrase while the point also carries the
  skill's `description`, so both went stale for good: a plugin update that moved a byte-identical
  SKILL.md kept the old version folder as `path`, and an edited description never reached a trigger
  point whose phrase was unchanged. `_existing_points()` now reads each stored payload and keeps its
  digest (`_payload_digest`) as a fourth tuple element, and `_point_changed` takes the desired
  payload as an optional fifth argument and reports a mismatch. A drifted point is re-embedded once.
  Covered by `tests/test_incremental_reindex.py`. Not upstream: re-apply on re-vendor.

- **`skills_discovery.py` `orphaned_scopes()` + `server.py` `build_index` prune (2026-12-08):**
  `_prunable` deletes a point only when its scope is visible to the session, which protects another
  session's project skills. It also meant a scope nobody can see any more was never pruned: ADR-0031
  assumed "reindex prunes points whose scope is not visible" and `catalogs.py remove` promises it, but
  a removed alias drops out of `visible_scopes()` and its points stayed; so did the points of a
  deleted project root. `orphaned_scopes(scopes, project_volumes)` names the two cases that are safe
  to prune from any session, each on proof and never on a failure to find something:
  `catalog:<alias>` when the config can be read and no longer names the alias (an absent, unreadable
  or malformed config removes nothing), and `<harness>project:<root>` when `<root>` is missing from a
  its own volume, mounted. `build_index` records, for every project root it indexes, the mount point
  of its volume and the volume's identity (`volume_record()`: `volume_of()` + `volume_identity()`,
  written by `_record_project_volumes()` to `project-volumes.json` beside the manifests) and hands
  the record back in on the next run; a missing root counts only while a volume with that identity
  is mounted at that mount point, checked before and after the `os.stat`. The identity is the
  creation time of the volume's root plus its size, or the filesystem UUID from `/dev/disk/by-uuid`
  where no creation time is reported; never `st_dev`, which the next disk mounted reuses. An
  unmounted volume, another disk at the same mount point, a volume with no identity, a root with no
  record (or a mount-point-only record) and a permission error keep the points
  (docs/caveats.md §38). `build_index`
  adds those scopes to the set it hands `_prunable`. Harness scopes whose flag is off are deliberately
  NOT orphaned: two sessions with different flags would delete and re-embed each other's points.
  Covered by `tests/test_incremental_reindex.py`. Not upstream: re-apply on re-vendor.

- **`server.py` `build_index` deletes before it embeds (2026-12-08):** the `delete_points` call sat
  after the embed-and-upsert loop, so an exception from `embed_batch` (the embedder host
  unreachable; the live `auto-reindex.log` ends in exactly that on 2026-12-08) skipped it, and every
  skill removed from disk stayed searchable until a later run completed. Deletion needs no embedder
  and now runs first, as phase 1 of `build_index`: discovery, the desired point ids, the stored
  points, the prune set and `delete_points`, none of which calls the embedder. The dimension guard,
  `_ensure_collection()` and `current_embed_identity()` moved to phase 2, after the delete, and the
  `provenance` field is stamped on the desired payloads there; they each call `vector_size()`, which
  probes the embedder in any process that has not cached the size, so with them ahead of the delete
  a fresh process with the embedder down deleted nothing. A dimension mismatch therefore raises
  after the delete, not before. With `force=True` the order is the reverse on purpose: `vector_size()`
  is called before `delete_collection`, so a rebuild with the embedder down leaves the old index.
  Covered by `tests/test_incremental_reindex.py`
  (`test_a_deleted_skill_is_pruned_even_when_embedding_the_rest_fails`,
  `test_a_deleted_skill_is_pruned_when_the_embedder_is_down_from_the_start`,
  `test_a_rebuild_with_the_embedder_down_leaves_the_old_index_in_place`). Not upstream: re-apply on
  re-vendor.

- **`server.py` `search_skills` drops blank phrasings (2026-12-08):** the primary `query` was
  embedded unconditionally (only `extra_queries` were filtered), so `""` or whitespace produced a
  vector (the bare task prefix under an EmbeddingGemma model) and six arbitrary skills with scores.
  Blank phrasings are now dropped from the whole list, and a call left with none returns
  `{"error": …}` without an embed call, matching `consult_candidates`. Covered by
  `tests/test_search_inputs.py`. Not upstream: re-apply on re-vendor.

- **`server.py` `_Store._req` keeps the store's reason on an HTTP error (2026-12-08):** the client
  let `urllib`'s `HTTPError` through untouched, whose text is the status line only. The store (index
  owner or Qdrant) explains each refusal in `{"status": {"error": …}}`; `_req` now appends that to
  the exception's message and re-raises the same exception, so `collection_info`'s 404 branch and
  every other caller see the same type and code. Covered by `tests/test_store_errors.py`. Not
  upstream: re-apply on re-vendor.

- **On-demand catalog materialization + Orca bot parity (`skills_discovery.py`, `orca_bots.py`, `server.py`, 2026-12-15):**
  - `skills_discovery.py` auto-discovers `~/.claude/skills-ondemand` (`SKILL_ONDEMAND_ROOTS`, `SKILL_ONDEMAND_DIR`) alongside `~/.claude/skills/`, indexes Orca bot shelves (`SKILL_ORCA_ROOTS`: `orca-personal`, `orca-project:<dir>`), and provides `resolve_catalog_skill`, `materialize_catalog_skill`, and `dematerialize_catalog_skill` for atomic symlink materialization into personal or bot shelves.
  - `orca_bots.py` enforces strict Option B (`embeddinggemma-2:270m`, 768-dim — rejecting Qwen/BGE), reads `bot-profiles.json` + per-bot `.agents/skills`, audits `antigravity` / `claude` / `pi` fleet wiring (`audit_orca_fleet`), and applies deterministic role boosts (`apply_bot_role_ranking`).
  - `server.py` adds `bot: str | None` role ranking & Option B metadata to `search_skills`, `materialize` / `target_dir` / `bot` params to `get_skill`, and the `@mcp.tool() def materialize_skill(...)` tool.
  Covered by `tests/test_ondemand_materialization.py` and `tests/test_orca_parity.py`. Not upstream: re-apply on re-vendor.
- **Direct-CLI engine-env fallback, project-scoped catalog twin preservation, and shared-kit project visibility (`server.py`, `skills_discovery.py`, 2026-12-15):**
  - `server.py` loads unset `SKILL_*`/`TRIGGERS_MAX` settings from `~/.claude/skill-concierge/engine-env.json` (`SKILL_CONCIERGE_ENGINE_ENV`) via `_load_local_engine_env()` (`os.environ.setdefault`) so direct CLI calls (`skill-search --health`) resolve the same configured embedder as `bin/skill-search-mcp` and `scripts/engine_env.py`.
  - `skills_discovery.discover_skills()` excludes CWD-scoped project entries (`_project_scope_root(scope) is not None`) from `seen_real` catalog-twin suppression so a bot-local symlink into `~/.claude/skills-ondemand/` never hides or prunes the machine-wide `catalog:ondemand` point.
  - `skills_discovery.SKILL_DIRS` orders all machine-wide personal/managed roots ahead of all CWD-local project roots (matching the `personal -> project -> plugin -> catalog` contract) so a project copy (such as an Orca bot `.agents/skills/memory-recall`) never steals a later harness's personal skill (such as `cline-personal`) into a CWD-local project scope.
  - `server._scope_filter()` and `_indexed_names()` match local project-scoped skill names (`skills_discovery.local_project_skill_names()`) on non-external points, mirroring `enforcer._project_row_verdict()`'s shared-kit twin rule so sibling Orca bots sharing `.agents/skills/*` stay visible and not falsely dark when another bot owns the single Qdrant point.
  Covered by `vendor/skill-search/tests/test_engine_env_local.py`, `test_discovery.py`, and `test_incremental_reindex.py`. Not upstream: re-apply on re-vendor.
- **60s TTL cache on `_staleness_warning()` (`server.py`, 2026-12-21):** `_staleness_warning()` previously re-walked every `SKILL.md` on disk synchronously on every `search_skills()` / `consult_candidates()` call (~568 ms of ~638 ms p50 on 843 skills). Added a thread-safe monotonic-clock TTL cache (`_STALENESS_CACHE_TTL = 60.0`, keyed on `(str(META_PATH), _ENGINE_BUILD, tuple(str(p) for p in sd.SKILL_DIRS), sd.PLUGIN_GLOB)`) with a generation counter so concurrent invalidation cannot be overwritten by an in-flight scan, plus `invalidate_staleness_cache()` called from `_write_manifest()` and `reindex()`'s `finally` block. Errors still fail open (`None`) without poisoning the cache. Covered by `vendor/skill-search/tests/test_indexing.py`. Not upstream: re-apply on re-vendor.
- **Curated live `pstack-orca` source and Claude off-switch for the other plugin caches (ADR-0102, 2026-12-28):**
  - New `skill_search/pstack_orca.py`: resolver-driven, read-only, allowlisted external catalogue with a two-line fleet banner.
  - `skills_discovery.py`: `_catalog_skills()` and `visible_scopes()` include it; `materialize_catalog_skill()` refuses it; `_plugin_paths()` drops Claude-disabled plugins from every cache (`_cache_plugin_key`, `_without_claude_disabled`, `SKILL_PLUGIN_DISABLE_EVERYWHERE`); the `CLAUDE_OFF_SWITCH_EXEMPT` ids keep their Codex, OMP and ZCode copies, while Claude's own cache still drops a disabled one (`_installed_plugin_entries()`).
  - `server.py`: `get_skill` serves it from the live file under the banner; `build_index` never prunes it on a pass that yielded nothing; `_engine_build()` hashes `pstack_orca.py` too; `_disk_signature()` leaves the source out (`pstack_orca.left_out()`), so no search runs the resolver.
  Covered by `tests/test_pstack_orca.py`. Not upstream: re-apply on re-vendor.
- **Orca fleet audit counts the Claude plugin (2026-12-30):** `orca_bots.py` (`_plugin_provides_skill_search()`) treats a `claude` bot with no direct `skill-search` entry as covered when the enabled, installed `skill-concierge` plugin declares the server and the bot's profile does not list it in `direct_mcps`. Covered by `tests/test_orca_parity.py`. Not upstream: re-apply on re-vendor.
- **No `Fable` default and no `/tmp` from `pstack-orca` (2026-12-28):**
  - `pstack_orca.py`: the banner adds the stop-on-missing-config rule; `_REWRITES` and `sanitize_body()` rewrite `pstack-orca:arena` as served and refuse it when a rewrite target is gone or a `Fable` or `/tmp` mention sits outside them.
  - `server.py`: `_pstack_text()` serves through `sanitize_body()`; `_text_with_folder()` takes the text to wrap.
  Covered by `tests/test_pstack_orca.py`. Not upstream: re-apply on re-vendor.
