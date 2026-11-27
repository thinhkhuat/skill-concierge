# Architecture — the retrieval engine (Retrieve)

The **Retrieve** organ answers *which skill fits*. It is the vendored MIT engine
[`sowhan/skill-search`](https://github.com/sowhan/skill-search), living under
[`vendor/skill-search/`](../../vendor/skill-search/), with a handful of deliberate local
patches logged in [`vendor/skill-search/VENDORED.md`](../../vendor/skill-search/VENDORED.md).

> **Read `VENDORED.md` before touching the engine.** The local customizations (multi-vector
> retrieval, plugin-namespace self-prefix guard, body-derived triggers) are **direct edits to
> vendored source**. If upstream is ever re-vendored, they must be re-applied — the file is the
> checklist.

## Code default vs deployed config — do not confuse them

The engine's *code* defaults are upstream values; this *deployment* overrides all of them via
[`.mcp.json`](../../.mcp.json) and `setup.sh`. Both are stated here so the wrong default doesn't
propagate:

| Knob | Engine code default | **Deployed value** | Set by |
|------|---------------------|--------------------|--------|
| Embedding model | `BAAI/bge-small-en-v1.5` (384-dim, EN) | **`paraphrase-multilingual-mpnet-base-v2` (768-dim, multilingual)** | `.mcp.json`, the index owner's own `setdefault`, setup.sh |
| Vector store | HTTP store at `http://localhost:6333` (the embedded on-disk mode was deleted in vector-store Track B) | **the local index owner** (`python -m skill_search.index_owner`, no Docker; speaks the same Qdrant-compatible REST subset at `localhost:6333` — [ADR-0070](../../docs/adr/0070-local-index-owner-replaces-qdrant-and-docker-embed-shim.md)) | `.mcp.json` |
| `TOP_K` | 6 | **6** (`SKILL_TOP_K`, pinned explicitly) | `.mcp.json` |
| `SKILL_LLM_TRIGGERS` | `0` (off) | **`1` — the utterance layer is ON here** | `.mcp.json` |
| `TRIGGERS_MAX` | 12 | **16** (so utterances *add* slots rather than evict desc/body) | `.mcp.json` |
| Multi-vector, body-triggers | both ON in code | ON (not overridden) | code defaults |
| `SKILL_ROW_ORIGIN` (since `0.48.0`) | `1` (on) | ON (not overridden) — rows carry `origin`/`disabled_in` instead of `command` | code default |
| `SKILL_SYNCED_ROOTS` (since `0.48.0`) | `0` (off) | OFF (not overridden) — account-synced skills stay unindexed until every harness cache is ≥`0.48.0` | code default |

> **Do not read the code default as the deployed state.** `SKILL_LLM_TRIGGERS` is off in code but
> shipped **on** in [`.mcp.json`](../../.mcp.json) — the utterance layer is live in this deployment
> ([ADR-0026](../../docs/adr/0026-llm-utterance-trigger-layer.md)).

The multilingual model was chosen to fix EN-query → VN-skill misses (`VENDORED.md`). Concurrent
Claude sessions don't fight a single-process lock because the store is served by **one** local
index owner (`skill_search/index_owner.py`) rather than one embedded store per process; the owner
holds every collection's vectors in memory, persists them to one SQLite file, and speaks the same
Qdrant REST subset every existing caller already used — replacing the Docker `skill-search-qdrant`
container and the Docker warm embed shim with zero config changes anywhere
([ADR-0070](../../docs/adr/0070-local-index-owner-replaces-qdrant-and-docker-embed-shim.md);
`VENDORED.md`). See [ADR-0003](../../docs/adr/0003-embedder-and-vector-store.md) for the
embedder-model decision, which this did not change.

## What gets indexed — model-invocable `SKILL.md` only

Discovery is [`vendor/skill-search/skill_search/skills_discovery.py`](../../vendor/skill-search/skill_search/skills_discovery.py):

- `discover_skill_paths()` globs personal `~/.claude/skills/*/SKILL.md`, project
  `$CWD/.claude/skills/*/SKILL.md`, and installed plugin skills under
  `~/.claude/plugins/cache/**`. It deliberately scopes plugins to `cache/` (installed, invocable
  copies), **not** `marketplaces/**` (catalog checkouts would pollute the index with
  un-invokable skills). Since `0.24.0` ([ADR-0033](../../docs/adr/0033-dual-harness-codex-parity.md))
  the Codex roots `~/.codex/skills` and `~/.codex/plugins/cache/**` are walked too, under
  distinct `codex-*` scopes; `SKILL_CODEX_ROOTS=0` reverts.
- Both plugin caches are globbed at **two depths** — `skills/<skill>/SKILL.md` and
  `skills/<category>/<skill>/SKILL.md`. Before `0.25.0` only the flat form matched, so a plugin
  that groups its skills by category was silently unindexed (35 installed, invocable
  `mattpocock-skills` skills). Bounded to exactly one extra level, de-duplicated, and guarded
  structurally: a nested hit whose grandparent already matched the flat glob is that skill's own
  payload (`references/`, an example SKILL.md shipped as docs), not a sibling skill.
- `parse_skill()` requires valid `---` frontmatter, so **only model-invocable `SKILL.md` files
  are indexed** — built-in slash-commands are structurally excluded. This is [ADR-0001](../../docs/adr/0001-index-model-invocable-skills-only.md),
  and the reason the vendored eval scores near-zero here ([caveats §1](../../docs/caveats.md)).
- Dedup is first-writer-wins with personal → project → plugin → catalog precedence, and the
  Claude roots are visited before their Codex counterparts — so where `~/.codex/skills` is a
  symlink to `~/.claude/skills`, the pair collapses into one `personal` scope and
  `codex-personal` stays empty.
- Since `0.22.0` ([ADR-0031](../../docs/adr/0031-external-catalog-roots.md)), `discover_skills()`
  additionally folds in **external catalog roots** from the operator-owned
  `~/.claude/skill-concierge/catalog-roots.json` (absent file = feature off): each configured
  local directory is globbed one level deep, skills index as `<alias>:<dirname>` under scope
  `catalog:<alias>` with `tier: external` on every point (the enforcer excludes that tier from
  per-turn offers — search-only). Installed names always win collisions, and a catalog skill
  whose realpath matches an already-found skill (a promoted symlink) is suppressed.
- The embedded text per skill is `name \n description \n body`, with the body capped at 4000 chars.

### Plugin namespacing (`ck:worktree`, not `worktree`)

`_namespaced_name()` prefixes installed plugin skills with the plugin id derived from the cache
path (`cache/<marketplace>/<plugin>/<version>/skills/<skill>/`) → e.g. `ck:worktree`,
`skill-concierge:skill-search`. A **self-prefix guard** avoids `ck:ck:plan` when a skill's
frontmatter `name:` already carries the prefix (ClaudeKit ships `name: ck:plan`). Look skills up
**with** the prefix: `get_skill('ck:worktree')`. Personal/project skills keep their bare name.
See [caveats §5](../../docs/caveats.md).

## How `search_skills` ranks — three layers

Ranking and the trigger assembly live in [`server.py`](../../vendor/skill-search/skill_search/server.py);
the body-trigger **mining** and the purity lint (`_extract_body_triggers()`, `_is_impure_trigger()`)
live in [`skills_discovery.py`](../../vendor/skill-search/skill_search/skills_discovery.py).

### 1. Multi-vector MAX-pool trigger layer (ADR-0012)

Every skill gets **one `base` point** (name+desc+body) **plus one `trigger` point per intent
phrase**. At query time the engine calls Qdrant `query_points_groups(group_by="name",
group_size=1)`, so each skill collapses to its **single best-matching point** — a MAX-pool over
its phrase points. A skill scores by its *closest* phrasing to the query, not a blurred average.
This was validated at ~2.2× rank-1 separation with flat false-fire. See
[ADR-0012](../../docs/adr/0012-multi-vector-max-pool-retrieval.md).

### 2. Trigger phrases — utterance + description + body (ADR-0016, ADR-0026)

`_trigger_phrases()` builds each skill's phrase set, layered in QUALITY order and capped COMBINED at
`TRIGGERS_MAX` (default 12; the live deploy raises it to **16**):

- **Operator-curated first** (since `0.48.0`, [ADR-0058](../../docs/adr/0058-off-list-rule-exclusion-echo-row-provenance-synced-default-off.md)):
  `triggers-curated.json`, beside `SKILL_TRIGGERS` (no env var of its own), holds
  `{"<skill>": ["phrase", …]}` — phrases replayed from real routing misses, not generated, so they
  win the capped slots ahead of even the LLM layer. A malformed file fails open with one stderr
  line; absent file is byte-identical to before.
- **LLM-utterance-derived** next (`SKILL_LLM_TRIGGERS` — off in code, **on in this deployment**):
  the offline flywheel-generated natural-utterance phrases (EN+VN) for this skill, read from the
  `llm_triggers` block of `~/.claude/skill-concierge/triggers.json`. Highest register-match, so they take the capped
  slots first. Generated by the flywheel
  ([ADR-0027](../../docs/adr/0027-flywheel-first-class-multi-provider.md)); layered by
  [ADR-0026](../../docs/adr/0026-llm-utterance-trigger-layer.md).

  > ⚠ **`SKILL_TRIGGERS` must stay portable.** `.mcp.json` pins it as
  > `${HOME}/.claude/skill-concierge/triggers.json` (since `0.68.5`; before, one machine's absolute
  > path), and the engine expands `${HOME}` itself (`server.py` `_LLM_TRIG_PATH`), as do
  > `scripts/build_triggers.py` and doctor. Unset, the engine default is the same durable home path
  > (since `0.37.0`). A missing file degrades gracefully to description and body triggers.
- **Description-derived** next: split the description on sentence/clause boundaries, strip label
  prefixes (`Triggers:`, `Use when:`), keep phrases ≥ 3 words / 12 chars, dedup.
- **Body-derived** last (when `SKILL_BODY_TRIGGERS` is on — the default): phrases mined by
  `skills_discovery._extract_body_triggers()` from the skill body's **labeled decision sections**
  (`## When to Use`, `Triggers:`, `Use when:`, `Examples:`…). A section is read until the next
  header **or** a `Do NOT use`-style exclusion line, so negative bullets naming *other* skills
  don't leak in. Body triggers are mined from the **full** body (not the 4000-char-capped copy),
  deduped against the earlier phrases; the **combined** set (all three sources) is capped at `TRIGGERS_MAX`.

Effect on index size: total points rose **2231 → 3570 (+60%)** when body triggers landed — body
phrases fill slots the median description left empty (descriptions used ~3 of 12). See
[ADR-0016](../../docs/adr/0016-body-derived-trigger-points.md). Revert with `SKILL_BODY_TRIGGERS=0`
**and a reindex** (byte-identical to description-only).

**Trigger-purity lint (v0.14.0, H4, [ADR-0023](../../docs/adr/0023-trigger-purity-lint.md)).**
`_is_impure_trigger()` flags body-derived phrases that read as workflow **summaries** (a numbered
step, or a doing-verb + pipeline/workflow/report/steps object) rather than a triggering
**condition** — a process narration buries the real skill instead of matching user intent.
Controlled by `SKILL_TRIGGER_PURITY` (default `shadow`): shadow only *logs* would-drops and keeps
every phrase (index byte-identical). Each would-drop is a DEBUG line; a discovery pass logs one INFO
count (`trigger-purity shadow: N would-drop phrases across M skills`), so set the `skill_search` logger
to DEBUG to review the list; `active` actually drops them, but needs a **full** reindex —
an incremental one would leave unchanged skills with their old unfiltered phrases, a mixed index;
`off` skips the check. Ships shadow-only at v0.14.0 — inert until someone reviews the logged
would-drops and flips it to `active`.

### 3. Query fanout / `extra_queries` fusion (ADR-0017 companion)

`search_skills(query, extra_queries=None)` lets the **caller** pass 2–3 phrasings of the same
intent. The server embeds `[query] + extra_queries`, runs one grouped query per phrasing, then
MAX-pools **across the query sets** — each skill keeps its single best score across all phrasings.
A skill that one phrasing buries can be surfaced by another. With a single query this is identical
to plain top-k. This is the pull-side companion to the enforcer's widened offer menu
([ADR-0017](../../docs/adr/0017-enforcer-gate-thresholds-v2-widen-offer-menu.md)).

## The index itself — incremental, drift-aware

`build_index()` is **incremental by default**: each point stores a `content_hash`; only changed
skills re-embed and orphaned points are deleted. `force=True` (`reindex(force=True)` / `--rebuild`)
drops and recreates the `claude_skills` collection (COSINE distance). Embed+upsert runs in batches
(`EMBED_BATCH=64`) because a single upsert of the full multi-vector point set overflows Qdrant's
33 MB request limit. A **per-project** manifest at `~/.cache/skill-search/index_meta-<md5(PROJECT_ROOT)[:8]>.json`
records the signature/model/dim so `health` can detect an embedder swap or a stale index (it was a
single shared `index_meta.json` before v0.19.0 — see [scoping](#multi-session-index-scoping--installed-plugin-filter-v0190-adr-0028)).

**Staleness is surfaced, never silent:** when skills change on disk after the last index build,
`search_skills` returns an in-band `warning` and `health` reports `degraded`. This matters because
once skills are set to `name-only` (see [operations.md](../operations.md#configuration-files)),
the retriever is the **sole** discovery path — a stale index hides skills. Staleness now self-heals
via the SessionStart `auto_reindex` hook ([ADR-0014](../../docs/adr/0014-sessionstart-index-self-heal.md),
[caveats §6](../../docs/caveats.md)) — which since **v0.16.1** forwards the trigger-layer env to the
detached rebuild so the background reindex no longer prunes the utterance points (deploy detail in
[operations.md](../operations.md#runtime-governance-flags)).

**The staleness *detector* itself was chronically wrong until v0.14.1.** `_disk_signature`
fingerprinted `(path, mtime)` while `build_index`'s reindex-skip check fingerprints content — so any
mtime-only event (a `/plugin update` re-materializing cache dirs, a re-clone, a bare `touch`) tripped
"stale" forever even though nothing had actually changed, and scanning **every** cached plugin
version (852 paths) dwarfed the ~530 deduped skills actually indexed. `_disk_signature` now
fingerprints the **same** content signal reindex skips on, so the two finally agree.
([ADR-0024](../../docs/adr/0024-staleness-detector-content-not-mtime.md).)
### Multi-session index scoping & installed-plugin filter (v0.19.0, ADR-0028)

Concurrent Claude Code sessions each run their own MCP server against **one shared Qdrant
collection**. Before v0.19.0, `SKILL_DIRS[1]` was `Path.cwd()/.claude/skills`, so every session saw
a different skill set and `build_index()` deleted any indexed point absent from *its* view — one
project's reindex silently wiped another project's points (last writer won, forever, on a 30-minute
hook throttle). The index also described every cached plugin version, not just the installed one.

**Fix:** every indexed point now carries an owning **`scope`** (`personal` | `plugin` |
`project:<root>`, plus `codex-personal` | `codex-plugin` | `codex-project:<root>` since
[ADR-0033](../../docs/adr/0033-dual-harness-codex-parity.md), `catalog:<alias>` since
[ADR-0031](../../docs/adr/0031-external-catalog-roots.md), each other harness's own `-personal`/
`-plugin`/`-project:<root>` scopes, and `claude-synced` since
[ADR-0058](../../docs/adr/0058-off-list-rule-exclusion-echo-row-provenance-synced-default-off.md)
(Claude account-synced skills, default OFF)). `_prunable()` deletes **only** within `visible_scopes()`, and `search_skills` /
`_indexed_names` filter results to them. A reindex from a foreign CWD reports `deleted: 0` and
leaves all foreign project points intact. Separately, `_installed_plugin_roots()` reads Claude
Code's own `installed_plugins.json` + `enabledPlugins` so only the installed, enabled plugin version
is indexed (548 → 427 skills, nothing invocable lost) — note it reads the **user** settings file
only, so a plugin enabled just for one project is dropped here and its sibling-harness twin wins
the name; the enforcer compensates at query time
([ADR-0034](../../docs/adr/0034-cross-harness-offer-isolation.md)), because a machine-global index
must not encode a per-project fact. `name`, `tier` and `scope` all carry keyword payload indexes
so the enforcer's hot-path filters are exact lookups rather than scans over ~25k points. The
per-project manifest is now
`index_meta-<md5(PROJECT_ROOT)[:8]>.json` so sessions no longer overwrite each other's staleness
stamp. Both filters **fail open** (unreadable manifests → unfiltered cache + warning); `SKILL_PLUGIN_FILTER=0`
reverts the plugin filter. See [ADR-0028](../../docs/adr/0028-multi-session-index-scoping-and-installed-plugin-filter.md).

## The five MCP tools (exact behavior)

| Tool | Signature | Returns |
|------|-----------|---------|
| `search_skills` | `(query, extra_queries=None)` | JSON `{query, results:[{name, description, score, origin?, disabled_in?, path?}], note?, queries?, warning?}` — since `0.48.0` ([ADR-0058](../../docs/adr/0058-off-list-rule-exclusion-echo-row-provenance-synced-default-off.md)) rows drop `command` and gain `origin`/`disabled_in` + one response `note`; `SKILL_ROW_ORIGIN=0` restores `{name, command, description, score}` exactly |
| `consult_candidates` | `(queries, top_n=20)` | the deliberated-consult sieve ([ADR-0049](../../docs/adr/0049-consult-deliberation-layer.md)): one query per sub-goal (up to 5), MAX-pooled over the whole index, installed and external rows alike, capsule dossiers attached when the corpus has them; `top_n` is clamped to 40; `SKILL_CONSULT=0` disables it |
| `get_skill` | `(name)` | the skill's full SKILL.md text, with a `> Skill folder:` line naming where its bundled files live; O(1) lookup via index payload, disk-walk fallback for skills added since last reindex; a bare name also finds a catalogue skill (`demo` → `<alias>:demo`) when no skill has that exact name; `{"error":…}` if absent or if two catalogues share the bare name |
| `reindex` | `(force=False)` | `{indexed, points, embedded, deleted, skipped, collection}` — incremental unless `force` |
| `health` | `()` | embed probe + Qdrant reachability + indexed count + `dark_skills` (on disk, not indexed) + `stale_points` (indexed, deleted from disk) + dim guard + manifest freshness; `status: ok|degraded` |

CLI entrypoint `skill-search` (`server.main()`): no args → MCP stdio server; `--reindex`
(`--force`) / `--rebuild` / `--health` for ops.

## What to watch when changing this area

- **Switching the embedding model requires a full rebuild** — a collection built at one dim can't
  accept another dim's vectors; `build_index` raises telling you to `force=True`.
- **fastembed must stay pinned at 0.8.0** across the index owner's `/embed` and the index build —
  0.5.1 switches to CLS pooling and silently mismatches the 0.8.0-built index (retrieval degrades
  with no error).
- **Never run the upstream `generate_overrides.py`** — it targets the wrong settings file with a
  2-item keep-on default and nukes the curated allowlist ([caveats §2](../../docs/caveats.md)).
- **`enrich_index.py` was retired** (archived out of the repo with `multivector_experiment.py`,
  2026-09-26). It was single-vector-era
  (centroids trigger phrases into one vector) and cannot address the multi-vector index; the first
  utterance-layer attempt via it correctly aborted on the embed-parity gate. Utterance and body
  phrases are added as NEW MAX-pool points via the indexer instead ([ADR-0026](../../docs/adr/0026-llm-utterance-trigger-layer.md)).
- **The vendored `eval/` is a smoke-test, not a quality bar** ([caveats §1](../../docs/caveats.md)).
- **Engine patches are direct source edits** — re-apply from `VENDORED.md` if re-vendored, and
  redeploy by rebuilding the stable venv (`setup.sh`) + a reindex, not just editing the source.
  This is the **stale-engine trap** — see [operations.md](../operations.md#the-stale-engine-trap-post-update).

Related tests: [`vendor/skill-search/tests/`](../../vendor/skill-search/tests/) (`test_discovery.py`,
`test_indexing.py`, `test_fusion.py`). Run them after any engine edit.
