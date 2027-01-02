# Changelog

All notable changes to **skill-concierge**. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); this project is pre-1.0 and evolving.

## [Unreleased]

### Fixed

- **The release smoke no longer fails on an uninstalled harness.** A harness whose CLI is not on PATH (`dsh`
  since 2026-12-19) reports NOT INSTALLED and does not block; `--strict` still blocks on it, and a run with such
  a row and no PASS fails. An installed harness that breaks is still FAIL.
- **`doctor` no longer warns that plugin-covered Claude bots are missing `skill-search`.** The Orca fleet check
  counts the enabled, installed `skill-concierge` plugin, which the fleet sync relies on instead of writing a
  direct `.orca/bot-tools.json` entry.
- Wording: the smoke docstring names all four passing bands, `VENDORED.md` limits the `palate@palate` exemption
  to the Codex, OMP and ZCode caches, and [caveats §30](docs/caveats.md) notes the symlinked-`~/.cline` case.
- **`get_skill` no longer serves a `Fable` default or a `/tmp` path from `pstack-orca`.** In
  `pstack-orca:arena` the runner and cross-judge defaults give way to an instruction to read
  `~/.config/pstack-orca/models.json` and stop with an error if it or the role is missing, `Fable`
  is removed as a fallback family, and candidates go under `$ORCA_CHAT_SCRATCH_DIR`. If upstream
  rewords a rewritten sentence, or names `Fable` or `/tmp` elsewhere in that file, `get_skill`
  refuses the body until the rewrites are updated. The fleet banner on every `pstack-orca` body now
  also says: no default may lead to `Fable`, a missing config or role stops with an error, sibling
  skills are loaded with `get_skill`, and nothing is written under `/tmp`. The other 50 bodies are
  otherwise as upstream wrote them, and nothing upstream is edited.

## [0.79.1] - 2027-01-02

### Fixed

- **Model-aware `0.10` fits floor for Gemini Decision 2 (`9e4e919`, item 3087).** Gemini Decision 2
  rates `fits` lower than the models the `0.30` floor was calibrated on. The enforcer (`9e4e919`),
  `scripts/consult_fit.py`, and `scripts/calibrate_jev_gate.py` now reuse
  `enforcer._jev_fits_floor(model)` on the answering model reported in the response (not config):
  `0.10` for `gemini-decision-2` (including provider-prefixed and dated snapshot ids) and `0.30`
  for every other model or none. An explicit `ENFORCER_JEV_FITS_FLOOR` still applies to all models.
  `scripts/consult_fit.py` checks each `fit::` key's answering model across batches;
  `scripts/calibrate_jev_gate.py` records `rmodel` on replay/gate calls (without changing `call()`'s
  4-tuple contract), uses `rmodel` in `decide_rec` and `policy`, and prints the actual floor(s)
  applied.
- **`scripts/calibrate_jev_gate.py` now finds `jev_client` when loaded standalone.** Added its
  own `scripts/` directory to `sys.path` before importing `jev_client`, matching `consult_fit.py`.
- **The release smoke no longer fails Cline as "not a trusted folder".** `scripts/smoke.py` now puts
  Cline's throwaway folder under Cline's own home (`CLINE_DIR`, else `~/.cline`), which Cline trusts
  by itself. The smoke adds no trust entry and does not set `CLINE_TRUST_WORKSPACE`.
- `AGENTS.md` names the `palate@palate` exemption from the Claude plugin off-switch.

## [0.79.0] - 2026-12-28

### Added

- **Curated live `pstack-orca` source ([ADR-0102](docs/adr/0102-live-pstack-orca-source-and-claude-disable-everywhere.md)).**
  24 principles, 10 playbooks and 17 workflows of the live Orca plugin are searchable as
  `pstack-orca:<name>`, read in place through `~/.local/bin/pstack-orca-root`. Nothing is copied or
  linked; `get_skill` prepends a two-line fleet banner and `materialize_skill` refuses them. A
  missing or failing resolver logs one line, keeps the indexed rows and never breaks search.
  `scripts/recommend_for_brief.py` hands out no file path for them.
  `SKILL_PSTACK_ORCA=0` (set machine-wide) removes it. **Needs a reindex after install.**
- **A plugin switched off in Claude also leaves the Codex, OMP and ZCode plugin caches.** `pstack@pstack-claude`
  kept returning through the Codex cache. This also drops it from semantic search under Codex,
  where it is still enabled. `palate@palate` is exempt. `SKILL_PLUGIN_DISABLE_EVERYWHERE=0`
  restores the old rule.

- **Antigravity `PreInvocation` hints hook (`hooks/scripts/agy_preinvocation.py`).** Lightweight
  fail-open hook for new user turns (`invocationNum == 0`, locked dedup state under
  `~/.local/state/skill-concierge/agy-seen`). Queries the Option B embedder (768-dim) and Qdrant
  within `TOTAL_BUDGET_S=1.000` (raised from 400 ms in `be2e0be`), supports `--harness pi` with
  caller-supplied `coreSkills` filtering when `harness != "agy"` (`7422e68`), and omits raw prompts
  from the ledger (logs `q_len` + 12-char `q_hash` only; `ee00858`, which also isolates test ledger
  env). Shipped across `6ca2d33`, `c28640c`, `ee00858`, `be2e0be`, and `7422e68`.
- **Antigravity `PostToolUse` follow-through hook (`hooks/scripts/agy_posttooluse.py`, `40b79bb`).**
  Fail-open hook matching `call_mcp_tool` strictly on `skill-search` servers (including
  plugin-prefixed names such as `bot-mcps_skill-search`) for `search_skills`, `consult_candidates`,
  `get_skill`, and `materialize_skill`. Appends `harness="agy"` rows (`ev="search"|"consult"|
  "get_skill"|"materialize"`) via `hooks/scripts/ledger.py` with zero raw prompt, query, body, or
  result content.
- **Pi extension adapter (`adapters/pi/skill-concierge.ext.ts`, `7422e68`).** Fail-open adapter
  wiring `before_agent_start` (bounded async spawn of `hooks/scripts/agy_preinvocation.py --harness
  pi`, `1500 ms` timeout / `250 ms` kill grace, hidden `customType: "skill-concierge"` message, zero
  raw prompt leakage) and `tool_result` (`mcp__skill_search__*`, including codemode-nested calls,
  appending `harness="pi"` rows with zero raw prompt, query, body, or result content). See
  [`adapters/pi/README.md`](adapters/pi/README.md).
- **Backup-first Claude plugin cache refresh script (`scripts/refresh_claude_cache.sh`, `45f4435`,
  `9561e19`).** Read-only dry run by default; `--apply` archives `installed_plugins.json` and the
  live cache directory to `~/_ARCHIVE/` (`0700` dir / `0600` files, explicit `SHA256SUMS`), runs
  `adapters/claude-code/install.sh` with a same-version `adapters/lib/sync.sh` + `safe_write.py`
  export fallback when drift or a stale `gitCommitSha` remains, and verifies post-apply hashes.
  Non-blocking Validator P2 follow-up is tracked as `R&D #864` (Planned).

### Changed

- **The hook's direct TypeSafe call now sends `jev-1.16.0`.** `JEV_DIRECT_TS_MODEL` was
  `jev-1.14.0`. The hook makes that call only when jevd's ladder is unavailable. A model named by
  `ENFORCER_JEV_MODEL` or by an `ENFORCER_JEV_BENCH` entry still wins over the constant.

### Fixed

- **`skill-search --health` reports an unreachable embedder instead of crashing.** In a process with
  no cached vector size (every CLI `--health`, which is how doctor asks), the provenance check needed
  a live embed, raised when the embedder was down, and raised again inside its own error handler. The
  command printed a traceback and no report. It now returns `degraded`, names the embedder, and sets
  `embedder_provenance.current` to `null` with the error beside it.
- **Doctor names the exception when `--health` crashes.** The "Retrieval health" row showed the first
  200 characters of the engine's stderr, which for a traceback is the header and a file path. It now
  shows the last line, where Python puts the cause.
- **An incremental reindex repairs a stale path or description.** A point was rewritten only when its
  embedded text, scope or embedder changed. A plugin update that moved a byte-identical SKILL.md to a
  new version folder therefore left the old `path` in the index, and a trigger point kept the skill's
  old `description` whenever its own phrase had not changed. The reindex now compares the whole stored
  payload. Measured on the live index before the fix: 63 plugin skills pointing at a deleted version
  folder and 250 trigger points with an outdated description. The next reindex re-embeds those points
  once; reading the existing points costs about 0.3 s more on 45,546 points.
- **A reindex prunes the points of a removed catalog and of a deleted project.** `catalogs.py remove`
  has always said the alias's points "prune at the next reindex", but the prune rule only deleted
  points in a scope the session can see, and removing the alias makes its scope invisible. The same
  held for a project folder that was deleted (a removed worktree): its points stayed for good.
  A reindex now also prunes a `catalog:<alias>` scope once a readable `catalog-roots.json` no longer
  names the alias, and a `…project:<root>` scope once `<root>` is missing from a volume that is
  mounted. Both need proof: an alias the config still names keeps its points while its folder is
  missing, an absent or unreadable config removes nothing, and a project keeps its points while its
  drive is away, while another disk is mounted in its place, while nobody recorded which volume it
  was on, or while its folder cannot be looked at. The reindex records each project root's volume,
  its mount point and an identity that survives a remount, in
  `~/.cache/skill-search/project-volumes.json` ([caveats §38](docs/caveats.md)).
- **A deleted skill leaves the index even when the embedder is down.** The reindex deleted points only
  after it had embedded every changed one, so a single failed embed call skipped the deletion and the
  skill stayed in search results until a later run succeeded. Deletion now runs first, before
  anything asks the embedder: a fresh process (`--reindex`, `doctor --fix`, the session-start
  reindex) used to ask it for the vector size before deleting, so an outage still stopped the run
  with nothing deleted. A full rebuild (`--rebuild`) is the opposite case: it now asks the embedder
  before it drops the collection, so an outage leaves the old index in place.
- **`search_skills` refuses a blank query.** An empty or whitespace-only query was embedded like any
  other and its nearest skills came back ranked and scored as if they answered something. A blank
  phrasing is now dropped, and a call with no phrasing left returns an error, as `consult_candidates`
  already did.
- **A refused store request says why.** The engine raised the bare HTTP status when the index owner
  refused a request, so a search made after an embedder change and before the rebuild failed with
  "HTTP Error 400: Bad Request". The error now carries the owner's own reason, for example
  "Wrong input: Vector dimension error: expected dim: 768, got 384".
- **`scripts/recommend_for_brief.py` filters cross-harness foreign skill roots by default (`0e63c83`,
  `c3ea89b`).** Excludes `.hermes`, `.omp`, `.codex`, `.opencode`, `.cline`, `.cursor`, `.zcode`,
  `.dsh`, `.ohdsh`, `.commandcode`, and `~/.config/opencode` by default while preserving native Orca
  bot `.agents/skills` shelves labeled `zcode-project:`. Pushes exact foreign scopes into Qdrant
  `must_not` filters with candidate limit `max(40, top_k * 8)` (asserted in `c3ea89b`), prefers
  native paths over foreign duplicates, and adds `--include-foreign` as the explicit opt-in.

## [0.78.0] - 2026-11-27

### Added

- Doctor's "SessionStart trigger" row warns when the short trigger file is missing, empty or has lost
  its pointer to the full order, which `doctrine.py` would otherwise cover up by injecting the full
  order.

### Changed

- **SessionStart injects a short trigger, not the whole standing order** (ADR-0101): about 1,250
  characters instead of 4,839. The full order is unchanged in `hooks/doctrine/skill-first.md`, and the
  trigger names its path and when to read it. `SKILL_DOCTRINE_SHORT=0` restores the old injection.
  The enforcer, blocklist guard and exclusion echo are unchanged. New telemetry epoch.

### Fixed

- **A reconcile keeps the values it never writes.** `apply-overrides.py` used to drop any
  `skillOverrides` entry whose name discovery does not manage, so it would have deleted the 52
  `anthropic-skills:*` entries switched `off` and turned those skills back on. Any value other than
  `on` or `name-only` (`off`, `user-invocable-only`) now survives, and `apply-overrides` and doctor
  count them as `/ N owner-set`. Such an entry is never pruned, also after its skill is uninstalled;
  remove it by hand.
- **Old copies of the overrides self-heal can be held back for good.** The hook now throttles on
  `.auto-overrides-stamp-v2`. A session that was already running keeps its old plugin path until it
  restarts, and the applier up to 0.77.0 deletes the entries it does not manage. On a machine that
  has such copies, give `~/.claude/skill-concierge/logs/.auto-overrides-stamp` a far-future mtime and
  leave it there: old hooks then never reconcile, and this release is not affected. Delete it only
  once no copy older than 0.78.0 is on disk or in a running session. `scripts/smoke.py` seeds both
  names, so a smoke run cannot let an old copy through. See [caveats §37](docs/caveats.md).
- **`get_skill` names the skill's folder and finds a catalogue skill by its bare name.** The reply now
  starts with `> Skill folder:`, so a skill loaded this way can find its bundled scripts. `demo`
  resolves to `<alias>:demo` when no skill has that exact name; two catalogues sharing it return an
  error naming both, and a blocklist entry on the qualified name still blocks.

- **Command Code is held to the full smoke gate again.** Its advisory entry existed for a provider
  refusal, not a code one: the configured model was refused before any turn started (`403
  meta/muse-spark-1.3-contributor … not available in your region`). The default model is now
  `deepseek/deepseek-v4.1-flash` at `max` effort, the same check writes `offer` and `search` rows
  stamped `commandcode`, and `smoke.DEFAULT_ADVISORY` is back to `hermes` alone.

## [0.77.0] - 2026-11-08

### Added

- **Hermes Agent is the ninth harness (ADR-0100).** A Hermes **user plugin**
  (`adapters/hermes/plugin/`, `plugin.yaml` + `register(ctx)`) carries every Claude Code gate:
  `pre_llm_call` on the first turn injects the SKILL-FIRST order, on every turn runs the enforcer
  and writes the turn row; `pre_tool_call` turns a blocklisted skill into Hermes's
  `{"action": "block"}` before it executes; `post_tool_call` logs skill loads in the Skill lane;
  `transform_tool_result` appends the skill's own "not for" lines to the body it just read (Hermes
  discards a `post_tool_call` return, so the echo needs the transform surface); `on_session_start`
  fires the self-heal batch. Verified live: a real `hermes chat` turn wrote `turn`, `offer`
  (band `offer`, Jev whole-shelf, n=504), `auto` and `search` rows, all stamped `harness: hermes`.
- **Two Hermes discovery roots behind `SKILL_HERMES_ROOTS` (ADR-0100).** `hermes-personal`
  (`$HERMES_HOME/skills` — its own category tree on this machine, **not** a symlink to
  `~/.claude/skills`) and `hermes-plugin` (`$HERMES_HOME/plugins/<plugin>/skills/<name>/`, what
  `ctx.register_skill` serves as `<plugin>:<name>`); both need the two-depth scan Hermes's category
  dirs require. 83 shelf skills and the plugin shelf became retrievable on the first reindex. The
  plugin shelf is filtered by `plugins.enabled`, read with a tolerant stdlib scanner (no YAML
  dependency in the engine), so a disabled plugin's skills stay out exactly as a disabled Claude
  plugin's do. `SKILL_HERMES_ROOTS=0` reverts byte-identically.
- **`adapters/hermes/install.sh`** — symlinks the plugin at this checkout (never a copy; a previous
  copy is archived under `~/_ARCHIVE/`), runs `hermes plugins enable` (idempotent, hot-reloads the
  hooks into a running gateway), and writes both config values through `hermes config set` rather
  than editing `config.yaml` (Hermes's own invariant: a stray indent breaks the live gateway).
  Verified lossless on a 71-key config.
- **Doctor's `Hermes integration` row and a `hermes` smoke row** (`hermes -z`), so the harness is
  held to the same live release proof as every other one (ADR-0090) — as an **advisory** entry
  (`smoke.DEFAULT_ADVISORY`): `hermes` is a client of the running gateway daemon, so its hooks write
  to the gateway's own ledger and the run's private folder never sees the rows. The enforcement is
  proven live (a real turn wrote `turn`, `offer` with the Jev whole-shelf ranking, `auto` and
  `search`, all stamped `harness: hermes`); the isolation model is what does not transfer. The
  list is a FLOOR the environment can only add to (`smoke.DEFAULT_ADVISORY`): a stale
  `$SMOKE_ADVISORY` on a machine can no longer un-waive a harness the repo knows cannot be proven
  there. `--strict` restores the hard gate. Command Code joins it for a provider refusal, not a
  code one: `403 … meta/muse-spark-1.3-contributor … is not available in your region`.

### Fixed

- **An MCP server that connects is not an MCP tool the model can see.** Measured live 2026-11-08:
  `hermes mcp test skill-search` discovered all 5 tools while a real `hermes chat` turn answered
  "`mcp_skill_search_search_skills` … is not available" and spent 44 s flailing. On a profile that
  enumerates a surface's tools, a server's tools stay invisible until `mcp-skill-search` joins
  `platform_toolsets.<surface>`. The installer now extends every surface that already carries an
  `mcp-<server>` entry, and doctor fails the row when no surface carries it.
- **`check_mcp_env_parity.py`'s status line named a fixed harness list** and would have gone stale on
  the ninth adapter; it now derives the list from its own `DESCRIPTORS`.

## [0.76.4] - 2026-11-07

### Fixed

- **The launcher and `engine_env.py` now agree on which keys pass and which source wins
  (ADR-0099).** Two defects an independent audit found in v0.76.3, both real:
  **(a)** the launcher filtered keys by shell-name SHAPE, so a non-engine key (`FOO=bar`)
  reached the engine from the launcher while `engine_env.py` dropped it — two consumers of
  one file admitting different keys. It now reads `ENGINE_ENV_KEYS` from that one file.
  **(b)** a `.mcp.json` value arrives in the launcher's `os.environ` already, so treating
  "anything in the environment" as an explicit export let a shipped descriptor default beat
  the machine-local file — the exact split-brain ADR-0099 exists to close, in the opposite
  direction from `engine_env.py`. The launcher now reads `.mcp.json` and counts a value that
  MATCHES it as a descriptor default, so only a genuinely different export wins. Latent until
  now only because the two files hold identical values for the keys they share; editing the
  model in `engine-env.json` — the natural swap — would have split them.
  `vendor/skill-search/tests/test_launcher_engine_env.py` covers both, plus the fail-open
  contract and the Unicode-key case; each test was confirmed to fail with its fix reverted.
- **Two engine patches that shipped without a `VENDORED.md` entry are now recorded**
  (AGENTS.md requires every direct edit to the vendored engine be listed, or a re-vendor
  drops it silently): the EmbeddingGemma-2 task-instruction prefixes (`fa9f1fa`, which is
  index-shaping and needs a rebuild to deploy) and the embedder-as-a-real-config-switch fix
  (`e23345a`).

### Changed

- **Documentation corrected where it disagreed with the code.** ADR-0098's cost line
  multiplied a 128-document probe's latency by the whole corpus and called the result the
  full build's duration (33.4 min, not the measured 20.2 min at 26.4 ms/doc). Three documents
  named a health key `provenance.current` that does not exist; it is
  `embedder_provenance.current`. ADR-0099's "precedence matches exactly" was false when
  written and is true only as of this release.

## [0.76.3] - 2026-11-07

### Fixed

- **The MCP launcher can no longer be stopped by a malformed `engine-env.json` (ADR-0099).**
  The loader filtered keys with Python's `str.isidentifier()`, which accepts Unicode: a key
  like `ÉCOLE` passed the filter, the block emitted `export ÉCOLE=x`, and bash answered
  "not a valid identifier" — which under `set -euo pipefail` aborted the whole launcher,
  the exact opposite of the fail-open behaviour ADR-0099 promises. Found by an independent
  audit, not by the author. The filter now matches a POSIX shell name exactly
  (`[A-Z_][A-Z0-9_]*`, ASCII only) and the `eval` is itself guarded, so a config file can
  never be the reason an MCP server fails to start. Verified end to end: the real launcher
  completes an MCP initialize handshake under a config file containing `ÉCOLE`, `bad key`,
  `1NUM` and an empty value, and still loads all four real keys from a healthy file.

### Changed

- **Two documents corrected where the shipped code had moved past them.** The provenance
  plan read "Status: sketch chosen, pre-implementation" although every done-condition was
  met, and its open questions were resolved; the verification report still asserted the
  index was Mac-built "live right now" and listed three questions that had since closed.
  `vendor/skill-search/VENDORED.md` also claimed `SKILL_EMBED_TOKEN` "joins ENGINE_ENV_KEYS
  so every reindex path forwards it" — true of the list, false in effect, since the key is
  deliberately kept out of `.mcp.json` and the list only forwards what that file or the
  process already carries. All three now state what is true, with the history kept.

## [0.76.2] - 2026-11-07

### Fixed

- **The MCP launcher now reads the machine-local engine file, so a restarted session lands
  on the configured embedder (ADR-0099, docs/caveats.md §34).** 0.76.1 fixed every path that
  runs through `scripts/engine_env.py` — the SessionStart reindex, the flywheel, doctor,
  setup — but not the query server. `bin/skill-search-mcp` takes its settings from
  `.mcp.json` plus whatever the parent process exported, and `.mcp.json` cannot carry
  `SKILL_OLLAMA_URL` or the bearer token (ADR-0097). Measured across three freshly restarted
  sessions: two launched with neither variable and fell back to `http://localhost:11434`,
  while the third embedded on the GPU host. All three looked healthy, because retrieval works
  either way and the index is uniform — nothing distinguished them. The launcher now loads
  `~/.claude/skill-concierge/engine-env.json` before `exec`, with an explicitly exported
  variable still winning, matching `engine_env.py`'s precedence exactly. The parse runs in an
  isolated Python with an inline program, restricted to uppercase-identifier keys with
  non-empty string values, and fails open so a bad file can never block MCP startup.
  Verified by driving the real launcher over stdio in an empty environment: `health` reports
  `embedder_provenance.current` as the GPU-host identity, `stale_points 0`, `status ok`.

## [0.76.1] - 2026-11-07

### Fixed

- **A background reindex now uses the configured embedder, not a localhost default
  (docs/caveats.md §33).** `.mcp.json` cannot carry `SKILL_OLLAMA_URL` or
  `SKILL_EMBED_TOKEN` (ADR-0097 forbids the token there), so those keys reached a reindex
  only through a shell that had sourced `harness-env.sh` — and a SessionStart hook is not
  such a shell. `selfheal.mcp_env` is `os.environ` + `.mcp.json`, so `auto_reindex.py`
  resolved the endpoint to `http://localhost:11434` with an empty token and rebuilt catalog
  points on the wrong embedder, repeatedly. Measured: 19,873 `catalog:antigravity` points
  stamped by the local engine beside 26,687 stamped by the GPU host, still recurring after a
  manual repair because the auto-reindex ran the unfixed code. `scripts/engine_env.py` now
  also reads a machine-local `~/.claude/skill-concierge/engine-env.json` (chmod 600, same
  shape as the `.mcp.json` env block), which outranks the descriptor: local is deployment
  truth, the descriptor is a shipped default, and the process environment outranks both.
  Covered by `vendor/skill-search/tests/test_engine_env_local.py`, whose
  descriptor-precedence test caught a wrong precedence order in the fix itself. **The fix
  only takes effect once the installed plugin carries it:** hooks import `engine_env` from
  the plugin cache, so a repair run against the working tree is overwritten by the next
  auto-reindex.

## [0.76.0] - 2026-11-07

### Fixed

- **Embedder provenance is stamped on every point, so a backend swap now repairs itself
  ([ADR-0098](docs/adr/0098-embedder-provenance-stamped-on-every-point.md)).** 0.75.0
  recorded the blind spot and left an open follow-up: make the engine notice an index
  built by a different embedder *identity*, not just a different dimension. This closes it.
  `embedder_identity()` hashes backend, model, endpoint and dimension into a 12-hex token;
  every point payload carries it, and `_point_changed()` gains a third arm so a point
  stamped by another embedder is re-embedded by the **ordinary** `reindex()` — no new verb,
  no migration state, and a legacy point with no stamp is re-embedded exactly once. A
  manifest-token design with an explicit migration was built as a sketch and rejected
  because it creates a second repair path that runs only on the day someone remembers it.
  `_health()` now reports `embedder_provenance: {current, stale_points, total_points, ok}`
  via one filtered count (O(1) in the owner, independent of collection size), and raises an
  issue naming the remedy when any point is stale. The manifest also records `endpoint` and
  `provenance`. **The live index was migrated, not wiped:** 45,857 + 655 + 48 points
  re-embedded from the three roots that own points in this shared collection (a
  `force=True` rebuild from one CWD would have silently dropped 703 cross-root points —
  measured). After migration: `stale_points 0 / total 46560`, and 6/6 hash-verified points
  reproduce at `cos = 1.000000` against the GPU host versus `0.985` against the local
  engine. Covered by `vendor/skill-search/tests/test_provenance.py`, whose provenance tests
  were confirmed red with the new arm reverted and green with it restored. **Quantization
  stays a documented manual caveat:** a precision change behind an unchanged URL, model id
  and dimension is not detectable through the interface the engine has.

## [0.75.0] - 2026-11-07

### Fixed

- **Stored-vector provenance is now a known blind spot, and the live index was rebuilt
  for it.** Changing the embedding *endpoint* does not re-embed what is already stored:
  `build_index` guards only the dimension, and two hosts serving the same model name at
  768 dims are indistinguishable to it. After the embedder moved from this Mac (nvfp4,
  MLX) to the GPU host (Q8_0, gguf), the owner answered queries with the new engine while
  all 46,560 stored vectors had been built by the old one — and `_health()` stayed green
  throughout, because it probes the query backend, not stored provenance. An independent
  verifier caught it: 0 of 400 same-point pairs matched byte-for-byte across a
  known-new-engine build, cosines clustering at 0.985-0.991. A complete replacement
  collection (`claude_skills__rtx_staging`, 46,560 points, every one built by the new
  engine) is staged and point-for-point identical to live; the swap needs a delete of the
  live collection first, which is Thinh's call. **Verification lesson: prove the owner
  serves the new engine AND that the stored vectors came from it — they are two facts.**
  Open follow-up: make the engine refuse to serve an index built by a different embedder
  identity (not just a different dimension).

## [0.74.0] - 2026-11-07

### Added

- **The embedder can authenticate: `SKILL_EMBED_TOKEN`.** `server.py` sends
  `Authorization: Bearer …` on both Ollama paths (`/api/embed` and the legacy single-item
  `/api/embeddings`) through one `_embed_headers()` helper. Unset is the default and sends
  **no** header, so a bare local Ollama behaves exactly as before — no configuration, no new
  risk. The key joins `ENGINE_ENV_KEYS`, so every reindex path forwards it: a credential that
  decides which endpoint answers shapes the index (ADR-0026). Read it from the process
  environment, never `.mcp.json`, which is tracked in git.
  Why: a bearer-gated HTTPS embedding endpoint (`https://rtx.thinhkhuat.com`, Caddy in front
  of Ollama on the GPU host, 768-dim `embeddinggemma-2:270m`) answers `401` to an
  unauthenticated `/api/embed`, and the engine had no way to present a credential — so pointing
  `SKILL_OLLAMA_URL` at it made every embed, and the reindex, fail. Keeping the same model when
  changing only the URL leaves the dimension unchanged, so an existing collection stays valid.
  Covered by `vendor/skill-search/tests/test_embed_token.py`, recorded in `VENDORED.md` as a
  direct patch to vendored source ([ADR-0097](docs/adr/0097-embedder-bearer-token-for-a-protected-endpoint.md)).

## [0.73.0] - 2026-10-25

### Added

- **EmbeddingGemma-2 task-instruction prefixes.** The index and query paths now apply the
  prefixes the model was trained with (model card, *1. Task Instruction Prefixes*): a document
  becomes `title: {title} | text: {content}` and a query becomes `task: search result | query: {q}`.
  Trigger points take the same titled-document form as their base point. Measured on this
  catalogue (30 graded probes, installed pool, one arm per convention): recall@1 **0.267 → 0.433**,
  recall@6 **0.533 → 0.733**, MRR **0.402 → 0.552**, precision@6 **0.094 → 0.144**, NDCG@6
  **0.325 → 0.466**, with NDCG up in all three query groups (EN, VI, code). Trial artifacts under
  `~/.cache/skill-search/trials/eg2-prefix-261024/`.
  The gate is the configured `EMBED_MODEL`, not a new flag: any other embedder — mpnet included —
  gets the text unchanged, so the embedder remains a real config switch. Index and query apply the
  same convention; mixing them degrades rankings silently, the same failure class as the fastembed
  pooling pin. Applying a prefix changes every content hash, so this release re-embeds the whole
  collection (`embedded: 45920, skipped: 0`).
  Moving trigger phrases into query space instead was measured **worse than no prefix at all**
  (recall@1 0.233 vs 0.267) and is deliberately not the shipped form.

## [0.72.1] - 2026-10-23

### Fixed

- **Command Code never logged `search_skills` calls.** It routes every MCP call through its
  script tool, so `PostToolUse` fires with `tool_name: "codemode"` and the tool actually
  invoked appears only inside `tool_input.code`. The plugin's matcher
  (`Skill|mcp__.*skill[-_]search__(search_skills|get_skill)`) is matched against
  `tool_name` and so never matched, and `adapters/commandcode/install.sh` registered no
  `PostToolUse` hook at all. A call ran and returned real results while
  `skill-invocation-ledger.log` held no `search` row, so the live smoke reported a missing
  call that had actually happened. `ledger.py` now classifies the codemode lane and the
  adapter registers the tool hooks with matchers covering the lanes Command Code delivers,
  stamped `SKILL_CONCIERGE_HARNESS` so the rows are attributable in `analyze.py`.
- `test_check_embed_parity_reports_a_clean_timeout_instead_of_hanging` pinned the wrong
  thing: it exercised the fastembed cosine probe without pinning `BACKEND`, so it fell into
  the non-fastembed branch added in 0.72.0. It now pins the backend it means to test, and
  two cases cover the new branch (owner/model mismatch FAILs; match passes).


## [0.72.0] - 2026-10-22

### Changed

- **Default embedder is now `embeddinggemma-2:270m` via Ollama**, replacing
  `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` (fastembed). A 30-query
  graded recall trial (91 graded judgments, EN/VI/code) ranked it higher on recall@1,
  recall@6, MRR, precision@6 and NDCG@6 in all three query groups. **Independent adversarial
  review found that inference is not decision-grade**: the English advantage largely
  dissolves once correct-but-ungraded answers are scored, no comparison reaches significance
  (best McNemar p = 0.109), and document coverage is confounded with the embedder — mpnet
  truncates at roughly 200 words while embeddinggemma-2 reads the whole body. What survives
  is the operational case: these skill bodies average 517 words and mpnet ignores most of
  each one, so a model that reads them is an advantage on this corpus. Treat the change as
  an operational choice, not a measured quality win. Full evidence, corrections and the down
  path: `plans/reports/recall-trial-261022-2250-embedder-cutover.md`.
- The embedder remains pure configuration. Both `SKILL_EMBED_BACKEND` and `SKILL_EMBED_MODEL`
  are settable in `.mcp.json` and the adapter manifests; the previous embedder is a two-line
  change plus a rebuild. Matryoshka truncation to 128 dimensions was measured and **rejected**
  — never better than 768, and it costs 30% of English NDCG.

### Fixed

- **`setup.sh` hardcoded `SKILL_EMBED_BACKEND=fastembed`** while reading only the model from
  config, so the backend was not actually selectable despite `.mcp.json` being the declared
  single source of truth for the embedder. Both values now resolve from config/env.
- **`setup.sh` started the index owner without forwarding the embedder at all.** The owner
  silently fell back to its own bare-start default. Invisible rather than harmless: mpnet and
  embeddinggemma-2 both emit 768 dimensions, so the owner's dimension guard cannot detect a
  wrong model — correctness rests on model-name equality, so every start path must carry the
  same value.

### Upgrade notes

A **full rebuild is mandatory** (`./setup.sh`, or `--rebuild`). An incremental reindex is
refused when the embedder changed: old and new vectors live in unrelated spaces and a mixed
index returns silently wrong rankings. The `ollama` backend also needs a running Ollama with
the model pulled (`ollama pull embeddinggemma-2:270m`); the `fastembed` backend remains
in-process and daemon-free for anyone switching back.


## [0.71.3] - 2026-10-16

### Added

- **The agent-model guard ([ADR-0096](docs/adr/0096-agent-model-guard-denies-a-bare-alias-in-the-call.md)): a bare
  Claude alias in an agent-tool call's `model` argument is denied at generation time, with the exact fix in the
  denial.** The attribution that closed it: the original vn-editor-agent error named the agent FILE, but the
  dispatcher (`cli.mjs::describeUnknownSubagentModel`) validates a call-arg model against its shipped `/model`
  catalog and blames `e.definition.filePath` regardless of where the value came from — the file never configured
  `opus`, the call did, and no config seam exists to teach the dispatcher aliases. `hooks/scripts/agent_model_guard.py`
  (PreToolUse, `matcher: "agent"`, wired idempotently by the installer beside the user's own hooks) refuses the bare
  alias before the dispatcher can mis-attribute it and names the exact id the user's config pool resolves it to — the
  same resolution ADR-0095 gives the definition layer, imported from the bridge so the two can never disagree. A real
  id, `inherit`, an absent model, or any other tool passes silently; fail-open on any internal error;
  `AGENT_MODEL_GUARD=0` kills it. A same-day second live incident grew the gate a second leg: a session spawned
  `subagent_type: "pstack-architect"` — a SKILL — and got the dispatcher's bare `Unknown subagent_type:` with no
  hint; the guard now replicates Command Code's registry view exactly (bundled + mirror filenames + frontmatter
  `name:` + project dir, so a legal type is never denied) and denies an unregistered type with the `/skill:<name>`
  form when the port installs such a skill, else with `/agents`.
  Tests: `tests/test_agent_model_guard.py` (33, including the exact original failing
  tool_input, the no-catalogue-guess negative, and the registry-fidelity negative).

## [0.71.2] - 2026-10-16

### Fixed

- **A Claude tier alias in a source `model:` now resolves against the user's own model pool
  ([ADR-0095](docs/adr/0095-agent-bridge-model-alias-resolves-against-the-users-pool.md), superseding that one clause
  of [ADR-0094](docs/adr/0094-commandcode-agent-tool-name-bridge.md)).** A live Command Code delegation warned
  `unknown model "opus", did you mean "claude-opus-5"?` — the harness suggesting a catalogue id rather than the
  user's actual model set. The bridge is not a dictionary and never guesses: an alias (`opus`/`sonnet`/`haiku`/
  `fable`, with or without the `claude-` prefix) resolves to the same-family id among the models the user has
  actually pre-picked in `~/.commandcode/config.json` (default model → `featureModels` → `reasoningEffort` keys →
  `starredModels`), and a family the user does not currently configure goes to `inherit` with a note saying why —
  a catalogue guess or a session-default downgrade would both be blind ends. `inherit` and every real `/model` id
  pass through untouched. `AGENT_BRIDGE_CONFIG` overrides the config path; the test pool is a fixture, and
  `tests/conftest.py` forces a nonexistent path so nothing in the suite reads the machine's real config.
  `EMITTER_VERSION` bumps to 3 so the session-start hook regenerates the mirror without a force flag.
  Tests: `tests/test_commandcode_agent_bridge.py` (alias resolution, the no-blind-translate negative, the
  build-flow bite).

## [0.71.1] - 2026-10-16

### Fixed

- **The agent bridge no longer emits invalid YAML for every agent with a folded `description: >`
  block.** `cmd_agent_bridge.py` appended the missing `tools: "*"` right after the `description:`
  line — but for agent-validator.md, vn-author-agent.md and vn-editor-agent.md that line opens a
  folded multi-line scalar, so the appended key sat between the opener and its indented
  continuation lines: a mapping at the wrong indent that Command Code's YAML parser refuses with
  `bad indentation of a mapping entry (4:3)`, printed for every session. An added key now closes
  the frontmatter block (mapping key order carries no meaning to the reader), and the mirror is
  44-for-44 through the real parser. The three files were regenerated live: the loader errors are
  gone from a fresh session, and the frontmatter parses with the folded description intact.
- A fix that changes the bytes the emitter writes now propagates through the ordinary no-force
  path: `EMITTER_VERSION` rides in the build fingerprint, so the next build — the session-start
  hook including — regenerates a mirror emitted by older logic instead of honouring the stale
  fingerprint. Previously the incremental build reported "mirror up to date" and kept the corrupt
  copies until a source edit or a manual `--force`.

## [0.71.0] - 2026-10-16

### Added

- **The Command Code agent bridge ([ADR-0094](docs/adr/0094-commandcode-agent-tool-name-bridge.md)).** Command Code resolves a
  subagent's frontmatter `tools:` line against its OWN tool ids and drops every Claude Code name in silence: a
  `fullstack-developer` delegate written to write files and run builds launched with little more than `glob` + `grep`
  (proved live — the delegate was blocked mid-port). It also reads a **missing** `tools:` key as "no tools at all", where
  Claude Code reads it as "inherit every tool", so five agents in the corpus had an empty tool set.
  `scripts/cmd_agent_bridge.py` mirrors the Claude agent corpus into the directory Command Code actually scans
  (`~/.commandcode/agents`), translating each copy: `tools:`/`disallowedTools:` ids through one explicit table
  (`Read`→`read_file`, `Bash`→`shell_command`, `MultiEdit`→`edit_file`, …; `SendMessage`/`Task(<agent>)` dropped and
  named, never invented), an omitted `tools:` key written out as `"*"`, a non-Command-Code `model:` reset to `inherit`
  with a warning, and unambiguous body tool tokens renamed. Delegation and peer-messaging idioms cannot be mechanically
  re-expressed — Command Code subagents cannot spawn subagents and have no peer-messaging tool — so those copies carry
  ONE explicit adapter note and their author's sentences are left intact. Sources are never edited (every source is
  hashed into `_agent_bridge.json`; `verify` proves it), `clean` deletes only what its manifest names, and files created
  inside Command Code itself are preserved and reported. `hooks/scripts/auto_agent_bridge.py` refreshes the mirror at
  SessionStart (throttled, fail-open, inline). Tests: `tests/test_commandcode_agent_bridge.py`.
- **The installer now owns the agent directory.** `adapters/commandcode/install.sh` replaces the
  `~/.commandcode/agents` symlink (to `~/.claude/agents`) with a real, bridge-written directory, because the builder
  refuses to write through a symlink that points into the shared Claude corpus — and because Command Code's
  first-definition-of-a-name-wins rule means no project-scoped copy can shadow the personal file. The swap records the
  target, never touches it, and rolls back (dropping only the mirror's own files, then re-linking) if the build or the
  check fails. A verify row asserts the directory is no longer a symlink and that the mirror passes its own check.

### Fixed

- **Doctor's own self-test is hermetic for the Command Code row again.** `check_commandcode` reads the package-clone
  root from `CCMD_REGISTRY`, which is derived from `CCMD_DIR` at import time; the self-test re-pointed `CCMD_DIR` but
  not `CCMD_REGISTRY`, so the row kept reading the machine's real `~/.commandcode/mods/.registry`. On any machine that
  took the package route, the fixture's own drop-in plus the live clone made the row WARN however the fixture was
  built, and `scripts/doctor.py --selftest` failed for reasons that had nothing to do with the code under test. The
  fixture now re-points the registry too, and pins the three shapes: drop-in only → OK, package clone only → OK, both →
  the double-governance finding.
- **The installer no longer lets two mod routes govern every prompt twice.** `cmd mods add -g thinhkhuat/skill-concierge`
  clones the repo under `~/.commandcode/mods/.registry` and loads the mods declared in `package.json`
  `commandcode.mods`; the drop-in copies `install.sh` wrote beside that clone registered the SAME mods a second time,
  and doctor reported it ("each registers its own hooks and would govern every prompt twice"). The installer now
  prefers the package clone whenever it exists: it writes no drop-in, removes a superseded one an earlier install left,
  and its own verify accepts either route (the drop-in when it is the live one, the clone otherwise) — so the finding
  cannot come back on the next release run. Test:
  `tests/test_sibling_installers.py::test_commandcode_package_route_skips_the_dropin_and_retires_a_superseded_one`.
- **A bridged skill's reference that leaves the corpus now works instead of being reported.**
  `ak-agentkit/references/task-taxonomy.md` cites `../../../rules/primary-workflow.md`, which resolves to
  `~/.claude/rules/` from the source and to nothing at all from a shelf under `~/.commandcode/`.
  `scripts/cmd_skill_bridge.py` rewrites such a reference to the absolute path it resolved to (this keeps the
  shelf out of Claude Code's config tree, per ADR-0093, without losing the reference), and its before/after link
  check now compares reference by reference — the previous check passed a whole file as soon as any single
  reference resolved, which is why this one had stopped appearing in the build's warnings. `MANIFEST_VERSION`
  is 2, so an existing shelf rebuilds instead of reading as "up to date" — the fingerprint covers the sources,
  not the rewriting logic. Tests: `tests/test_commandcode_bridge.py`.

## [0.70.0] - 2026-10-15

### Added

- **The Command Code colon-name skill bridge ([ADR-0093](docs/adr/0093-commandcode-colon-name-skill-bridge.md)).** Command Code
  validates a skill's frontmatter `name` strictly — lowercase letters, numbers and single hyphens, ≤64 characters, and the skill's own
  directory must carry that name — and SKIPS any skill that breaks a rule, so the agentkit corpus (`ak:fix`, `ak:plan`, …) and personal
  skills like `ck:copywriting` load in Claude Code and never load in Command Code. `scripts/cmd_skill_bridge.py` now copies every such
  skill into the shelf `~/.commandcode/skill-concierge-bridge/<normalized>/`, rewriting each COPY's declared name (and its in-body
  `<prefix>:<slug>` references, incl. the `/ak:cook` slash form, plus sibling relative paths for the flatter layout); the new
  `adapters/commandcode/skill-bridge.mod.ts` registers that shelf with `cmd.addSkillsPath()`, the only ModApi seam that reaches Command
  Code's own catalogue. Sources are never edited: each is hashed into the shelf manifest, `verify` proves it, and `clean` removes only
  copies the manifest names. On this machine that is **117 skills** — 107 colon names, 3 space/uppercase, 1 underscore, 2 name/directory
  mismatches and the 4 children of the `ak-document-skills` family — now loadable as `/ak-fix`, the name the concierge menu, index and
  ledger have always used. `hooks/scripts/auto_bridge.py` refreshes the shelf at session start (throttled like its siblings; the builder's
  fingerprint check makes a no-change run a ~0.3 s no-op), `install.sh` builds it after validating the checkout and before any config
  write, `package.json` `commandcode.mods` ships both mods to a `cmd mods add` install, and `tests/test_commandcode_bridge.py` pins the
  whole contract. One reference a copy cannot carry — `ak-agentkit/references/task-taxonomy.md` reaching `~/.claude/rules/…` — is reported
  as a build warning, never hidden. Verified live: in a `cmd -p` session the model's catalogue carries `ak-fix`, `ck-copywriting`,
  `defense-in-depth-validation`, `rg-history` and `reclaude`, and no entry with a colon.

## [0.69.0] - 2026-10-15

### Added

- **Command Code package install ([ADR-0092](docs/adr/0092-commandcode-package-install.md)).** The root `package.json` now carries the
  packaging manifest `{"commandcode": {"mods": ["./adapters/commandcode/skill-concierge.mod.ts"]}}` and the `cmd-mod` keyword, so
  `cmd mods add -g thinhkhuat/skill-concierge` loads the Command Code mod straight from the registry clone
  (`~/.commandcode/mods/.registry/git/<host>/<owner>/<repo>`) and `cmd mods update` pulls the newest code — no installer copy for the mod
  itself. The drop-in copy route is unchanged and stays the way to wire the SessionStart hooks and the MCP entry. doctor's `Command Code
  integration` row reports which mod source is loaded (drop-in or package), fails a registry clone that cannot reach
  `hooks/scripts/enforcer.py`, warns when the clone's version lags the SSOT, and flags the double-load (both sources loaded — every prompt
  would be governed twice). Pin test: `tests/test_commandcode_mod.py::test_package_cloned_repo_layout_reaches_hook_scripts`.

## [0.68.5] - 2026-10-14

### Fixed
- **The shipped MCP descriptors no longer name one machine's home directory.** `.mcp.json` and the Codex, Command Code,
  OMP, ZCode and DSH descriptors pinned `SKILL_TRIGGERS` and `SKILL_SERVER_RECORDS` to `/Users/thinhkhuat/…`, and every
  reindex path forwards those values, so on any other machine the engine looked for its trigger corpus and wrote its
  server records under a home that does not exist. They now pin `${HOME}/…`, which the engine expands itself; the pin
  stays, so doctor still reads the records folder the server writes (caveats §17). `scripts/build_triggers.py` and
  doctor expand `${HOME}` the same way. The adapter descriptors' launcher path is a `/path/to/skill-concierge`
  placeholder: their installers write the real one. Same paths as before on the maintainer's machine; the index is
  unchanged. `tests/test_no_personal_paths.py` now also covers these JSON files.

## [0.68.4] - 2026-10-14

### Fixed
- **Command Code works on any machine without `SKILL_CONCIERGE_ROOT`** ([#1](https://github.com/thinhkhuat/skill-concierge/issues/1)).
  The installer copies the mod to `~/.commandcode/mods/`, where the copy resolved its root to `$HOME` or to one
  maintainer's checkout path, so on every other machine it ran no enforcer, ledger or exclusion echo, and said nothing.
  The installer now writes the checkout path into the copy's `INSTALLED_ROOT` line (`adapters/commandcode/mod_root.py`).
  The mod tries `SKILL_CONCIERGE_ROOT`, then that line, then its own location, and shows a notice in Command Code when
  none holds `hooks/scripts/enforcer.py`. Rerun `adapters/commandcode/install.sh` after you move your clone.
- **Install verify and doctor catch a mod that cannot reach its hooks.** The installer refuses a root without
  `hooks/scripts/enforcer.py` before writing anything, and verify fails when the installed copy's root cannot reach it.
  Doctor's Command Code row is FAIL in that case, including a pre-fix copy with no `SKILL_CONCIERGE_ROOT`; before, both
  checks compared bytes only and passed.
- **The Command Code project folder follows your clone.** The local MCP override went to a folder named after one
  machine's path; `adapters/commandcode/project_slug.py` now names it with Command Code's own slug rules.
- **No adapter names one machine's checkout.** The DSH, OMP and OpenCode adapters drop the same hardcoded fallback, and
  ZCode's `--mcp-fallback` writes this checkout's launcher and your home's triggers path. `tests/test_no_personal_paths.py`
  fails if such a path returns to shipped code.

## [0.68.3] - 2026-10-12

### Changed
- **Inserting a skill from the menu keeps the saved ranking.** The hook served a draft-time ranking only for exactly
  the text that was ranked, so a skill name added with the band's insert keys made it rank again at Enter: one more Jev
  call, the usual wait, and a `✓` menu that could differ from the one you picked from. A `ranked` ticket now also
  answers a sent text that is its draft plus skill names from that ticket's own menu (main rows and pull-ins): the
  words left after dropping those names, whitespace collapsed, must hash to the draft exactly (new ticket field `qn`).
  Any other edit, or a name from outside the menu, still ranks live.

`hooks/scripts/offer_ticket.py` changed, so a new ledger epoch starts here (`docs/epoch-watch.md`).

## [0.68.2] - 2026-10-12

### Added
- **`concierge-enhancer` 0.3.0: a band above the prompt with a manual trigger.** While the box holds a draft or a menu
  shows, the band reads `concierge [ Rank now ]` with the menu under it. **Rank now** ranks the draft at once, no
  pause: click it, focus the band (`ctrl+x tab`) and press `r`, or press `ctrl+x b` straight from the prompt (the
  engine action `app:cycleDiffBase`; bind your own chord to it in `~/.claude/keybindings.json`). Keys `1`–`5` (with the
  band focused) insert that skill's full name into the prompt at the cursor, spaced from the word before it.
- **The band stacks.** It draws its own rows and keeps the drawing beneath them, and yields to a survey, so it shows
  beside other mods' bands; prompt-enhancer 0.2.1 stacks the same way.
- **New option `autoRank`** (default on): off, only **Rank now** ranks.

### Changed
- **Names fit the real terminal width.** The band lays the menu out on up to two rows; the status line's budget is the
  terminal width (from the band's last drawing) minus its prefix, instead of a fixed 76 characters. A name loses its
  middle only when it still does not fit.
- **Spend cap:** at most two draft rankings per composed prompt (one automatic, the rest by **Rank now**), plus the
  hook's ranking at Enter when the draft changed after the last one. Only sending resets the count.

The enforcer and `offer_ticket.py` are unchanged, so the v0.68.0 ledger epoch continues.

## [0.68.1] - 2026-10-12

### Fixed
- **`concierge-enhancer` 0.2.1: every skill fits the status line.** Plugin-namespaced names
  (`skill-concierge:skill-search`) filled the line, so only two or three of the five showed. Names now share a fixed
  budget; a name that must shrink loses its middle and keeps both ends (`skill-…earch`), and skills that still do not
  fit are counted as `+N`. The model's menu keeps the full names.
- **The mod starts after `/reload-plugins`.** It was built only in `session.start`, which fires once per session, so a
  reload left it silent until the next session. The first draft after a reload now starts it.
- **A disabled skill-concierge beats `SKILL_CONCIERGE_ROOT`.** 0.68.0 let that variable run a checkout even when every
  `skill-concierge@*` id was disabled in the settings; the owner's "off" now wins.
- **At most two Jev rankings per prompt.** The mod ranks a draft once per composed prompt, after it has been still for
  two seconds (it was three runs after one second); concierge ranks again at Enter only if the draft changed after that
  run. Only sending the prompt starts a new count: a model turn, a notification or a `/clear` does not.
- **New option `pauseSeconds`** (default 2, accepted 0.5–30) sets that pause from the plugin's settings.

### Added
- **The line shows the menu the model got.** After each Enter the status line reads `concierge ✓ …`: the rows of the
  offer the hook wrote for that turn, read from the tail of concierge's ledger, so every turn shows its real menu at no
  extra Jev call. It stays while Claude works and clears when you start typing.

The enforcer and `offer_ticket.py` are unchanged, so the v0.68.0 ledger epoch continues.

## [0.68.0] - 2026-10-12

### Changed
- **`concierge-enhancer` 0.2.0 ranks your draft before you send it, and the hook reuses that ranking at Enter.**
  The mod no longer has a band, a button, a hotkey or a prompt rewrite. When a draft of four or more words has been
  still for one second, it runs concierge's own `enforcer.py` on it in speculate mode, under the real session id and
  transcript, with Jev through jevd, and shows the result in the status line under the prompt
  (`concierge ▸ ui-styling · frontend-design · …`). That run leaves a ticket
  (`hooks/scripts/offer_ticket.py`, `~/.claude/skill-concierge/route-hints/<session_id>.ticket.json`). When the text
  you send is exactly that draft and the conversation context and ranking settings are unchanged, the hook serves the
  ticket's Jev verdict instead of calling Jev again, or waits for a run still in flight, never past 3.5 s before today's
  Jev deadline (the live route keeps that reserve). A ticket lives five minutes. Before a verdict is served, its rows are
  checked against today's blocklist, keep-off list and Jev catalogue; if any served row (main rows and pull-ins) is no
  longer allowed, the hook ranks live and the offer row says `spec.st: "stale"`. Everything after the Jev step
  (retrieval, gates, annexes, the menu text, the ledger row) runs as before.
  Measured live: the offer row landed 0.3 s after Enter on a ticketed turn, where a live Jev ranking takes about
  2.7 s at the median; the menu the model got equalled the status-line preview. One ranking per turn, so the preview
  is the menu when the ticket is ready at Enter; the status line says `(preview)` whenever the run's ticket is not
  `ranked`. By design it shares no surface with the standalone prompt-enhancer, so the two should run side by side;
  the live side-by-side test is pending. The mod does nothing when skill-concierge is disabled in the settings at session start, and
  it follows the install the session runs (a project-scope copy applies only inside its own project).
- **The route hint is gone.** `_route_hint` and the `route-hints/<session_id>.json` file of 0.67.0 are replaced by the
  ticket. A 0.67.0 mod still installed keeps its band, but the enforcer ignores its hint: update the mod.
- **Deterministic routes match the prompt as sent only**, never added ranking text.
- New flag `ENFORCER_TICKET` (default on; `=0` restores live ranking on every turn).

### Notes
- Unsent drafts that settle now reach Jev through jevd (the owner's Command Code and TypeSafe channels), as sent
  prompts already do. Drafts matching the enforcer's secret patterns are skipped by the enforcer; at most three runs per
  composed prompt, counted until you send it (a model turn starting or ending does not reset the count).
- The mod's `intent` option (a hidden one-line restatement written by `haiku`) ships off: two blind gates on 20 real
  prompts found no gain (haiku 5 wins vs 9 for the plain draft; sonnet 7 vs 7). Evidence:
  `plans/261012-1206-concierge-enhancer-redesign/gate/README.md`. Design: `plans/261012-1206-concierge-enhancer-redesign/design.md`.
- `hooks/hooks.json` is unchanged, so Codex users do not need to trust the hooks again.

### Epoch
- This release changes `hooks/scripts/enforcer.py`, so it starts a new retrieval epoch. On a ticketed turn
  (`"via": "enhancer"`, `jev.src: "ticket"`) `jev.ms` is the speculative run's ranking time, not the wait after
  Enter: split latency analyses on `jev.src`. Speculative runs write `{"ev": "speculate"}` rows, never offer rows. A change to `hooks/scripts/offer_ticket.py`
  (TTL, fingerprints, wait rule) also starts a new epoch; so do the mod's `intent` toggle and settle time, which show
  in `spec.intent` and `rq`.

## [0.67.0] - 2026-10-12

### Added
- **`concierge-enhancer`, a Claude Code mod that sharpens a prompt and shows its skill menu before you send it.**
  A second plugin in this repo's marketplace (`adapters/claude-code/mod/`), standalone and optional. It draws a band
  above the prompt with one button, Enhance. Enhance rewrites the draft in place (no skill names, no questions back
  to the author, the author's own terms kept verbatim) and previews the skills concierge ranks for the raw draft
  plus the rewrite's one-line intent. You send with Enter as usual. Install: `/plugin install concierge-enhancer --marketplace thinhkhuat/skill-concierge`.
  Why this shape: a blind A/B on 20 real prompts (`plans/261012-0935-prompt-enhancer-ab/report.md`) found the raw
  draft plus a verbatim-terms intent line beats the raw prompt (13–7 head to head), while ranking the full rewrite
  gives the worst menus, and an "ask the author" section put `first-ask` into 12 of 20 menus.
- **The enforcer ranks the enhancer's route hint when the rewrite is sent unedited.** The mod writes a one-shot
  `~/.claude/skill-concierge/route-hints/<session_id>.json`; `hooks/scripts/enforcer.py` `_route_hint` reads it first
  thing, removes it either way, and uses it only for the exact prompt it names (surrounding whitespace aside) within
  300 seconds. The model's menu is then ranked on the text the band previewed; the ranking itself can still vary
  run to run. The offer row keeps `q` as the prompt as sent, so it still pairs with its turn row, and adds
  `"rq"` (the route text) and `"via": "enhancer"`. With no mod installed, no hint exists and the enforcer behaves
  exactly as before.

### Epoch
- This release changes `hooks/scripts/enforcer.py`, so it starts a new retrieval epoch. Rows with `"via": "enhancer"`
  were ranked on the enhancer's route text (`rq`), not the prompt as sent: window them apart when measuring.

## [0.66.4] - 2026-10-11

### Fixed
- **The background self-heal logs no longer grow without bound.** `auto_reindex`, `auto_flywheel` and
  `auto_overrides` append each detached run's output to one log per hook, and nothing ever rotated them:
  `auto-reindex.log` had reached 237 MB (2.38 M lines since 2026-07-06) and `auto-flywheel.log` 69 MB. Each hook
  now rotates its log before appending (`hooks/scripts/selfheal.py` `rotate_log`): past 5 MB the file moves to
  `.1`, keeping 3 older generations.
- **A reindex now writes a few lines instead of thousands.** Most of that volume was the vendored engine logging
  every shadow-mode trigger-purity would-drop at INFO on every reindex, plus one INFO line per store request from
  `httpx`. Each would-drop is now a DEBUG line under one INFO count per discovery pass (`trigger-purity shadow: N
  would-drop phrases across M skills`), and the reindex CLI keeps `httpx` at WARNING. Measured on this machine: one
  reindex went from 756,490 bytes (9,318 lines) to 599 bytes (7 lines). The index itself is unchanged.
- **The test suite no longer inherits the owner's smoke advisory list.** `tests/conftest.py` also clears
  `SMOKE_ADVISORY`; a shell that had loaded `harness-env.sh` failed the two smoke tests that assert the strict
  default.

## [0.66.3] - 2026-10-10

### Fixed
- **The Jev router event now reports the rerank call's own transport and model.** One routed turn makes two Jev
  calls, a wide pass and a rerank, but the event's `via` and `rmodel` came from the wide call only, so a relay-versus-
  direct switch or a new dated snapshot on the rerank was invisible. The event's new `rerank` field holds
  `{"via", "model"}` for the rerank that set the verdict (the re-ask, when history forced one). `via` and `rmodel`
  keep their meaning, so earlier ledger rows stay comparable. Telemetry only: routing is unchanged.
- **The live smoke no longer turns a finished harness into a 0 s FAIL.** Cleanup signals each turn's process
  group, and macOS can answer that with `PermissionError` (EPERM) for a group it will not let us signal. Only
  `ProcessLookupError` was caught, so the error escaped and the table recorded `omp FAIL 0 s PermissionError` for
  a turn that had run; OMP alone passed on the next run. Both signal calls in `scripts/smoke.py` now treat EPERM
  as nothing left to stop.

## [0.66.2] - 2026-10-10

Corrects a claim made in 0.66.0: smoke turns did not fully stay out of live memory.

### Fixed
- **Smoke turns still reached live mnemosyne through Codex and OpenCode.** 0.66.0 pointed each run's mnemosyne store
  at its temp folder, which only reaches hooks that read the environment. Codex's memory hook pins its own database
  path, so Codex and OpenCode smoke turns kept landing in live memory as digests. The smoke now also sets
  `MNEMOSYNE_NO_CAPTURE=1`, which the mnemosyne capture hooks in `hooks-dev/mnemosyne` honor; Codex, OpenCode and Cline
  smoke runs then added no row to the live store. The 36 smoke rows written before the fix were removed.

## [0.66.1] - 2026-10-10

The installers' staging export could strand a folder or hang when a signal arrived at the wrong moment.

### Fixed
- **A kill between `mktemp` and the trap left the staging folder behind.** `adapters/lib/sync.sh` (Claude Code,
  Codex, ZCode) and OMP's own export registered their cleanup trap after creating the folder. The trap is now set
  first.
- **A kill while bash forked `git archive | tar` hung the installer.** The first stage stayed blocked on a pipe the
  shell itself held open, so cleanup never ran. Each pipeline now runs in its own subshell: 0 of 600 hangs on bash 5.3
  and on macOS `/bin/bash` 3.2, against 8 and 10 of 400 before. This was the intermittent
  `tests/test_installer_staging_cleanup.py` failure; evidence in `plans/reports/debugger-261010-staging-flake.md`.

## [0.66.0] - 2026-10-10

A release now counts as done only when each harness has answered one real turn through the freshly installed
concierge ([ADR-0090](docs/adr/0090-live-smoke-is-the-release-proof.md)). Doctor checks files; the smoke checks that
the concierge runs.

**Codex: open Codex and trust the skill-concierge hooks again; Codex has skipped the changed enforcer hook since 0.59.0.**
Codex runs a plugin hook only while its definition matches the hash you trusted. 0.59.0 raised the enforcer timeout from
5 s to 10 s, so Codex stopped running `enforcer.py` and doctor stayed green. There is no command-line way to trust a hook.
Nothing in this release changes a hook definition, so trusting once is enough.

### Added
- **`scripts/smoke.py`.** One live headless turn per harness, each in its own temp folder with its own
  `SKILL_CONCIERGE_LOG`, so nothing reaches the live ledger. PASS needs an offer row whose band is `offer`,
  `jev_skip`, `getaway` or `intent_skip` (all decided after the index lookup, so retrieval ran) with no outage fallback,
  and a search row (`search_skills` reached the model). A turn row does not count, and an early-exit band
  (`negation`, `harness_skip`, `selfref_skip`, `consult_route`) or an outage (`embed_timeout`, `embed_down`,
  `qdrant_down`) fails. The prompt is neutral: an earlier
  "do not invoke any skill" prompt took the enforcer's negation exit before retrieval, so a broken index passed.
  A missing CLI is FAIL. ZCode has no command line
  and reports UNPROVEN. A harness named in `--advisory` (default: `$SMOKE_ADVISORY`; `--accept-unproven` is the older
  name) still prints its row but does not fail the run. On this machine `SMOKE_ADVISORY=codex,dsh,zcode` (Thinh's
  order, `~/.config/harness-env.sh`) until Codex trusts the hooks again and DSH's DeepSeek key is fixed. OpenCode runs on a fresh private
  `opencode serve` (`SMOKE_OPENCODE_PORT`, default 4473) driven over its HTTP API. Each CLI and `opencode serve` runs
  in its own process group and is stopped as a group (SIGTERM, a grace period, SIGKILL). The smoke never approves an
  OpenCode permission; a pending one is named in the FAIL. Each child runs without `SKILL_CONCIERGE_HARNESS`, `CLAUDECODE` and
  `ANTHROPIC_API_KEY` (install settings stay), and on failure the
  CLI's full output is kept in `<work>/output.txt`. Tests: `tests/test_smoke.py`.
- **`adapters/install-all.sh` ends with the smoke.** Release order: bump versions, `driftcheck`, commit,
  `adapters/install-all.sh` (installs the local commit, then runs the smoke), push only when it ends green.
- **`tests/test_hook_definitions_pinned.py`.** Pins the command, matcher, type and timeout of every hook in
  `hooks/hooks.json`. A change fails the test until the pin moves and a CHANGELOG line tells Codex users to trust the
  hooks again. The pin hashes the whole `hooks` block, so a moved group or a new field also fails it.
- **`tests/test_installer_cache_guard.py`, `tests/test_ledger_harness_rows.py`.** Cover the installer guard and the
  ledger rows below.
- **OpenCode turn rows carry `parent_lookup: "pending"`** when the turn was governed before the subagent check landed.
  When the check lands for such a session, the plugin logs a `parent_lookup` row with `child` true or false, and
  `scripts/analyze.py` prints `opencode M7`: how many pending turns there were and how many were child sessions
  governed as top level. A failed lookup settles as top level.

### Fixed
- **Installers refuse a plugin-cache copy.** `adapters/cline/install.sh`, `adapters/commandcode/install.sh`,
  `adapters/dsh/install.sh` and OMP dev mode in `adapters/omp/install.sh` exit 1 from `*/plugins/cache/*`; the next
  plugin update deletes that copy and the harness would break. OMP dev mode now keeps one `extensions` entry when the
  checkout moves instead of adding a second.
  It drops only its own entry under its marker; another extension's entry under an orphan marker stays.
- **Smoke turns stay out of live memory.** The harnesses also run mnemosyne's memory hooks, and smoke turns were saved
  in the live store as session digests. Each smoke run now gets its own mnemosyne store (`MNEMOSYNE_DATA_DIR`,
  `MNEMOSYNE_HOME`); a Claude Code smoke run afterwards added no digest to the live store.
- **The cache-copy guards check the real path and `--root`.** The Command Code and DSH guards ran before `--root` was
  parsed, so `--root` could wire a harness to a cache copy and a cache copy run with `--root <clone>` was refused. They
  now run after argument parsing, and all four guards check the real path (`pwd -P`), so a symlink does not hide a
  cache copy.
- **Command Code governed a prompt twice, or not at all.** `cmd -p` never calls a mod's `transformInput`, so headless
  turns had no offer and no turn row. With IDE context or another mod prepending text, a TUI prompt got two turn rows
  and two menus. `adapters/commandcode/skill-concierge.mod.ts` now governs only in `transformContext` (print mode and
  TUI alike), once per prompt. It skips Command Code's own messages (`isMeta`, `isAutomated`, `isSummary`, stop-hook,
  scheduled and mod sources) and image-only prompts, and ranks on the raw typed text when IDE context is prepended.
  `transformInput` only logs a manual slash row and records the typed text. The session id comes from
  `state.sessionId` or the `run_start` event, no longer from `leafId`, which changes with every session entry. Test:
  `tests/test_commandcode_mod.py`.
- **DSH logged no search rows.** `adapters/dsh/skill-concierge.dsh.ts` dropped `search_skills` calls; it now forwards
  them. DSH and OMP log no search row (or skill use) for a failed or blocked call, as Claude Code fires no PostToolUse
  for one.
- **Smoke runs emptied the live badges.** On 2026-10-10 smoke runs blanked the live 🔥 badges (`proven.json`) and the
  external-take counts (`external-takes.json`). `hooks/scripts/auto_promote.py` now writes both beside the ledger it
  reads (`LOGDIR.parent`; the default location is unchanged), and the smoke seeds fresh self-heal throttle stamps in each
  run's log folder. `docs/caveats.md` §30.
- **Two intermittent test failures, fixed at the cause.** `tests/test_owner_jev_relay.py` raced its fake provider (the
  provider closed its socket after the reply was on the wire, so the client could reuse the connection first).
  `scripts/trigger_filter.py::_enforcer` remembered "offline timeouts already set" by `id(module)`, and a freed module's
  address is reused by the next one, so a fresh module skipped the setup. The flag now lives on the module. Evidence:
  `plans/reports/debugger-261010-flaky-tests.md`.

### Notes
- **Codex re-trust is yours to do.** `doctor` cannot see it. The smoke's Codex row fails with a hint until you do.
- **OpenCode fresh-server race.** A fresh `opencode serve` connects its MCP servers after the session's folder is first
  used; a model call before that has no `search_skills` tool. The smoke waits for skill-search to report connected.
  Long-running OpenCode services are not affected the same way. After the wait, 1 smoke run in 14 still ended with the
  model reporting no `search_skills` tool; the cause is unproven, so re-run a red OpenCode row once.
- **`opencode run --server` can stall** before it creates a session; the HTTP API did not (`docs/caveats.md` §28).

## [0.65.2] - 2026-10-10

One command updates every harness after a release.

### Added
- **`adapters/install-all.sh`.** Runs every `adapters/*/install.sh`, then prints doctor's integration
  rows. It finds installers by glob, so a new adapter is covered without editing it; one failed
  installer does not stop the others, and the exit status is non-zero when any failed.

### Fixed
- **Doctor named a manual step that the installers already do.** A stale OMP or ZCode copy now says
  `run adapters/omp/install.sh` or `run adapters/zcode/install.sh`, not `/plugin marketplace update`
  or "Settings → Plugin Management". Both installers update those tools without a click (verified
  for 0.65.0 → 0.65.1).

## [0.65.1] - 2026-10-09

OpenCode v2 works end to end (ADR-0089). Thinh's OpenCode listed two `skill-concierge` server plugins, one `failed`;
live sessions on OpenCode 2.0.24 found five more defects. Each fix was checked in a real OpenCode session.

### Fixed
- **Duplicate plugin entry.** The OpenCode installer now keeps exactly one skill-concierge entry in
  `opencode.json` `plugins`, replacing another copy's entry (another checkout, a versioned Claude Code cache, a deleted
  folder) instead of appending. Every copy declares the plugin id `skill-concierge`, so OpenCode failed the second.
  Doctor's OpenCode row warns on more than one entry.
- **The plugin's skills no longer land in Claude Code's shelf.** They go to `~/.config/opencode/skill-concierge-skills/`,
  registered in `opencode.json` `skills`; the installer never writes into `~/.config/opencode/skills`, which is often a
  symlink to `~/.claude/skills` (where Claude Code then listed plain `doctor`, `setup`, … beside
  `skill-concierge:doctor`). Copies an older installer left there are removed only when they still match the repo
  exactly. The engine indexes the new folder as `opencode-personal`; the enforcer and doctor know it.
- **skill-search tools are native.** The plugin registers the MCP server with `codemode: false`; OpenCode v2 otherwise
  exposes MCP tools only through Code Mode, where `skill-search_search_skills` (the name the doctrine and ledger use)
  does not exist.
- **Subagents are scoped like Claude Code.** A subagent's child session (`parentID`) gets no doctrine, no menu and no
  turn row; its tool rows carry `agent_id`, so the ledger marks them `sub`. The parent lookup is never awaited inside
  a hook, which deadlocked the session live.
- **A refused skill call is not logged as a use**, and a leading `<system-context>` block another plugin prepends is
  not part of the prompt the enforcer ranks or the ledger stores.

### Added
- `tests/test_opencode_plugin.py` with `tests/opencode_plugin_harness.mjs` (drives the plugin through a fake
  OpenCode context; four of five tests fail on the 0.65.0 plugin) and `tests/test_opencode_install_dedupe.py` (the
  real installer against throwaway configs).

### Upgrade
- Re-run `adapters/opencode/install.sh`, then `opencode service restart`.

## [0.65.0] - 2026-10-09

The four owner decisions left by the 0.64.1 audit, Thinh: "do 1, 2, 3, 4" (ADR-0088). Evidence and gates:
`plans/261009-0305-maintenance-four/`.

### Removed
- **The runner-up-gap menu collapse (`ENFORCER_DOMINANCE_RATIO`) and the per-skill floor (`ENFORCER_PER_SKILL_TAU`).**
  Both were default-off since they shipped and set in no settings file, harness env or adapter on this machine.
  The getaway floor is always `GETAWAY_FLOOR`, and the menu is never collapsed to one row; with both variables unset,
  hook output is byte-identical to 0.64.1. `scripts/calibrate_thresholds.py` and `thresholds.json` stay.

### Changed
- **The enforcer's and doctor's self-test bodies live in `tests/`** (`tests/enforcer_selftest.py`,
  `tests/doctor_selftest.py`). `--selftest` on both still works by loading the body into the script's own namespace;
  a copy without `tests/` prints one line and exits 2. pytest runs both through `tests/test_enforcer_selftest.py` and
  `tests/test_doctor_selftest.py`. `enforcer.py` drops from 4,592 to 3,221 lines, and its per-prompt compile from
  17.0–18.3 ms to 11.5–12.1 ms (median of 30, five runs); `doctor.py` drops from 3,038 to 2,529 lines.
- **Installers share `adapters/lib/sync.sh`.** The helpers that were byte-identical across the claude-code, codex,
  omp, zcode and opencode installers (`_ver_ge`, `_is_own_checkout`, the staged `_export_to`,
  `_refuse_unexportable_checkout`) live there; each installer sources it from its own path and exits 1, naming the
  path, if it is missing. Output, exit codes and written files match 0.64.1 over 139 installer runs.
- **One harness detector, `hooks/scripts/harness.py`,** serves enforcer, doctrine and ledger. Answers match 0.64.1
  in every harness setup checked (16 live-process setups; 77 table cases in `tests/test_harness_detector.py`).
  Where the three old copies disagreed, the enforcer's answer wins, except that the enforcer now also reads the
  `.commandcode` path marker doctrine already had; this can change an offer row's `harness` to
  `commandcode` only when a `/.commandcode/` path is in play with `SKILL_CONCIERGE_HARNESS` unset (the Command Code
  mod always sets it). A symlink loop in `CLAUDE_PLUGIN_ROOT` no longer crashes the enforcer at import.
  If `harness.py` cannot be imported, a hook run exits 0 with no output, and a process that imports the module
  (the findability sweep, `skill_exclusions.py`) gets an ImportError it already handles.
- **Installers called through a symlink** find `adapters/lib/sync.sh` beside the real file.
- **`tests/test_no_undefined_names.py`** fails on any undefined name in shipped Python, vendored engine included (pyflakes, now required to run the tests), and
  `tests/test_getaway_leg.py` drives the enforcer's low-fit authorized skip end to end: during this release the
  lever removal left that leg reading a deleted name, and no test reached it. Caught by the pre-release review.

## [0.64.1] - 2026-10-09

A whole-repo bloat audit (six areas: enforcer; other hooks, bin and skills; the large scripts; the other
scripts; adapters and setup; docs), then the cuts that keep behaviour the same, plus the real defects it found.
Findings and one disposition line per finding: `plans/261009-0102-chisle-audit/`; synthesis:
`plans/reports/chisle-audit-261009-0102-whole-concierge.md`.

### Fixed
- **The hooks run on macOS's system Python 3.9.** `hooks/hooks.json` runs plain `python3`; with a PATH that
  lacks Homebrew that is `/usr/bin/python3` (3.9), where `enforcer.py` and `ledger.py` died at import on a
  `str | None` annotation, so the turn got no menu and no ledger row. Both now load (`from __future__ import
  annotations`); `tests/test_python39_hooks.py` imports every hook module and runs the enforcer self-test
  under 3.9 when that interpreter exists.
- **The built-in self-tests run under pytest.** `tests/test_builtin_selftests.py` runs `enforcer.py
  --selftest` and `doctor.py --selftest`; nothing ran them before, which is how an enforcer self-test
  failure (the `opencode-personal` scope, fixed in 0.64.0) sat on main unnoticed.
- **`doctrine.py` recognises OpenCode** and names OpenCode's `skill-search_search_skills` tool instead of
  Claude Code's; it also detects the `.opencode` and `.cline` path markers the enforcer already used.
- **`skill_exclusions.py`** drops its drifted fallback copy of the ledger's tool names (missing
  `skill-search_get_skill`); it existed only because `ledger.py` failed on 3.9.
- **The ZCode installer** excludes `.zcode` and `.unlazy` from a non-git export, like its siblings; a new
  test checks the four installers' exclude lists match.
- **The DSH unlazy stop bridge** reads the session id and working folder from the pre-step event's
  `agent.session.header` first (where DSH puts them, as `skill-concierge.dsh.ts` reads them), keeping the
  old lookups as fallbacks.
- **driftcheck mirrors the root and OpenCode `package.json` versions.** The OpenCode one had drifted to
  0.62.0; both now move with every release.
- **README:** the Codex uninstall step `rm -f ~/.codex/hooks.json` could delete the user's own Codex hooks
  (nothing here writes that file); it is now `codex plugin remove` / `codex plugin marketplace remove`.

### Removed
- **Retired migration tooling, archived** (copies in `~/_ARCHIVE/skill-concierge-retired-scripts-20261009/`
  on the machine that ran this): `scripts/migrate_qdrant_to_local.py`, `scripts/embed_server.py`,
  `bin/embed-shim`, `scripts/archive_qdrant_collection.py`, and the tests that only tested them. The index
  owner (ADR-0070) replaced all of them.
- **Four docs nothing linked to**, archived the same way: `docs/always-on-skill-set-proposal.md`,
  `docs/skill-search-deployment-readme.md`, `docs/skill-search-trial-setup-260625-2233-report.md`,
  `docs/multivector-retrieval-arc.md`.
- **`precision_eval.py`:** the comparison branch against the deleted shadow index, and its inline
  `--selftest` (its checks moved into `tests/test_precision_eval_sets.py`). The LIVE-only report stays.
- **README release history:** the per-release lines duplicated this file; the README keeps the current
  release line and links here. The 0.22.0 entry, which only the README held, is now above.

### Changed (no behaviour change unless noted)
- **enforcer.py** (4,761 → 4,592 lines): dead harness constants and unused parameters gone; one helper each
  for the skill-file check, the transcript tail read, probability validation, multi-intent clustering and
  the three outage fallbacks; stale docstrings fixed; long history comments cut to the ADR reference, one
  line of why and the revert path. Noted change: `_jev_direct_url` no longer falls back to the TypeSafe URL
  when `ENFORCER_JEV_CC_URL` is set to an empty string; it raises like any other wrong host.
- **Hooks:** the SessionStart self-heal hooks share their helpers through `hooks/scripts/selfheal.py`;
  `ledger.py` writes through one `_log` helper (rows byte-identical).
- **Scripts:** the three LLM generators share one cache loader/saver and batch driver in `flywheel_llm.py`;
  `check_mcp_env_parity.py` compares in one table-driven loop; keep-on and blocklist share `_reconcile`;
  doctor reads each install record and Command Code's settings once; `calibrate_jev_gate.py live` loads
  the enforcer lazily, so a broken enforcer prints "(live catalogue unavailable)" instead of crashing at start;
  `flywheel.py status` may word its verdict differently when a manifest holds malformed totals; `mined-chains.json` no longer records
  `max_gap_s`, a setting the code never applied.
- **Docs:** stale statements fixed against the code (harness counts, tool and skill counts, `SKILL_TOP_K`,
  the keep-on seed size, the guard count, four manifests); four flags documented only in README copies
  (`ENFORCER_SELFREF_SKIP`, `SKILL_SUBAGENT_STOP`, `SKILL_TRIGGER_PURITY`, `SKILL_PLUGIN_FILTER`) moved into
  AGENTS.md and `docs/runtime-flags.md`; the README and openwiki flag tables are now links; repeated rule text
  points at one canonical copy.

### Not done (owner decisions, recorded in the audit report)
Moving the enforcer's and doctor's built-in self-tests into tests/, deleting the dominance-collapse and
per-skill-tau features, one shared installer helper library, and one shared harness detector.

## [0.64.0] - 2026-10-08

### Added

- **Staged Jev menu (ADR-0087, amends ADR-0086).** The Jev router's wide pass (the whole shelf in chunks of
  at most 250, top 5 per chunk) now has a menu of its own: the shortlist ordered by lift (within-chunk
  probability times chunk size), top 5 (`_jev_wide_rows`). When no tier finishes its rerank (failure,
  refused answer, no time, or the hook's own time limit running out), the turn keeps the first tier's wide menu instead of dropping to the
  embedding menu; a later tier's full route is still tried first. This holds on every harness. The routing
  telemetry gains `stage` (`full` or `wide`). Lift, not raw probability, because a one-option chunk always
  answers 1.0; on 312 replayed wide answers the two find the used skill alike (top 5: 70.8 % vs 71.2 %).
- **`ENFORCER_LEDGER=defer`.** The enforcer writes no ledger row and returns its would-be offer row in its
  JSON output as `skillConciergeOffer`. `ledger.py` accepts a new hook event, `ConciergeOffer`, that logs
  an `offer` or `offer_late` row handed back by the Cline plugin.
- **`ENFORCER_JEV_TIER=<jevd provider name or model id>` (default unset = all tiers).** Limits the Jev
  route to that one tier. When jevd is not answering it also matches a bench tier by endpoint: `typesafe` =
  `ts`, `commandcode` = `cc`, `gateway` = `gw`.
- Tests: `tests/test_jev_staged_menu.py` (new), `tests/test_cline_plugin.py` and `tests/test_jev_router.py`
  (extended). Replay tool: `plans/261008-2151-cline-first-menu-replay/first_menu_replay.py`.

### Changed

- **Cline's Jev calls go to TypeSafe only (`adapters/cline/skill-concierge.cline-plugin.ts`).** Each run
  starts ONE full enforcer pass pinned to jevd's TypeSafe tier (`ENFORCER_JEV_TIER=typesafe`) plus the
  embedding preview. The first model call (2 s wait, inside Cline's 3 s hook limit) carries the full TypeSafe
  menu when ready, else the preview; later calls carry the full menu once it lands. Cline never calls
  Command Code. Live on Cline 3.0.70 (3 turns): the first call carried the TypeSafe full menu at
  751 / 673 / 822 ms. Billing: Cline's Jev calls (two per routed turn) are billed to TypeSafe; Command Code
  serves the other harnesses' full routes. The owner chose this on 2026-10-08 (options: TypeSafe only / keep
  both / Command Code only). An early-menu flag and a TypeSafe backup timer were built and removed before
  release.
- **Every Cline enforcer pass runs with `ENFORCER_LEDGER=defer`.** The plugin no longer sets
  `ENFORCER_LEDGER=0` on the preview pass.
- **Epoch.** Cline offer rows change meaning at this release (see Fixed). Cline offer metrics before and
  after 0.64.0 are different epochs, and any Jev metric that reads `stage` starts a new one
  (`docs/epoch-watch.md`, v0.64.0).
- The 10-second harnesses (Claude Code, Codex, ZCode, OMP, OpenCode) keep the full Jev route, and Command
  Code and DSH keep the full route through jevd's TypeSafe tier (owner's decision, ADR-0087).

### Fixed

- **Cline's offer row described a menu the model did not see.** The full pass logged the turn's offer row
  even when the first model call had been given the embedding preview, so Cline's offer-to-take numbers
  mixed two menus. The row now records the menu the first call carried, tagged `seen` (`full`, `preview`,
  or `late` when no menu was ready). A full-pass row that lands after another menu was
  sent is logged `ev: "offer_late"` (`seen: "later"`), which offer counts never read.

- **The wide-menu safety net now survives the hook's time limit.** The route hands its first wide menu to the
  join as soon as it has one, so a join that times out serves it (`stage: wide`, `err: BudgetExceeded`); an
  independent review had measured the menu surviving only 4 of 10 such runs. With `ENFORCER_JEV_HISTORY=1`, a
  history-skip guard that runs out of time keeps it too (`err: HistorySkip`, `stage: wide`).
- **Wide probabilities are validated like the rerank's.** A NaN, infinite or out-of-range probability fails
  that tier (`ValueError`, recorded in `fell`) and the next tier runs. Before this, a NaN emptied the turn's
  output on every harness and wrote invalid JSON to the ledger.
- **The `ENFORCER_JEV_TIER` pin found nothing when jevd was down**, so Cline would have run without Jev. It now
  also matches the `ENFORCER_JEV_BENCH` tier by endpoint.
- **The deferred final write is guarded.** If the `ENFORCER_LEDGER=defer` value cannot be serialised, the
  enforcer writes the menu alone.
- **The Cline plugin decodes the enforcer's stdout as UTF-8**, so a multi-byte character split across chunks
  (for example the reputation badges) no longer turns into U+FFFD. This defect predates 0.64.0.
- `scripts/calibrate_jev_gate.py live` counts `stage: wide` rows apart from routed turns ("kept the wide menu
  after a failed rerank").
- `tests/test_auto_flywheel.py` no longer reads the machine's real flywheel lock.
- `hooks/scripts/enforcer.py --selftest` expects the `opencode-personal` foreign scope that 0.62.0 (ADR-0085)
  added; it had failed two cross-harness lines since then.

### Documentation

- ADR-0087 records the decisions, the replay numbers (hit@5 on 233 real turns: embedding preview 22.7 %
  corrected from 27.5 %, wide 71.2 %, full 75.1 %), the validator's corrections, the limits and the revert
  paths. The replay's claim that the wide pass fits Cline's 2 s wait on 96 % of turns is retracted: live,
  it took p50 1,786 ms and p90 2,498 ms over 90 Command Code turns, so 36 to 52 % would fit
  (`docs/caveats.md` §26). Replay report: `plans/reports/replay-261008-2151-cline-first-menu.md`;
  validation: `plans/reports/validator-261008-2151-cline-first-menu-replay.md`.

## [0.63.0] - 2026-10-08

### Upgrade notes — Cline users must re-run the installer

- Run `bash adapters/cline/install.sh` from your checkout after updating. Older installs put four
  shims in `~/.cline/hooks/` that load `adapters/cline/skill-concierge.cline-hook.cjs`, which this
  release deletes; until the installer retires them, every Cline prompt and tool call loads a missing
  file, and the new plugin is not active. `doctor` names any leftover shim or old MCP row.

### Added

- **Cline gets a native plugin and an Agent Plugin (ADR-0086, supersedes ADR-0051's file-hook vehicle).** On Cline
  3.0.69+ the file hooks that inject context run detached and their output is discarded, so no
  menu or doctrine had been reaching Cline's model. The new code plugin
  (`adapters/cline/skill-concierge.cline-plugin.ts`, loaded from the checkout through the
  installer-written `~/.cline/plugins/skill-concierge.ts`) registers the SKILL-FIRST doctrine as a
  system-prompt rule; inserts the per-turn enforcer menu right after the prompt in `beforeModel`
  and returns the full message list (Cline replaces the list with whatever that hook returns);
  refuses a blocklisted skill with `beforeTool` `{skip, reason}`, so only that call is refused and
  the turn continues; and logs skill use plus the "not for" echo through `afterTool`
  `appendContext`, leaving tool output untouched. Cline's plugin sandbox allows 3 s per hook, so
  each run starts the full Jev pass (Command Code first, unchanged) beside a fast embedding preview
  that writes no ledger row; the first model call carries whichever is ready, later calls the full
  menu. A generated agent-plugins.org Agent Plugin (`adapters/cline/agent_plugin.py` →
  `~/.agents/plugins/skill-concierge/`) ships the ten plugin skills as `skill-concierge:<name>`
  (dropping the Claude-only frontmatter keys Cline rejects) and the skill-search MCP
  server; the plugin re-syncs it at every Cline session start and doctor flags drift.
- **`ENFORCER_LEDGER`** (default ON): `=0` makes an enforcer run write no offer row. Set only by
  the Cline plugin's preview pass.

### Changed

- **The enforcer offers an installed Cline Agent Plugin's `plugin:skill` rows to Cline**
  (`_cline_agent_plugin_skill`); plain rows keep ADR-0051's roots.
- **Cline's system prompt joins the harness-message lane.** With Cline's `claude-code` provider,
  Claude Code runs underneath and its `UserPromptSubmit` carried Cline's whole system prompt as the
  "prompt"; that now skips before any embed or Jev call (enforcer and `build_keep_off.py`).
- **`adapters/cline/install.sh` takes no options.** It writes the plugin loader, generates the Agent
  Plugin, and retires the old file-hook installer's leftovers: the four shims in `~/.cline/hooks/`
  that carry its "GENERATED by adapters/cline/install.sh" marker (an operator's own hook file is
  left alone) and its skill-search row in `cline_mcp_settings.json` (backed up first; a row not
  pointing at `bin/skill-search-mcp` is left alone). Any option exits 1 with a usage line.
  `adapters/cline/mcp_row.py` now only removes that old row. The plugin sets
  `SKILL_CONCIERGE_HARNESS=cline` when it runs the hook scripts, a job the file-hook bridge did.
- **doctor's Cline row** checks the plugin loader's target and the generated Agent Plugin's
  freshness, warns when an old shim or the old MCP row is still installed (a turn is governed
  twice), and warns while
  `CLINE_SESSION_BACKEND_MODE` is not `local` (a session attached to a running hub runs no plugin).
- **`ledger.py` marks a subagent's `search` row with `sub`,** as it already did for the Skill and
  `get_skill` lanes (ADR-0020), on every harness.
- **`install.sh --no-mcp` is gone:** the installer never merges an MCP row (the Agent Plugin carries
  the server). `scripts/check_mcp_env_parity.py` no longer checks an `adapters/cline/mcp.json`; the
  Agent Plugin's `mcp.json` is generated from `.mcp.json`.
- EPOCH v0.63.0: Cline turns now carry real menus with one offer row per turn, and claude-code
  inner turns fall into `harness_skip`; never pool Cline ledger metrics across this release. On
  every harness, subagent `search` rows now carry `sub`, so search counts that exclude subagents
  shift at this release too.

### Removed

- **The Cline file-hook fallback.** Deleted: `adapters/cline/skill-concierge.cline-hook.cjs` (the
  bridge), `adapters/cline/hooks/` (the `UserPromptSubmit.cjs`, `PostToolUse.cjs`, `TaskStart.cjs`
  and `PreToolUse.cjs` shim templates), `adapters/cline/mcp.json` (the manual MCP descriptor),
  `tests/test_cline_bridge_modes.py`, and the `--file-hooks` option of `install.sh`. On Cline
  3.0.69+ the fallback delivered no menu and no doctrine, and its blocklist deny ended the whole
  turn, which the owner rejected in favour of refusing only the one tool call.

## [0.62.0] - 2026-10-08

### Added

- **OpenCode v2 as the eighth harness (ADR-0085, octa-harness parity).** A native OpenCode v2
  plugin (`adapters/opencode/plugin/` — zero-build `{ id, setup(ctx) }` local-plugin form) with
  full Claude Code feature parity: the skill-search MCP server registered from the shared
  `.mcp.json` via `ctx.mcp.transform` (no manual MCP config anywhere); the SKILL-FIRST doctrine
  injected once per session and the per-turn enforcer block on the first agent-loop model call
  after each admitted prompt (`session.hook("prompt")` + `context` system parts — the prompt
  text itself is never edited); the user-ordered blocklist denied through the `skill`
  permission action by delegating to `skill_guard.py` (`permission.hook("evaluate")`, fail-open
  — the PreToolUse(Skill) gate parity); skill activations and retriever usage logged to the
  shared ledger plus the ADR-0059 "not for" exclusion echo (`tool.hook("execute.after")`); and
  the detached SessionStart self-heal batch fired at plugin setup. New engine roots behind
  `SKILL_OPENCODE_ROOTS` (default ON, one-var revert, in `ENGINE_ENV_KEYS` and pinned in
  `.mcp.json`): `~/.config/opencode/skills` (`opencode-personal`) and `<cwd>/.opencode/skills`
  (`opencode-project:`), with `personal` invocable from OpenCode by construction (its documented
  compatibility read of `~/.claude/skills`) and namespaced plugin rows never invocable (no
  plugin registry — the DSH/Cline lane). The enforcer's `_running_harness()` resolves
  `SKILL_CONCIERGE_HARNESS=opencode` (set by the adapter) → `.opencode` path marker; every other
  harness's foreign-scope tuple gained `opencode-personal` (the completeness test caught the
  class before it shipped). `ledger.py` classifies OpenCode's native `skill` tool (input key
  `id`) and the transform-registered MCP tool ids (`skill-search_search_skills`). The installer
  (`adapters/opencode/install.sh`) registers the plugin path in the global `opencode.json`
  `plugins` array (safe_write, backed up, preserves everything else), re-roots the plugin's ten
  skills into `~/.config/opencode/skills/` with a managed-names marker (the DSH/Cline
  precedent; operator skills there are never touched), and reindexes. `doctor` grows a WARN-only
  "OpenCode integration" row. Tests: `tests/test_opencode_adapter.py` + the foreign-scope
  completeness matrix. EPOCH v0.62.0 (ledger metrics for the new harness start fresh — never
  pool across this config change).

## [0.61.5] - 2026-10-08

### Changed
- **`reputation.py` marks ranked entries the menu cannot show here.** An exact entry whose plugin is
  switched off in Claude Code, or that is not installed, prints as `(off here)` in `list`, and
  `suggest` lists them in one line. The ranking keeps them, so the badge returns when the plugin is
  re-enabled.

## [0.61.4] - 2026-10-08

### Changed
- **`reputation.py list` and `suggest` print grouped, terse reports.** `list` opens with one count
  line, then each tier grouped by family (patterns, `ak`, `vn`, `tk`, each plugin, other) and 🔥 by
  session bucket. `suggest` opens with the next command, then one line of names per action, busiest
  first, with session counts; every name is shown. The skill now tells the agent to relay that
  output as printed, with no recap.

## [0.61.3] - 2026-10-08

### Fixed
- **The OMP installer refreshes a stale marketplace catalog on every run.** When a release was
  installed locally before its push landed, OMP's own marketplace clone stayed on the previous
  version, and later runs took the "Already current" path, which never refreshed it (doctor WARN
  "marketplace catalog stale" on 0.61.2). `adapters/omp/install.sh` now compares the clone's
  version with the checkout's on every marketplace path and runs `omp plugin marketplace update`
  when it lags; if the remote does not carry the version yet, it says to push and re-run.

## [0.61.2] - 2026-10-07

### Fixed
- **🔥 lands on the menu's name for a bare plugin-skill name.** Typing `/bro` (Claude Code resolves it to
  `pstack:bro`) was logged as `bro`, a name the menu never shows, so `pstack:bro` never got its 🔥. The
  usage log now records the menu's name (`pstack:bro`, with the typed form kept as `typed`) for slash
  commands and Skill-tool calls on Claude Code, and the 🔥 counter folds older bare rows the same way.
  A bare name is folded only when exactly one installed plugin has a skill by that name and no personal
  skill does; ambiguous names (`tdd`, `setup`, `teach`, `architect`) stay as typed. One shared resolver,
  `hooks/scripts/skill_names.py`. On this machine: `pstack:bro` 9 sessions, `skill-concierge:doctor` 8,
  `skill-concierge:consult` 5.

## [0.61.1] - 2026-10-07

### Changed
- **`suggest --apply` never adds or removes a ❤️ (ADR-0084).** ❤️ promotions now print as `? ❤️`
  lines beside the reviews and change only when the owner runs their command; `--apply` writes the ⭐
  additions and the removals of entries no longer installed. Usage already has its own badge, 🔥, so
  auto-promotion only made ❤️ grow until it stopped marking the owner's picks.

## [0.61.0] - 2026-10-07

### Added
- **Owner reputation badges on the menu (ADR-0083).** ❤️ house favourite and ⭐ trusted come from
  `~/.claude/skill-concierge/reputation.json` (exact names or patterns such as `pstack:*`; an exact
  entry beats every pattern); 🔥 proven marks a skill invoked in at least 5 distinct sessions in the
  last 30 days, from a digest `auto_promote.py` writes at session start. Badges sit next to the name
  and never move a row. A legend line, shown only when a badge is on the menu, gives the choosing
  rule: among rows that do the task's job as their main purpose, ❤️ first, then ⭐, then the rest,
  preferring 🔥 inside each group. When only 🔥 is on the menu, a one-line 🔥 legend replaces it.
  Badges show on installed and pulled rows only, not on external-catalogue or other-harness rows.
- **Pull-in.** On a whole-shelf turn, a ❤️ or ⭐ skill Jev ranked 6th-10th with `fits` ≥ 0.5 is
  shown under the five rows in an "On the owner's list" block, at most two; the five rows never move.
- **`skill-concierge:reputation` skill and `scripts/reputation.py`** (`list`, `add heart|star`,
  `remove`, `why`, `suggest [--apply]`). `suggest` proposes ❤️ for a 🔥 skill that is unranked or
  only ⭐, ⭐ for an unranked skill used in 2+ sessions in 90 days, and removal of entries no longer
  installed (a use = a Skill-tool load or a `get_skill` read); a ❤️ with no recorded use for 90 days
  prints as a review line only, because the log misses rule-driven use. `--apply` backs the file up
  and writes the promote, add and remove lines, never removing a ❤️. Bad input fails closed (no
  removal from an incomplete installed view or for another harness's plugin, no review from a usage
  log shorter than 90 days).
- **Usage folds onto the menu's name.** The ledger records a personal skill under its frontmatter name
  (`ak:cook`) as well as its directory name (`ak-cook`); 🔥 and `suggest` now count both for the
  directory name the menu shows. Plugin skills in category folders are seen by `suggest`. Offer events record `badges` and `pulled`.
- Switches: `SKILL_REPUTATION=0` (all off), `SKILL_REPUTATION_PULL_MAX` (2), `SKILL_REPUTATION_PULL_FIT`
  (0.5), `SKILL_REPUTATION_PULL_DEPTH` (10), `SKILL_PROVEN_MIN_SESSIONS` (5), `SKILL_PROVEN_WINDOW_DAYS` (30).

## [0.60.0] - 2026-10-07

### Changed
- **A whole-shelf ranking is a lawful skip source (ADR-0082).** Under the router's
  "Whole-shelf ranking" offer the agent may rule `NO SKILL: whole-shelf — <top row>: <what it does>;
  <why this task lies outside it>` instead of running a search; a search stays available when it
  expects a skill the ranking missed. Previews keep the forced search. Doctrine rules 1 and 4 and
  red-flag row 1 say so; the offer's closing line (`WHOLE_SHELF_TAIL`) says so. Evidence: on 305
  organic whole-shelf work turns since 0.52.3, the 22 searches never returned a skill, absent from
  the ranking, that the agent then used (a thin sample; epoch-watch W40 watches it live) (`plans/reports/analysis-261007-2024-forced-search-value-after-whole-shelf.md`).
- **Usage audit counts the third source.** `audit_skill_usage.py` tallies `shelf_skip` when the
  enforcer's own output carried the whole-shelf head and the ruling names that ranking's first row;
  `_skip_verdicts` returns four counts, and the false-skip report names all three sources.

## [0.59.1] - 2026-10-07

### Added
- **SessionStart warns when a session bypasses a running jevd.** `hooks/scripts/doctrine.py` checks, once per
  session, whether jevd answers `GET /health` on loopback while the session's `JEVD_URL` is unset or not a loopback
  `http` URL. The enforcer reads `JEVD_URL` from the environment the harness started with and ignores any other
  shape, so such a session sends every Jev call around jevd with its own keys; on 2026-10-07 a session started from a shell older than `JEVD_URL` did
  exactly that, with a revoked TypeSafe key, and fell to the gateway on every turn. The warning reaches the user
  (`systemMessage`, Claude Code) and the agent (a `JEVD-ENV WARNING` line after the doctrine, forwarded by every
  adapter). Silent when `JEVD_URL` is a loopback `http` URL, the Jev router is off, or jevd is not running; the doctrine is injected
  either way. `SKILL_JEVD_ENV_CHECK=0` turns it off. Tests: `tests/test_doctrine_jevd_check.py`.

## [0.59.0] - 2026-10-06

### Added
- **The index owner's warm relay serves Command Code too** ([ADR-0081](docs/adr/0081-owner-relay-serves-command-code.md)).
  `POST /jev` stays TypeSafe; new `POST /jev/cc` is Command Code, from a fixed two-destination table in
  `vendor/skill-search/skill_search/index_owner.py` (a path picks the destination, so an older owner answers 404 and
  the hook calls Command Code directly). One pool per destination with a liveness check, User-Agent
  `skill-concierge`, a keep-warm GET every 30 s tick for destinations used in the last 30 minutes (keyless, refused
  401, nothing billed), and a request is re-sent only when WRITING it failed, never after it was sent (the old relay
  re-sent then: 3 provider POSTs for 2 calls, now 2). Applies when jevd is absent. Logged in
  `vendor/skill-search/VENDORED.md`. Tests: `tests/test_owner_jev_relay.py`.
- **jevd as the Jev bench's single source** ([ADR-0080](docs/adr/0080-jevd-as-the-jev-bench.md)). When `JEVD_URL`
  names a jevd (`http` to loopback only) that answers `GET /ladder` within 0.3 s, its ladder is the bench: order,
  models, per-call `timeout_s` and `span_s` (Command Code's 5.5 s span is jevd's `span_s`) are configured in
  `~/.config/jevd/config.toml`. The hook still walks the ladder, because a turn is two linked calls that must reach
  the same provider; it pins each call with `X-Jevd-Provider` and `X-Jevd-Budget` and sends no key. The router
  event gains `prov`; `via` reads `jevd`. Unset, or jevd silent: `ENFORCER_JEV_BENCH` applies unchanged, and the
  index owner's relay stays that path's warm route. `scripts/jev_client.py` takes the same tiers;
  `tests/conftest.py` strips `JEVD_URL`. Review fixes: consult widening and `sieve_recall` find the TypeSafe rung of
  jevd's ladder (before, widening went dark when jevd answered); the calibrator sends a jevd tier through the hook's
  `_jev_call` and never re-sends a timeout; the turn clock starts before the ladder fetch and non-English turns never
  fetch it; a jevd with no keys leaves `ENFORCER_JEV_BENCH` in charge; every event the router emits carries `bench`
  (`jevd`/`env`). When jevd answers but every provider fails, the hook does not retry them direct (a judgment
  call). Revert: unset `JEVD_URL`.
- **Command Code is a Jev bench tier** ([ADR-0079](docs/adr/0079-command-code-jev-tier-and-timeout-fall-through.md)).
  `ENFORCER_JEV_BENCH` accepts `cc:typesafe/jev`: Command Code's SystemOne endpoint (`ENFORCER_JEV_CC_URL`, key
  `CMD_API_KEY`, always a direct call, unpinned model because the endpoint accepts only `typesafe/jev`). Its
  `ENFORCER_JEV_CC_TIMEOUT` (default 5.5 s) is both the per-call timeout and the tier's span: Command Code gets the whole 5.5 s and TypeSafe is called only on an error or after 5.5 s with no answer (the owner's interim decision, "at least for now", refined from 5.0 s to 5.5 s by his order "refine the threshold to 5.5s now"; `=3.3` restores the first, cut-over design). Every Jev request now
  sends `User-Agent: skill-concierge`, which clears the Cloudflare 1010 refusal of Python's default.

### Changed
- **Any Jev failure, a timeout included, falls through to the next tier** (ADR-0079; amends ADR-0075, which ended
  the chain on a timeout). A tier that cannot fit the remaining budget is skipped and later tiers are still tried.
  `scripts/jev_client.py` follows the same rule; `_jev_timed_out` is deleted.
- **`ENFORCER_JEV_BUDGET` default and ceiling 3.0 -> 7.8 s** (amends ADR-0061; 5.5 s Command Code span + 1.5 s TypeSafe call + 0.8 s for the catalogue read and thread start-up), and Claude Code's `UserPromptSubmit`
  enforcer hook timeout 5 -> 10 s in `hooks/hooks.json`. The Command Code and DSH adapters, which kill the enforcer
  at 2.5 s, now pass `ENFORCER_JEV_BUDGET=1.6`, so the `cc` tier is skipped there.
- **Trade-off, stated plainly:** measured 2026-10-06 (10 full turns per endpoint), a router turn takes 2.97-9.39 s
  on Command Code against 0.87-1.06 s on TypeSafe. A turn Command Code answers inside 5.5 s is one bill; one it misses
  waits up to about 7.8 s (about 8.9 s of hook time against the 10 s kill), and the late answer is discarded while TypeSafe is
  billed too. In every valid measurement a Command Code turn took 2.3-9.4 s against TypeSafe's 0.7-1.5 s, and the share past the span
  was 2, 2, 3 and 6 of 12 in the valid rounds (the last two Command Code only, at 5.0 s and 5.5 s): a longer span did
  not lower it in that sample, and the ones that missed stall well past it (W38 decides the rate). The owner's DNS change
  (ControlD off, 1.1.1.1) halved the worst connection setup but left server time unchanged. Every router call is now held to its limit by the
  clock (`_jev_call_capped`): urllib's timeout bounds each socket operation, not the call, and without the cap 2 of
  12 live turns lost their Jev verdict after Command Code overran its span. A rerank with under 0.5 s left in its tier is no
  longer sent. With `ENFORCER_JEV_HISTORY=1` a history-caused skip that cannot be re-asked ends the turn without a
  Jev verdict (a judgment call: falling through would bill a whole second turn).
- **Offline callers.** `scripts/jev_client.py` never cuts a span tier (Command Code) before its span, bounded by the
  caller's deadline. Consequence for `consult --fast` (2.0 s per call, 4.0 s budget): Command Code gets the whole
  4 s and TypeSafe then cannot fit, so a slow Command Code spell drops consult's Jev evidence and consult falls back to
  inline analysis, with no double bill. A judgment call pending the owner's confirmation. `scripts/calibrate_jev_gate.py`
  sends the `User-Agent` too and `--endpoint` accepts `cc`.
- **Tests.** New `tests/conftest.py` scrubs every `ENFORCER_JEV_*` variable plus `TYPESAFE_API_KEY` and `CMD_API_KEY`
  before collection; without it 13 router/history tests failed in a shell that had loaded the machine's env. This starts a new epoch for router metrics
  ([`docs/epoch-watch.md`](docs/epoch-watch.md) W38). Revert: drop `cc:` from `ENFORCER_JEV_BENCH`.

### Measured
- **Richer wide-pass skill text does not help** ([report](plans/261006-2350-abc-wide-recall/report.md)). A pre-registered paired test on 200 English turns the offer could not have shaped (Command Code only, through jevd): today's 160-character description 79.0 %, with `when_to_use` first 78.0 %, with 3 flywheel example requests 77.5 %; both not proven (Holm p 1.0), Jev run-to-run disagreement 1 %. The text stays as it is.

## [0.58.0] - 2026-10-04

### Added
- **Consult widens its candidate set with Jev's whole-catalogue top 10** ([ADR-0078](docs/adr/0078-consult-sieve-jev-widening.md)).
  `python3 scripts/consult_fit.py widen` takes the user's request and the `consult_candidates` response (consult now
  asks for `top_n` 40), puts Jev's top 10 first, keeps the sieve rows after them, drops duplicates and cuts to 20;
  each row carries `source` (`jev`, `both`, `sieve`). `skills/consult/SKILL.md` step 2 calls it, and
  `agents/analyst.md` reads a row without a `path` with `get_skill`. Kill switch `SKILL_CONSULT_JEV_WIDEN`
  (default ON, script-side, not in `ENGINE_ENV_KEYS`): `=0` returns the sieve rows with no Jev I/O. Any Jev
  failure falls back to the sieve rows, and the card says `sieve: not widened`. Proof: the pre-registered
  held-out gate (n=29 cases not shaped by a Jev offer) raised recall@20 from 24.1 to 48.3, 7 cases gained and
  0 lost, sessions +6/-0, Holm p 0.0469 (a narrow margin); Jev p90 969 ms
  ([raw](plans/261003-1907-consult-sieve-recall-fixes/reports/iter2-gate-raw.txt)). The cases are single-skill
  turns with generated queries, a proxy, so the effect on real consult requests is unmeasured.
- **Two consult-sieve flags, both default OFF; nothing is enabled.** `SKILL_CONSULT_SLOTS` makes
  `consult_candidates` reserve about 70% of `top_n` for installed skills and return externals after them
  (`blocks` in the response); `SKILL_CONSULT_RRF` orders its per-query lists by reciprocal-rank fusion
  (k = 60) instead of the max raw score. Both are read per call and stay out of `ENGINE_ENV_KEYS`.
  The pre-registered gate failed for every decision: slots 33.7 -> 33.7, RRF 33.7 -> 34.9 recall@20 (n=83); the
  three `consult` SKILL.md query-wording changes failed too and were not applied
  ([verdict](plans/261003-1907-consult-sieve-recall-fixes/reports/phase-03-gate-verdict.md)). A second gate on
  fresh data (both flags together at 40 rows, n=57) failed again: recall@40 28.1 -> 33.3, 5 gained and 2 lost,
  Holm p 0.2266, so both stay OFF.
- **`scripts/sieve_recall.py`**, the held-out evaluation instrument for the consult sieve, used by both gates.

## [0.57.1] — 2026-10-04

### Changed
- **The keep-off map is consent-only** ([ADR-0077](docs/adr/0077-keep-off-map-is-consent-only.md)). Owner's order:
  the list is built only with his consent and never automatically. `setup.sh` no longer builds it and
  `doctor --fix` no longer refreshes it (`fix_keepoff` and `REFRESH_FIXERS` removed; the `Keep-off` row only
  reports). `scripts/build_keep_off.py` prints a proposal and writes nothing; `--apply`, run after his yes,
  saves the map with `"approved_by_user": true`. The enforcer's `_load_keepoff` honours only a map carrying that
  marker, so the unapproved 45-skill map `setup.sh` built during the 0.57.0 release now hides nothing. Guard:
  `tests/test_keep_off_consent.py`. The ledger "taken" count's gaps (`get_skill`, slash and inline takes,
  subagent invocations, collapsed repeated prompts) are not fixed here.

## [0.57.0] — 2026-10-04

### Fixed
- **A relay timeout no longer re-sends the Jev request to the next bench tier.** The owner's relay reports an
  upstream timeout as HTTP 502 `{"error": "TimeoutError"}`; the enforcer only recognised a raw
  `TimeoutError`, so the turn moved on to the next tier and the request was billed twice, against the
  rule that a timeout ends the chain (ADR-0075). `_jev_call` now maps a relay-reported timeout to
  `TimeoutError`. Test: `tests/test_jev_relay_timeout.py` (fails without the fix).
- **`tests/test_port_env_guard.py` failed on a stale git-ignored build copy.** It now scans only files git
  does not ignore.
- **`build_triggers.py` run by hand erased the utterance layer.** It now carries every existing
  `llm_triggers` block (audit included) over and rebuilds the union with the same merge rule. Test:
  `test_build_triggers_keeps_utterance_layer`.

### Added
- **Jev typed questions beyond the router (ADR-0076).** A shared offline client, `scripts/jev_client.py`
  (token-limit batching, rate cap, direct calls), plus `_jev_tokens`, `_jev_typed_user_text` and
  `_jev_redact` in the enforcer.
- **`consult --fast` fit matrix** (`scripts/consult_fit.py`, `SKILL_CONSULT_JEV`, default ON as evidence
  only): one Jev `choice` per sub-goal ranks the candidates, a `fits` floor and an `avoid` check annotate
  them, and any failure falls back to inline analysis. `consult_log.py` takes `--jev`. Its extractor reads
  the MCP `{"result": "<json>"}` result shape. The first live `--eval` was `CHECK: INSUFFICIENT` (n=2 of
  13 runs).
- **Jev sibling-margin filter for flywheel utterances** (`scripts/trigger_filter.py`,
  `SKILL_TRIGGER_JEV_FILTER`). It ships inert: the staging findability gate failed on the name-neighbour
  bar (11/3368 violations against 0 in the control), so no live thresholds file, backfill or
  `corpus_epoch` event exists.
- **Redacted text-only history for the router's rerank call** (`ENFORCER_JEV_HISTORY`, default `0`, plus
  `ENFORCER_JEV_HISTORY_TOKENS` and `ENFORCER_JEV_HISTORY_BYTES`). `calibrate_jev_gate.py` gains
  `replay --gate`, the `hist` variant and `hist-compare`; the recorded verdict was FAIL (follow-up recall
  +1.2 points against +3.0 required), so the flag stays off.
- **`THIRD_PARTY_NOTICES`**: the MIT notice for the ideas and pieces ported from fast-jev-compaction.

### Changed
- **All `triggers.json` writers take the flywheel lock** (`llm_triggers.py`, `build_triggers.py`,
  `doctor.py --fix`, the backfill); `auto_reindex` skips while it is held.
- **The vendored engine re-reads the utterance corpus on every reindex** (`build_index` resets
  `_LLM_TRIG_CACHE`; recorded in `vendor/skill-search/VENDORED.md`).
- Private calibration files are created mode 0600.

## [0.56.0] — 2026-10-03

### Fixed
- **The TypeSafe key could follow a redirect to another host.** `_post_json` used urllib's default opener,
  which on a 301/302/303 re-sends the request as a GET with the `Authorization` header to the new host
  (reproduced on two loopback servers with a dummy token). Every enforcer POST now refuses redirects,
  and the direct Jev call refuses an `ENFORCER_JEV_URL` other than `https://api.typesafe.ai` or a loopback
  host before the key leaves; the calibrator's `call` uses the same pin. Tests: `tests/test_jev_transport.py`.
- **A keyless `calibrate_jev_gate.py wide` overwrote W24's catalogue snapshot.** The snapshot was written
  before the key check; it now is written only after a run holds answers, and one `catalog-<hash>.json` is
  kept per scored catalogue. `curve`/`fit`/`rank`/`policy` no longer print a silent 0/0 when today's
  catalogue has no cached answers: they exit naming the catalogues the cache holds, and
  `--catalog-hash <h>` scores a named one. Cached answers are reused only under the same question shape
  (wording, description cuts, chunk size); answers cached before the shape was stored count as the
  v0.51.0 shape, which is unchanged to date. Tests: `tests/test_calibrate_cache.py`.

### Added
- **The Jev bench (ADR-0075).** `ENFORCER_JEV_BENCH` orders SystemOne tiers — `ts:<model>` (TypeSafe,
  through the warm relay) and `gw:<model>` (the owner's gateway, `https://<FLYWHEEL_LLM_ENDPOINT host>/v1/systemone`,
  its own key and a 2.0 s per-call timeout). A fast failure moves the turn to the next tier that still
  fits the 3.0 s budget; a timeout ends the chain. Unset = TypeSafe alone, as before. The calibrator scores
  any tier with `--model` (plus `--endpoint gw` for a model the bench does not list). Tests:
  `tests/test_jev_bench.py`.
- **The router's ledger event records the model and its env-tunable settings** (`model`, `tier`, `floor`,
  `to`, and `fell` for tiers that failed first).
  A response naming a model other than the pinned one raises `JevModelMismatch`, so the turn falls back
  to the embedding path and the error is visible in W23.

### Changed
- **W24 catalogue-drift trigger tightened (owner's order, 2026-10-03).** `calibrate_jev_gate.py live` now
  flags drift above 5 %, or above 2 % once the replay or live catalogue exceeds 500 skills (was a flat
  10 %). The 494 → 542 move (+9.7 %, 106 names turned over: `pstack` +54, `ouroboros` −21, keep-off and
  blocklist changes, new personal skills) had passed unflagged. The owner confirmed 542 as the correct
  current catalogue. Revert: `w24_trigger` in `scripts/calibrate_jev_gate.py` and the W24 row in
  `docs/epoch-watch.md`.

## [0.55.2] — 2026-09-28

### Fixed
- **git-stash guard: one long option-like word could hold it past the hook timeout.** The 0.55.1 test
  for a `-c` flag cluster used a pattern with a letter run on each side of the `c`, which backtracks
  quadratically on a long word that holds no `c`: one 64,000-character word after a shell name took
  11.8 s, past the 10 s hook timeout, and a timed-out hook lets the command run. The test is now a
  plain linear check (0.04 s for the same word). A timed test covers a 100,000-character word.
- **The 0.55.1 timing claim was overstated.** The work cap bounds the work the guard charges for, but
  Python's own word splitter (`shlex`) is still quadratic in the length of a single word, as it was in
  0.55.0: one word close to the cap takes about 6.5 s, still inside the 10 s timeout. Commands built
  from ordinary words stay near one second at worst.

### Docs
- AGENTS.md (Guardrails, the `git stash` bullet) documents the `-c` and `eval` checks, the too-complex
  denial, and that a heredoc body mentioning the command is denied (write that text to a file first).

## [0.55.1] — 2026-09-27

### Fixed
- **git-stash guard missed `-c` inside a flag cluster.** A shell runs its command string for any flag
  cluster holding `c`, but the guard looked only for a literal `-c` token right after a shell name. So
  `bash -lc '…'`, `zsh -ic '…'`, `sh -xc '…'`, `bash -c -- '…'` and a shell named by a variable
  (`$SHELL -c '…'`, `${SHELL:-bash} -c '…'`) all ran a stash past it. Now any shell name or variable
  followed by such a cluster has every later operand checked as a command. The shell list adds fish,
  mksh, yash, posh, csh, tcsh and pwsh.
- **The guard could run past its hook timeout, and a timed-out hook lets the command run.** Each
  `eval` re-checked the whole rest of the command, doubling the work per `eval`, so about twenty chained
  `eval`s outlasted the 10 s timeout. Only the first `eval` and the first shell word of each command now
  re-check what follows (a later one's words are a subset). Every verdict now also runs under a work
  cap, and a command too large or too deeply nested to check within it is denied with a message
  saying so, instead of being let through unchecked. Deep nesting used to crash the guard, which
  fails open. The slowest command now takes about one second; a 10,000-line script is still allowed.
- Heredoc handling is unchanged from 0.55.0: a heredoc body is still checked as commands, so a
  journal or commit message written through a heredoc that mentions the command is denied. Write such
  text to a file first. A real-git proof covers twelve forms.

## [0.55.0] — 2026-09-27

### Added — ADR-0074: findability is a ratcheted invariant (detection only)
- **Findability sweep and ratchet** (`vendor/skill-search/skill_search/findability.py`). Two read-only probes run against the local index owner:
  - each installed skill's rank for the most distinctive word in its own name, measured the way `search_skills` ranks;
  - how often each skill's own trigger phrases still find it, measured the way the enforcer retrieves.
  - Results are written to `~/.claude/skill-concierge/findability.json` (`SKILL_FINDABILITY_PATH`).
  - The first sweep sets the baseline and warns about nothing. After that, a sweep warns when:
    - a new skill is not in the top 3 for its own name word;
    - a known skill falls out of the top 3;
    - a known skill's own-phrase score drops by ≥ 0.25 to below 0.5.
  - `python -m skill_search.findability --accept <skill>` resets one skill's baseline.
  - The first live sweep found 113 of 149 skills with a distinctive name word outside the top 3 for it. Until now nothing reported this.
- **Automatic sweep after a reindex.** When a reindex embeds or deletes points, `build_index` launches the sweep:
  - detached, from `~`, pinned to the Claude view;
  - throttled to one run per 10 minutes;
  - quiet when the owner is unreachable.

  `SKILL_FINDABILITY=0` disables it. The flag is not index-shaping, so it stays out of `ENGINE_ENV_KEYS`.
- **doctor "Findability" row** (read-only): WARN on any sweep warning, OK with the backlog count otherwise. It never runs a sweep and never calls the owner.
- **`scripts/precision_eval.py --mode findability`:** the pre-registered base-vs-candidate harness. It runs five sets and prints every lost case:
  - W: name words;
  - C: real turns;
  - D: real search queries;
  - N: precision negatives (`SKILL_SCENARIOS_SHADOW_DIR`);
  - G: the GDELT name queries.

### Changed — built and tested, but OFF by default
- **`SKILL_DECLARED_TRIGGERS`** (default 0) covers two changes:
  - exclusion sentences ("Not for …") are no longer indexed as positive trigger phrases;
  - a guarded list-form `when_to_use` becomes separate declared phrases.
- **`SKILL_SEARCH_COMPLEMENT`** (default 0): in `search_skills`, installed rows rank ahead of an external-catalog row that scores within 0.08 of them.
- **Why both stay off:** they failed the pre-registered precision bar.
  - The external rule caused 129 of 131 violations.
  - The phrase fixes alone lifted name-word top-3 hits only from 35 to 36, which left 2 violations against a bound of 1.
- **Next:** v0.56.0 judges them together with a keyword channel. `=1` plus a reindex turns either on for local evaluation.
- **At the shipped defaults the index is byte-identical to 0.54.x.** Both staging builds embedded 0 points; a sorted SHA-256 over all 44,602 points matched, and so did the raw file MD5.

### Fixed
- **doctor:** a check that raises no longer takes the whole report down. It becomes a FAIL row naming the exception, and every other row still reports. The Findability row also checks nested field types, so a malformed `findability.json` gives a WARN instead of a crash.
- **Tests:** the vendored end-to-end indexing test no longer walks the operator's real `~/.claude` skills and plugin cache. It flaked whenever another session edited a skill. The vendored conftest also sets `SKILL_FINDABILITY=0`, so no test can launch a sweep.

- **Owner ports:** the findability sweep and `precision_eval.py`'s owner-URL defaults derive the owner's
  ports through `skill_search.ports`, the same rule the owner binds by.

### Epoch
- `server.py` changed, so by the epoch rule the measurement window restarts at this release's go-live commit.
- Ranking is unchanged at the defaults, so a metric shift across the boundary is environmental, not a design effect.

## [0.54.2] — 2026-09-27

### Removed
- **The Docker embed-shim build files** (`Dockerfile`, `.dockerignore`) are removed from the repo. The
  embed shim itself (`scripts/embed_server.py`, `bin/embed-shim`) still runs standalone; only the Docker
  image build is gone, since ADR-0070 retired it from the deployment path and the built images are
  archived outside the repo. Revert path: `git show 20b9768:Dockerfile > Dockerfile` and
  `git show 20b9768:.dockerignore > .dockerignore` restore both files byte-for-byte.

### Added
- **git-stash guard:** a third `PreToolUse(Bash)` hook, `scripts/git_stash_guard.py`, denies any
  `git stash` in this checkout unless the word right after `stash` is exactly `list` or `show`.
  - Every word of the command is checked, not just the first, so nothing placed before `git` can
    hide it: wrappers and their own options (`nice -n 10`, `time -p`, `sudo -u x`, `env A=1`), shell
    keywords and `case` arms, subshells, `{ …; }`, environment prefixes, an absolute path or `\git`,
    and `git-stash`. A `sh -c`/`bash -c` string, `eval`'s arguments and `$(…)`/backticks are checked
    recursively; `&&`, `||`, `;`, `|`, `&` and newlines separate commands.
  - `git stash -m list` and `git stash -- list` are denied: their first word is not `list`.
  - Quoted text passes (`git commit -m "…stash…"`, `git log --grep stash`, `echo 'git stash'`). An
    unquoted `git stash` is denied even as another program's argument (`echo git stash`): the guard
    fails safe rather than guess which words a program will run.
  - The deny message names `git show <ref>:<path>` / `git diff <ref>`, a WIP commit, or `git worktree
    add` as alternatives. Deliberate obfuscation (split strings, encoded commands) is out of scope.
  - Fails open on any internal error or unparseable stdin; override `GIT_STASH_GUARD=0`.

### Fixed
- **Command Code installer:** the preflight's shape check — added this release, on top of the parseability
  check the per-project `mcp.json` override already had since v0.54.1 — now also covers that project file,
  refusing a top-level JSON array or `"mcpServers": null` there the same as in the user-scope files. More
  substantially, the installer now computes every JSON transform (settings.json, both mcp.json files) fully
  in memory before writing anything or copying the mod; only once every transform succeeds does it write
  each file atomically and copy the mod. A shape wrong enough to pass the top-level preflight but wrong at
  a nested level (`"hooks.SessionStart": null`, or a hook entry whose own `hooks` list holds something that
  is not an object) used to crash mid-run after the mod and settings.json were already written — it no
  longer can, in any of the three files.
- **ZCode installer:** the header now lists every refusal that stops the run before any write, including
  the checkout refusals (a HEAD/version mismatch, a `git/` dir, or git being unreadable) alongside the
  registry ones. The README's release notes for the ZCode downgrade refusal now also mention the refusal
  when the registry has no matching entry, which shipped in the same release but went undocumented.
- **Index owner:** a malformed OR out-of-range port in `SKILL_QDRANT_URL`, `SKILL_OWNER_QUERY_PORT`,
  `EMBED_SHIM_PORT`, or `SKILL_OWNER_EMBED_PORT` used to crash the owner at import (a non-numeric value) or
  at bind (an out-of-range one, e.g. `70000`), before it could even log anything. It now falls back to the
  default port (6333 or 6363) and logs one line to stderr naming the bad value, in both cases.
- **One port rule for every reader:** the rule for turning `SKILL_QDRANT_URL`, `EMBED_SHIM_PORT` and
  the owner's own port overrides into a port now lives in one module,
  `vendor/skill-search/skill_search/ports.py`.
  - The index owner and the search server import it from their own package; `doctor.py`, the
    enforcer and every script import the same module. There is no second copy to drift.
  - The rule: ASCII digits only, the whole value (a trailing newline no longer slips through), 1-5
    characters, 1-65535. `bin/skill-search-mcp` and `setup.sh` run before the package is importable,
    so they keep a native `_safe_port` that now checks the length and converts in base 10, rejecting
    exactly what Python rejects (`"0065535"`, `"000007363"`, `"7363\n"`).
  - A URL rebuilt around a bad or missing port keeps IPv6 brackets. `http://[::1]` used to become
    `http://::1:6333`, which crashed `doctor.py` at import and left the enforcer with an unusable
    store address.
  - A URL with no usable port falls back to 443 for `https`, else to the well-known default, in both
    the derived port and the rebuilt URL.
  - `setup.sh` reads the store port through the same module instead of a `sed` pattern that ignored
    the port of an IPv6 address.
  - `tests/test_port_env_guard.py` fails if any Python file reads one of these settings outside
    `ports.py`, or any shell script expands one outside its `_safe_port` line.
    `tests/test_port_agreement.py` drives every caller's real code, both bash scripts included (the
    launcher's health-check request too), from one shared case table.
- **Installer staging dirs:** the four installers that export a fresh copy through a staging dir beside
  their destination (Claude Code, Codex, OMP, ZCode) now remove that staging dir when the run is killed
  (`EXIT`/`INT`/`TERM`), not just on a normal finish or a checked failure, and prune any staging dir older
  than 60 minutes left over from an earlier killed run before starting a new export. The staging prefix is
  now skill-concierge-specific (`.skill-concierge-staging.*`) rather than a bare `.staging.*` — the OMP
  cache parent is shared by every OMP plugin, and a bare prefix could have pruned another plugin's own
  staging dir. Claude Code, Codex, and ZCode additionally prune a LEGACY bare `.staging.*` left over from
  a run killed under a version before that rename — their own cache parent is skill-concierge's alone, so
  a bare-prefixed dir found there is provably ours too; OMP's shared parent still leaves any `.staging.*`
  alone, since ownership there can't be proven.
- **Installer writes, symlink- and permission-safe:** Command Code's installer wrote its atomic-swap
  helper by hand, and it replaced a symlinked `settings.json` with a plain file (breaking a dotfiles-
  managed setup) and widened a `0600` `mcp.json` to the process umask's default on every run. Every
  installer's own JSON/registry write (Command Code, Claude Code, OMP, ZCode, Cline) now goes through
  one shared routine, `adapters/lib/safe_write.py`: it resolves a symlink to its real target before
  writing, preserves the target's existing file mode instead of the umask default, and swaps in via a
  temp file plus `os.replace` for atomicity. DSH's `cordis.patch.yml` swap now goes through the same
  routine (it was a bare `mv`, with the same symlink and mode damage). The temp file and every registry
  backup are created at `0600` before the target's mode is copied on, so a private file is never briefly
  world-readable, and a backup keeps its source file's mode. `tests/test_installer_write_discipline.py`
  fails if an installer replaces a config file any other way, and each installer's config write has
  its own symlink-and-mode test. Codex writes no config file directly and is unaffected.
- **Doctor:** a Claude Code or OMP install registry file that exists but does not parse now reports "could
  not be read — install state unknown" instead of reading the same as "never installed". It is WARN in a
  normal run and FAILs under `--cutover`, the same rule already applied to an installed copy of unknown
  version. A registry file that was never written still reads as never-installed, unchanged.

## [0.54.1] — 2026-09-27

### Fixed — ADR-0073: the audit scores what the standing order binds; installers repair what doctor flags
- **Audit:** a later continuation part counts only as a real skill name (a used skill, or a hyphenated
  installed one; test and marketplace copies are skipped). Turns opened by a task notification, a
  cross-session message or another harness string stay scored; a program's prompt opens an unscored turn
  in either storage form. A skip ruling copied by a resumed session counts once, and the report adds the
  skip verdicts on work-prompt turns beside the headline.
- **Miner:** the balanced `prompt_intent` sample is chosen by a hash of the prompt text, spread across
  projects, not the first rows in file order.
- **Installers:** a missing install dir or launcher is exported again instead of failing silently; a
  checkout git cannot read, or a staged but uncommitted version change, is refused before any write;
  exports are staged and swapped in; the registry repoint changes only the record the run read. The
  Command Code installer passes its embedded Python through quoted heredocs, so it no longer prints
  `unknown: command not found`; it checks every JSON file it rewrites before writing anything and
  refuses (exit 1, nothing changed) when one does not parse, instead of resetting it to `{}`; and it
  exits 1 when its own verify fails. The ZCode installer refuses to downgrade a newer registered copy,
  refuses when its registry has no matching entry, and checks its registry before exporting anything
  into the cache. Every shipped shell script is
  tested to parse under macOS's stock `/bin/bash` 3.2.
- **Doctor:** the Codex row requires `.codex/hooks.json`; a row whose deployed manifest cannot be read
  reports version None instead of the registry's claim.

### Fixed — index-owner follow-ups after 0.54.0
- The owner's start-up probe treats a missing-loopback address error as "nobody there" on `::1` only;
  on 127.0.0.1 the same error still counts as a foreign listener.
- `doctor --cutover` no longer fails a harness that is present but never had the plugin installed; an
  installed copy of unknown version still fails.
- `setup.sh` starts the owner on the store port it probes and stops (`SKILL_QDRANT_URL` from the environment, else `.mcp.json`) and the
  embed port it has been using throughout (`EMBED_SHIM_PORT` or the 6363 default — `.mcp.json` carries
  no embed-port key).
- Doctor's "Index owner" row shows the database path; its downgrade note says the owner keeps serving.
- Tests: the launcher tests run in a temp dir with a temp database and free ports, so they can never
  start the real owner; the ZCode selftest no longer reads the real install registry; new regression
  tests cover the launcher's fail-open owner start and the owner's loading-state `routes`.

### Docs
- `docs/epoch-watch.md` opens the v0.54.0 epoch (switch 2026-09-27 06:45 +07, commit `dfcbb6b`).
- `SKILL_OWNER_AUTOSTART` wording in README and AGENTS.md; the 0.54.0 upgrade notes carry the switch-over
  rules inline.

## [0.54.0] — 2026-09-27

0.53 is skipped (D7).

### Changed — ADR-0070: a local index owner replaces the Qdrant container and the Docker embed shim
- **One local process, the index owner** (`vendor/skill-search/skill_search/index_owner.py`), grown from the
  warm embed shim: it keeps every collection in one SQLite file, holds the vectors and the embedding model in
  memory, and searches with exact cosine math. It answers on the same addresses as before: Qdrant's REST
  subset on port 6333 and `/embed`, `/health` and `/jev` on port 6363, so no hook, adapter or harness config
  needs a new setting. `SKILL_QDRANT_URL` keeps its name (D2).
- **The engine** talks to the store through a small stdlib HTTP client; `qdrant-client` and the embedded
  on-disk Qdrant mode are gone. Query vectors come from the owner's `/embed`.
- **Autostart replaces Docker's restart policy:** the MCP launcher starts the owner when `/health` does not
  answer, the per-turn hook only on a refused connection, and `setup.sh` restarts it after a reinstall. A
  second start exits on the owner's file lock.
- **The `/jev` relay** (Jev skill router) moves into the owner with the same contract: fixed upstream, the key
  forwarded and never stored, one fresh-connection retry after a reset, no retry after a timeout.
- **Doctor:** owner rows (`/health` and `code_version`, SQLite integrity, point counts, embed parity) and a
  `--cutover` gate that fails any Claude Code, Codex, OMP or ZCode copy below this release; every automatic
  Docker start is gone, and `--fix` stops a revived container instead.
- **Tooling:** `scripts/migrate_qdrant_to_local.py` (copy and verify a live Qdrant store into the owner's
  SQLite), `scripts/archive_qdrant_collection.py`; the legacy enrichment and multi-vector experiment scripts
  are retired, and the `claude_skills_shadow` collection is archived.
- **Tests** run the engine suite against an ephemeral owner on free ports, never the live store.

### Upgrade notes — this release needs a switch-over, not only a plugin update
- The owner memory cost is accepted: about 2 GB steady, 3 GB at startup (D5).
- Follow the switch-over order (D10, TASK-021): stop the Qdrant and embed-shim containers, move the
  migrated SQLite store into place, update Claude Code, start the owner, then update the OMP, Codex
  and ZCode copies and restart every session. An older engine can still search the owner and
  incrementally reindex against it, but it cannot create a collection or a payload index there, so
  every session moves to this release (D6). Skill search is dark for a few minutes during the
  switch. Two execution rules tighten that move: before moving the migrated file into place,
  confirm the staging owner has fully exited and no `-wal`/`-shm` files remain next to it — an
  unclean stop leaves committed rows in `-wal`, which a bare `mv` would drop; and "start the owner"
  on the new release means running this release's `setup.sh`, never a bare
  `python -m skill_search.index_owner` — the shared venv still holds the previous engine (no
  `index_owner` module) until `setup.sh` resyncs it and writes the version stamp.
- Do not run an older `setup.sh` or `doctor.py --fix` after the switch: they start the Qdrant container again.

## [0.52.9] — 2026-09-27

### Fixed — ADR-0072: the installers fail closed (post-ship review of 0.52.7: 1 High, 6 Medium, 10 Low)
- **Codex** (the High): the fast path and the verify step require the launcher, `.codex-plugin/mcp.json`
  and `.codex/hooks.json`, not just the manifest and `skills/`; the fallback copy is staged and swapped
  in, so an interrupted copy can no longer pass as current. The verify step always reads Codex's own
  `plugin list`: not installed → exit 1, disabled → said plainly, no `codex` CLI → a clear error.
- **Quoting:** every installer (Codex, Claude Code, OMP, ZCode, Cline, DSH) passes paths to `python3` and
  `node` as arguments; a checkout path with an apostrophe works.
- **Claude Code registry:** the repoint writes through a symlink, keeps the file's permissions, stops if
  the file changes while it runs, repoints only the refreshed scope, records a commit only for a real
  checkout, and names each backup uniquely. The fallback is staged and swapped in; the launcher's exec
  bit is restored on every path; a missing launcher fails the verify.
- **Checkout test** by file identity (symlinked and case-variant paths still export HEAD); a root whose
  git dir is renamed to `git/` is refused before any CLI call.
- **Doctor:** the Codex row checks the launcher and MCP descriptor; the Claude Code and ZCode rows treat a
  missing launcher as a finding; the Claude Code row reports the deployed version and returns it as
  `version`.
- **Tests** are hermetic (dead Qdrant port, stub `docker`). 15 new installer tests: 12 fail on 0.52.8,
  3 pin existing behaviour and fail when it is broken.
- **Correction.** 0.52.7's entry and ADR-0069 said the Codex installer refuses a disabled plugin
  "before any CLI call" (two read-only calls come first) and implied its verify fails on a missing
  launcher, MCP or hooks file (it only warned until now).

## [0.52.8] — 2026-09-27

### Fixed — ADR-0071: unscored harness turns; clean miner corpus; installers install HEAD's version
- **Audit** (review of 0.52.6: 3 Medium, 4 Low). A list-form harness record — a team relay, a program's
  prompt, an interrupt — opens a turn that is never scored, so its skip ruling is no longer charged to the
  turn before it. Since 2026-07-04: skip turns 976 → 963, false 603 → 591; since 2026-09-19 unchanged.
- **Continuations** are read by meaning: "(no longer continuing x)" and "(instead of a continuation)" are
  fresh rulings; "(not really a new task; continuing)" reads. A later name after a comma must be a known
  skill, so "then re-run the tests" is not read.
- **Bot scheduler messages** ("Meanwhile, Heartbeat check" and three siblings), which the harness marks
  as typed, are not work and not miner prompts.
- **Prompt-intent miner** skips subagent transcripts (945 rows) and reads files in sorted order; its
  selftest checks both orders. Labelled rows 3,514 → 2,534, balanced 396 + 396. Not rebuilt.
- **Installers** (Codex, Claude Code, OMP, ZCode) refuse, before any CLI call or write, when the working
  tree's plugin version differs from HEAD's; the installer tests therefore need the version change
  committed.
- **Correction.** ADR-0068 said every `sdk-…` SDK prompt comes from a program; at least 25 were typed by
  a person through an SDK app. The rule stays as a recorded trade-off (8 audit-window prompts, 15 miner
  rows). Its "team relays out of the verdict turns" was false until this release.
- **Tests.** Negation lines, known later names, the trade-offs, unscored and scored list turns, the
  installers' version check against a fixture repo (fails on 0.52.7), the miner's order and subagent
  rules. 21 audit mutations and 3 miner mutations, each caught.

## [0.52.7] — 2026-09-27

### Added — ADR-0069: Codex and Claude Code installers (owner decision D9)
- **`adapters/codex/install.sh`** keeps an existing Codex registration at this checkout's version:
  `codex plugin marketplace upgrade`, then `codex plugin add`, never `remove`. It refuses a downgrade and
  an installed-but-disabled plugin before any CLI call, exits 1 unless `codex plugin list` shows the
  plugin installed, and exports this checkout into a new cache dir only when the pushed marketplace lags.
- **`adapters/claude-code/install.sh`** runs `claude plugin update … --json -y`, refuses a downgrade
  before and after it, and when the marketplace lags exports this checkout and repoints
  `installed_plugins.json` (backup first, atomic swap). It never touches `enabledPlugins`.
- **Doctor** gains a Claude Code row (installed content vs this checkout, launcher exec bit); the Codex
  row picks the newest version dir numerically and names the installer as the fix.
- **All exporting installers** (Codex, Claude Code, OMP, ZCode) use `git archive HEAD` only when the
  checkout is its own git top level, so a git worktree exports HEAD and a plain directory inside another
  repo is copied as itself.
- **Unverified:** whether Claude Code keeps a hand-repointed registry entry through its own updates, and
  whether a live Codex session loads hooks and MCP from a fallback-synced dir. OMP/ZCode installers have no
  dedicated tests; `CODEX_HOME` / `CLAUDE_CONFIG_DIR` are ignored.
- The first Codex installer failed its independent review (it could uninstall the plugin and exit 0);
  the release carries the fixes, reviewed again finding by finding before the merge.

## [0.52.6] — 2026-09-26

### Fixed — ADR-0068: the harness's own fields decide work; anchored negation
- **Work turns** (review of 0.52.5: 3 Medium, 5 Low). The 0.52.5 list-form rule let in a team runner's
  inbox relays and scaffolding, and they, not typed prompts, drove its false-skip rise. The harness's own
  fields now decide first: a non-human `origin.kind` (task notifications, including 31 plain-text
  ones), a `system` prompt or a program's SDK prompt (1,083 of 1,102 SDK prompts) is not work; the team
  heads are not work and open no turn; "[Image #1] what is this" typed in list form reads; an empty
  prompt is not work.
- **Continuations.** Only a negation of the continuation word itself ("not / instead of / rather than /
  without continuing") or a new task makes a fresh ruling; "(same task, no new search — continuing)" and
  "(not a new task — continuing)" read again. "+ ak-git for the commit" reads its second name.
- **Order.** Transcript files are read in sorted order, so a result never depends on the directory listing.
- **Prompt-intent miner.** Skips programmatic SDK prompts, system prompts, non-human origins and team
  relays; a plain-text notification or a team relay ends a turn. Labelled rows 3,763 → 3,506 (164
  conversational, 93 actionable removed); balanced corpus 440 + 440. The live collection is not rebuilt.
- **Figures** (0.52.4 / 0.52.5 / 0.52.6 readers, same minute), since 2026-07-04: skip turns 970 / 983 /
  967, false 604 / 614 / 601; since 2026-09-19 identical.
- **Correction.** 0.52.5's entry and ADR-0067 misattributed figures: its "+17 turns from list-form
  prompts" were mostly team relays, three of the four moved gaps had other causes, and "138 / 48 rows,
  35 flips" do not reproduce as stated (see ADR-0068).
- **Tests.** Every field rule and team head; the seven negation lines; the file order; the resumed copy
  sorting first; the miner's turn end once per stimulus head from a literal list. 27 audit mutations and
  10 miner mutations, each caught.

## [0.52.5] — 2026-09-26

### Fixed — ADR-0067: work turns by prompt shape; negated continuations; miner turns
- **Work turns** (review of 0.52.4: 3 Medium, 5 Low). The 0.52.4 test dropped every prompt opening `<`
  or `[` — 461 slash commands with arguments, 43 relayed chat messages, pasted content — and counted
  123 plain `/compact` records. A work turn is now decided by the prompt's shape: typed text, a relayed
  chat message, pasted content, a slash command with arguments or a list-form typed prompt is work;
  session builtins, notifications, scheduled tasks, cross-session messages and `/compact` are not.
- **Turns and duplicates.** A typed prompt stored as a list of text and image blocks opens a turn
  (about 210 never did). A record line written twice in one file is read once for every count, and a
  resumed session's copy of a continuation never replaces its own session's.
- **Continuations.** "(new task, not continuing x)" and other negated notes are fresh rulings; the bare
  `USING x (continuing)` reads again, in capitals; "then run the tests" after a comma is not a name.
- **Prompt-intent miner.** A cross-session message, notification, scheduled task or slash command ends
  the current turn, so the tool calls it triggers no longer label the typed prompt before it (35 labels
  flip to conversational, 138 actionable rows drop out). The live collection is not rebuilt.
- **Figures** (0.52.4 → 0.52.5 reader, same minute): since 2026-09-19 identical; since 2026-07-04 skip
  turns 954 → 967, false 602 → 612, continuations 98 (re-read 8 → 7, no earlier use 11 → 10, stale 1).
- **Tests.** Every prompt shape; a duplicated line; a slash command quoted in a tool result, inside and
  before the window; the phase and negated forms; list-form prompts; the resumed-session copy in both
  file orders; the miner's turn end. Sixteen mutations of the audit and two of the miner, each caught.
- Also: `_note_used` loses its unused argument, the listing reuses the module's `datetime`, and a
  non-dict `message` no longer aborts the audit.

## [0.52.4] — 2026-09-26

### Fixed — ADR-0066: the stale-continuation gap counts work turns
- **Stale flag.** The 0.52.3 gap counted every text-only user record as a turn — Stop-hook feedback,
  slash-command records, notifications, cross-session messages — about 11,000 of them against roughly 3,400
  typed prompts, so "more than 5 turns ago" often meant one or two real prompts. It now counts only prompts
  that hand the agent work. Corrected figures: since 2026-07-04 stale 12 → 1; since 2026-09-19 4 → 0 —
  0.52.3's CHANGELOG and ADR-0065 overstated them.
- **Continuation parsing.** The form needs its colon (prose "Using rg (continuing …)" is not a ruling),
  filler words (`then`, `and`, `for`…) are not read as skill names, the quoted `<name>` placeholder is
  skipped, and "(phase 2, continuing)" reads. A slash command counts as earlier use only from the user's
  own prompt, not from a tool result quoting a transcript. A duplicated record line is counted once. The
  `--continuations` listing is in local time, sorted, with self/meta sessions marked.
- **Class sweep.** `scripts/build_prompt_intent.py` (the gate's grounding-corpus miner) now skips the
  harness-message heads the enforcer's lane skips — cross-session messages and idle notices, system
  notifications, scheduled tasks — and `isMeta` records.
- **Tests.** Stop-hook and notification records do not widen the gap; the exact 5-work-turn cut-off; the
  organic split; a foreign `search_skills` does not back a skip; the compact JSON form real transcripts
  use. Each fails when its behaviour is broken (five mutations, each caught by exactly one test).

## [0.52.3] — 2026-09-26

### Changed — ADR-0065: the continuation counter reads every form; a red flag for stale continuations
- **Continuation counter** (review of 0.52.2: 3 Medium, 9 Low). It now reads `(continuing …)`,
  `(continued …)`, `(continuation …)` and several names on one line — the exact `(continuing)` form alone
  was about a third of them. Earlier use is judged from the session before the turn (a load, a `USING:`
  line or the user's slash command), any load of the skill in the turn is the re-read, name forms
  (`plugin:name`, `name`) match, and only skill-search's own `get_skill`/`search_skills` count. New:
  continuations of a skill last used more than 5 turns earlier (the proxy for "not the same task"), an
  organic split (self/meta excluded) and `--continuations` to list each one for hand review. Since
  2026-09-19: 14 continuations (organic 5), 4 re-read, 4 stale.
- **Red-flags row** (owner-approved): "I'm still in <skill> — continuing." → "Only for the same task; new
  work: SEARCH (3)." Standing order 697 → 715 words.
- **Harness-message lane.** `[Cross-session idle notice]` prompts are harness-generated: the ledger held 3,
  none on the lane (2 full offers, 1 intent skip). Added to `_HARNESS_MSG_RE` and its twin in
  `scripts/build_keep_off.py`.
- **Text fixes.** `doctrine.py` no longer says a harness rewrites `get_skill("<name>")`; the audit SKILL.md
  puts the authorized-skip sentence back beside its subject and documents the case-sensitive pre-filter
  and the queued-prompt split. ADR-0064's figures missed the enforcer-run line (302/644 → 309/644) and
  its baselines were form-limited (28 → 92 since 2026-07-04 on the new reader).
- **Tests.** Every continuation form, a same-turn load, name forms, a foreign `get_skill`, a slash command,
  a stale continuation, earlier use before the window and the subagent exclusion (the last two proven by
  breaking the code).

## [0.52.2] — 2026-09-26

### Changed — ADR-0064: continuations are for the same task, and the audit counts them
- **Continuation scope** (owner-approved wording). Rule 3's continuation applies only when the new work is
  the same task; the re-read names `get_skill` (rule 5), with the harness's skill tool as fallback when that
  call is unavailable or cannot find the skill. Review of 0.52.1 showed a continuation could otherwise stand
  in for the search on unrelated work, unseen. Standing order 682 → 697 words.
- **Continuation counter.** `audit_skill_usage.py` reports continuations, how many re-read the skill in the
  same turn, and how many name a skill with no earlier use in the session (read from the whole session,
  before the `--since` window too) — epoch-watch W28's numbers. Since 2026-09-19: 3, all re-read.
- **Audit reader.** A skip is search-backed only by a search made before the ruling (rule 4 read in order;
  since 2026-07-04, 8 turns move from search-backed to false). `--harvest` keeps the judged (first) clause.
  The pre-filter clause for enforcer attachments is restored — 0.52.1 removed it as redundant on a wrong
  review nit, dropping 96 June 2026 enforcer outputs. A wrapped ruling no longer starts on a blank line; a
  markdown-wrapped skill name reads only after a colon.
- **Tests.** Engine-suite leak fixed at the source: `tests/test_jev_relay.py` imported the embed shim, which
  set the live 768-dim model env and imported the engine for the whole pytest process; a later engine test
  then built a 384-dim store with 768-dim vectors. It now imports the shim against a stub engine, restores
  `sys.modules` and the env, and asserts nothing leaked. Found while rebasing the Track B branch, where the
  engine suite runs in the same process. New parser tests: search after the ruling, harvest clause, June
  enforcer head, prose negatives, continuation counter.
- **Corrections.** ADR-0063 said harness adapters rewrite `get_skill("<name>")`; none does (the DSH
  docstring was wrong too) — the single occurrence is pinned by tests. `analyze.py` deep-pull and
  external-take counts rise from the 0.52.1 deploy (continuation re-reads are `get_skill` rows).

## [0.52.1] — 2026-09-26

### Changed — ADR-0063: continuing a skill re-reads it; audit reader fixes
- **Continuing a skill.** The first live 0.52.0 session continued its skill after a restart although the
  offer did not list it, with no search and from memory. Rule 3 now says how (owner-approved wording): line 1
  `USING: <name> (continuing)`, then re-read the skill's body in the same reply with `get_skill` (the
  harness's skill tool only when that call is unavailable), before other work. The re-read stands in for the
  search. `get_skill` is logged as a read, not a new use, so adoption counts stay honest; the exclusion echo
  still fires on it. Standing order 614 → 682 words.
- **Audit reader** (second review of 0.52.0: 0 Critical/High/Medium, 9 Low). A turn's verdict uses what
  the agent had been told when it first ruled — a `SKILL-CHECK:` line arriving later in the turn no longer
  authorizes the skip. Rulings wrapped in markdown need their colon, so `**SEARCH:** q` reads and a bold
  heading "**Search results**" does not; a wrapped re-rule now retracts the old skill. The report splits
  skip rulings into `NO SKILL:` and old `SKIPPING` (epoch-watch W27) and calls the enforcer-run line
  "turns where the enforcer injected". `extract_turn_labels.py` prints usage errors to stderr; the parser
  test no longer leaks the extractor's env defaults into the rest of the test run.
- **Corrections to 0.52.0's text** (in ADR-0063; ADR-0062 stays as accepted): no lower-case rulings exist
  in the store, the extra ones were all markdown-wrapped; the reader-change figures, complete, measured
  19:35 since 2026-07-04 (0.51.1 → 0.52.1 reader): USING 1,843 → 1,916, SEARCH 498 → 516, skip turns
  899 → 925, false 557 → 583, hook-authorized 271 → 262, organic USING 1,036 → 1,066 — reader, not uptake;
  the whole-shelf ranking never judged the external and other-harness annex rows under it. The ADR index
  row for 0062 now says 28 % and "the enforcer's own output".
- **Tests.** Continuation form pinned in the doctrine test and the audit parser; late authorization, bold
  forms, wrapped re-rule and the split skip count covered in `tests/test_ruling_parsers.py`.

## [0.52.0] — 2026-09-26

### Changed — ADR-0062: `NO SKILL: <why>`, whole-shelf offers, a shorter standing order
- **Why.** Asked whether the concierge is friction bolted on, the owner had the standing order and the
  skip token reviewed. Three findings: on an English turn the router ranks the whole catalogue, yet
  both the offer and the standing order told the agent it held "the top few … not the shelf";
  `SKIPPING: none` read as "skipping nothing" and carried no reason; the standing order restated itself.
- **Skip ruling.** Line 1 is `USING: <skill>` | `SEARCH: <query>` | `NO SKILL: <why>` — e.g.
  `NO SKILL: hook-cleared — conversational turn`. Owner's choice. Every enforcer string that names the
  token says it; the five locked `SKILL-CHECK:` signature phrases are unchanged.
- **Offer label.** The router's offer is headed "Whole-shelf ranking for this task (every skill you can use
  judged):" and, when nothing fits, asks for a search with terms the ranking may have missed; embedding,
  fallback and non-English offers keep "Preview … not the shelf" (`_ranked_mandate(..., whole_shelf=)`).
  The router is not named in agent-facing text.
- **Standing order.** 853 → 614 injected words (−28 %): rule 1 teaches the two offer kinds; the library
  doctrine becomes a clause of rule 4, which now also names the router's own skip ground (no installed
  skill does what the turn asks); the red-flags table (ADR-0022) keeps four rows, with the live
  excuses "mechanical", "trivial", "I can handle it unaided" and "I'm confident none fit" named.
  A proposed extra skip source (skip on a whole-shelf ranking without a search) was withdrawn after
  review: confounded evidence, and ADR-0056 rules out a new skip class.
- **Readers.** `audit_skill_usage.py` and `extract_turn_labels.py` read `NO SKILL:` (any case, colon
  required — prose opening "No skill…" is not a ruling), the old `SKIPPING` form, and rulings wrapped
  in markdown (`` `NO SKILL: …` ``, `**USING: …**`). Both take a `SKILL-CHECK:` authorization only from
  the enforcer's own output — one shared check, `_enforcer_output`: a UserPromptSubmit
  `hook_additional_context` attachment whose text starts with the enforcer's own head. The agent's
  text, tool results, file echoes, memory and instructions attachments, other hooks and the session-start
  standing order can all quote the line; none of them counts, so copying a hook line cannot authorize a
  skip. Re-measured 2026-09-26 19:05 against the 0.51.1 reader: the last 7 days are unchanged (130 skip
  turns, 11 false, 107 authorized); since 2026-07-04 hook-authorized goes 270 → 265 while 25 more
  markdown-wrapped or lower-case rulings are read (898 → 923 skip turns). A new report line scopes the
  verdict to turns where the enforcer ran — its offer, consult route or `SKILL-CHECK:` line (baseline
  4/123, 3 %; only 4 events): 7 of the 11 recent false skips were replies to Stop-hook feedback, 6 of
  them in one session. `extract_turn_labels.py --help` now prints usage instead of rewriting the private
  corpus.
- **Tests.** `tests/test_ruling_parsers.py` (both forms, any case, markdown-wrapped, prose not a ruling,
  no authorization from quoted lines — edited files, memory, PostToolUse, another hook, SessionStart,
  `isMeta` — and enforcer-run scoping incl. the consult route); router-label assertions in
  `tests/test_jev_router.py`, now independent of an exported `ENFORCER_JEV_ROUTER`; a doctrine pin, over
  every string literal in the enforcer, that the old token is gone from agent-facing text.

## [0.51.1] — 2026-09-26

### Fixed — deterministic routes match whole words only
- **Why.** A route fired on any substring: `/cook` pinned `ak-cook` to the top of the offer three times
  from `docs.typesafe.ai/cookbooks/…` URLs (ledger, 2026-09-26).
- **What.** `_route_matches` in `hooks/scripts/enforcer.py`: a route whose text begins or ends with a
  name character (ASCII letter, digit, `_`, `-`) must not continue into a longer word on that side.
  ASCII-only so a route written between CJK characters (no spaces) still fires.
- **Replayed.** On the 120-character prompt heads of all 5,196 ledger offer rows: 138 route hits kept,
  3 dropped — all three the `/cookbooks` URLs (one `cook --auto` inside `/ak-cook --auto` is still caught
  by the `ak-cook` route). On the full prompts of the 3,026-turn label corpus: 4 dropped — two
  `/cookbooks` URLs and two `session handoff` hits inside longer words (a hyphenated compound and a
  filename); no skill was used on either turn.
- **Tests.** `tests/test_deterministic_routes.py`: every seeded route, inside-word negatives on both
  sides and on the hyphen rule, punctuation, case, CJK and Vietnamese context. Mutation-checked: the old
  substring rule, a missing leading check, `\w` without `-`, and Unicode `\w` each fail it. An
  enforcer selftest case.

### Added — the epoch-watch W21-W24 report and the offer tail-row measurement
- `scripts/calibrate_jev_gate.py live [--since]`: router rows from the ledger (W23 latency p50/p90, error
  share, relay vs direct; W24 catalogue size vs the replay's catalogue snapshot; tail rows on live offers), and from
  the label corpus W21 (`jev_skip` turns where the agent then used a skill) and W22 (used skill in the
  offer, sliced interactive / SDK or `claude -p` / skill-concierge dev sessions; like `policy`, only
  turns whose used skill is in the catalogue). v0.50.0 rows are left out: its `{p, ms}` rows by shape,
  and its unmarked `{err, ms}` rows by the kind of the same session's earlier row — router error events
  now carry `leg: "router"` (enforcer `_jev_err`), so new rows need no guessing; an unmarked error with
  no earlier row is reported as unattributed, not counted. `--harness` (default `claude`) windows one
  harness; `--since` honours an explicit offset. W24 compares against the replay's catalogue snapshot,
  which only `replay`/`wide` now write. It prints no prompt text (session and turn ids only): the corpus
  is private. Pinned offline by `tests/test_calibrate_live.py` (mutation-checked on its seven filters).
  `extract_turn_labels.py` now keeps the full offered list per turn (`ledger_offered`), not only the
  top 3.
- `policy` prints what cutting low-probability tail rows (the rows after the lead) would cost. Measured
  2026-09-26: a cut at p < 0.01 removes 8 % of tail rows on real skill turns and 3 % on traffic and loses
  1 of 79 used skills found in the tail; at p < 0.05 it loses 14. The top-5 offer stays.

### Measured — TypeSafe keep-alive
- An idle HTTPS connection to `api.typesafe.ai` was reusable after 240 s and closed by the server after
  420 s. The relay's existing single fresh-connection retry covers a stale pooled connection; no code
  change. Details: `docs/epoch-watch.md` (v0.51.0).

### Changed — a stable traffic sample in the calibrator
- The traffic sample is hash-ordered by turn id instead of `random.sample`, so a turn keeps its place
  when the pool changes elsewhere; before, any pool change (the route fix moved 2 turns: 1,751 → 1,753)
  reshuffled the whole sample and orphaned the cached scores. The switch itself re-drew the sample once:
  the wide shelf was re-scored (297 of the 300 turns; 3 have no scores), while the retired mpnet-shelf
  caches now cover about 93 of 300 — `fit` prints its coverage (`traffic_scored`). Re-measured on the
  new sample: traffic skipped 9/297 (3.0 %; the old sample's 2.0 % is not comparable); false NO and
  offer recall unchanged (1/313, 177/237).

## [0.51.0] — 2026-09-26

### Changed — ADR-0061: the Jev skill router replaces the ADR-0060 yes/no leg
- **Why.** Replayed on real traffic, the v0.50.0 gate (one yes/no Noul on the prompt, skip below 0.25)
  scored 206 of 431 turns where the agent really used a skill below its threshold (47.8 %; a live-format
  re-check matched, 21/40) — "commit now pls", "write the session-handoff pls". Its wording and
  threshold rested on 22 hand-labelled prompts that were never saved.
- **What.** For English prompts (`_is_english`), `hooks/scripts/enforcer.py` now asks Jev to rank the
  WHOLE invocable catalogue (`_jev_catalog`, chunked Choice, one call), re-checks the top 10 with a
  Choice plus one `fits` Noul per candidate (TypeSafe's skill-suggestion recipe, wording verbatim), and
  offers the rerank's top 5 (`_jev_decide`). Best fit < `ENFORCER_JEV_FITS_FLOOR` (0.30) takes the fifth
  `SKILL-CHECK:` leg (band `jev_skip`, locked signature unchanged). State carries the conversation
  context read from `transcript_path` (last assistant message tail, last 3 skills loaded).
- **Measured** (313 English positives + 300 traffic turns, live catalogue, live `_jev_decide`): the used
  skill is in the offer 177/237 (75 %) vs 86/237 (36 %) for the 8-row embedding menu; 1/313 real skill
  turns wrongly skipped (1/105 on the September holdout); 2.0 % of traffic skipped. A single "confident
  lead" row was measured and rejected (it lowered recall to 62-65 %).
- **Runs in a worker thread** started before the embed step, joined after retrieval under
  `ENFORCER_JEV_BUDGET` (3.0 s; per call `ENFORCER_JEV_TIMEOUT` 1.5 s). A Jev verdict replaces the
  embedding getaway/actionability gates and the menu on that turn; any failure, malformed answer or blown
  budget leaves the embedding path to decide; embed/Qdrant down → a Jev verdict still serves. Replacing
  the ADR-0009 getaway floor and the ADR-0015 intent skip on English turns was owner-approved 2026-09-26
  (the two gates wrongly skip 24 of 313 real skill turns, Jev 1). Named
  deterministic routes and non-English prompts never ask Jev.
- **Warm relay.** `scripts/embed_server.py` gains `POST /jev`: a fixed-destination relay to
  `api.typesafe.ai` over a shared pool of warm HTTPS connections (key forwarded, never stored; a timeout
  is never retried). Measured end to end: ~0.8-1.0 s per turn warm vs 1.6-2.0 s cold. `/health` lists
  its routes; `setup.sh` rebuilds a shim that lacks `jev`. A shim without the route or not listening →
  one direct call.
- **Calibration tooling, no hand-labelled prompts.** `scripts/extract_turn_labels.py` builds a private
  per-turn corpus from real transcripts (agent rulings as labels) under
  `~/.claude/skill-concierge/jev-calibration/` (mode 700/600 — the repo is public);
  `scripts/calibrate_jev_gate.py` replays it (replay / curve / fit with a time holdout / rank / wide /
  policy) through the enforcer's own catalogue, question builders and `_jev_decide`.
- `_retrieve`'s per-row invocability test moves into `_row_invocable`, shared with the Jev catalogue.
- Ledger rows after an attempted route carry `jev: {ms, wide_ms, conf, fit, via, n, ctx, lead}` or
  `{err, ms}` (plus `outage` when a Jev verdict served an embed/Qdrant outage — the row's `fallback`
  names it too). Probabilities are validated finite and in [0, 1]; nothing escapes the worker thread;
  the whole route is capped at 3.0 s regardless of env; the relay is used over loopback only. Tests:
  `tests/test_jev_router.py` (replaces `test_jev_gate.py`) and `tests/test_jev_relay.py`.
- **Data sent to TypeSafe per English turn:** the prompt (≤ 4 000 chars), the last assistant message tail
  (≤ 1 500 chars), and the catalogue's names and short descriptions (~25-30k input tokens, ~$0.001).
- **Fixed — vendored engine capped at `mcp<2`** (`vendor/skill-search/pyproject.toml`, logged in `VENDORED.md`):
  a fresh install resolved `mcp` 2.x, which removed `mcp.server.fastmcp` (imported by `server.py`), so the
  embed-shim image build failed at its model-bake step. Existing venvs (1.29.0) were unaffected.
- `ENFORCER_JEV_ROUTER=0` (or the ADR-0060 `ENFORCER_JEV_GATE=0`) restores the pre-v0.50.0 path.
  EPOCH v0.51.0 (`docs/epoch-watch.md` W21-W24; W18-W20 retired).

## [0.50.0] — 2026-09-26
### Added — ADR-0060: the Jev needs-a-skill gate (fifth AUTHORIZED-SKIP leg)
- **One TypeSafe Jev call decides whether a turn needs the skill procedure at all**
  (`hooks/scripts/enforcer.py`, `_jev_needs_skill`). After every no-I/O lane and before the embed
  step, a single Noul question asks whether the agent should load a specialized playbook. p < 0.25
  authorizes the skip (ledger band `jev_skip`, `SKILL-CHECK:` signature "Jev needs-a-skill gate");
  anything else falls through to the normal menu. Motivation: the mpnet floor no longer separates
  conversation from work — on 2026-09-26 a pure broadcast turn was offered eight irrelevant skills at
  0.60-0.64 over the 0.45 floor, each costing the agent a mandated search round trip.
- **Fail-open.** No `TYPESAFE_API_KEY`, a timeout (`ENFORCER_JEV_TIMEOUT`, 1.2 s), an HTTP error or a
  malformed answer routes normally; a named deterministic route never asks Jev. Model pinned
  (`ENFORCER_JEV_MODEL=jev-1.13.0`); threshold `ENFORCER_JEV_SKIP_BELOW`. `ENFORCER_JEV_GATE=0`
  reverts byte-identically.
- **Ledger:** every offer row after an attempted call carries `jev` (`{p, ms}` or `{err, ms}`); no call
  (gate off, no key, named route) → no field.
- **Audit:** `skill-usage-audit` counts the new leg as an authorized skip (`_AUTHORIZED_SIGNATURES`
  now five).
- **Tests:** `tests/test_jev_gate.py` (offline: skip, fall-through, fail-open ×4, no-key/kill-switch,
  named route); the chain-hint e2e runs with the gate off.

## [0.49.0] — 2026-09-25
### Fixed — ADR-0059: harness-complete offer isolation, project isolation, the exclusion echo on every harness
- **Offers hold only invocable skills, under every harness** (`hooks/scripts/enforcer.py`). A
  before/after probe from an unrelated directory (six queries × seven harnesses, live index) counted
  96 offered rows the session could not invoke on 0.48.0 and 0 on 0.49.0:
  - Claude, Codex and OMP foreign-scope tuples now include the `omp-*`/`zcode-*` scopes (42
    `omp-managed` and 13 `zcode-plugin` skills had entered those offers as if invocable).
  - **Project isolation** (`ENFORCER_PROJECT_ISOLATION`, default ON): a skill from another project's
    `.claude/skills` (or any `<harness>-project` root) no longer enters the offer — unless the session
    dir or a parent holds a same-named copy (the index keeps one point per name, so a shared kit can be
    scoped to another project). `<project>/.agents/skills` rows stay for every harness that reads that
    convention root (all but Claude).
  - Under **DSH and Cline** the foreign filter was switched off entirely (their plugin registry is
    `None` by design); it now runs, with `personal` kept whenever `~/.agents/skills` is Claude's
    personal shelf — both harnesses read that root.
  - Other-harness annex rows name their own harness (`[omp]`); the hand-typed per-harness label is gone.
- **OMP doctrine tool names** (`hooks/scripts/doctrine.py`): the search tool is OMP's registered
  `mcp__skill_concierge_skill_search_search_skills` (the old name was only OMP's display label), and
  rule 5 keeps `get_skill("<name>")` — `read("skill://…")` resolves only skills OMP itself loaded,
  never the hits rule 5 governs.
- **`SKILL_CLAUDE_SETTINGS`** now moves the hook's USER settings layer too, matching the engine.
- **DSH installer** (`adapters/dsh/install.sh`): it had never produced a loadable patch layer — list
  items appended after a pristine `[]` line (invalid YAML: DSH refused to boot the profile) and every
  entry a bare `- id:` (DSH skips unknown ids; adding needs `- insert:`), so the skill-search MCP row and
  the unlazy stop-hook never loaded on DSH. Now all three entries — MCP server, unlazy stop-hook, and
  the skill-concierge enforcement plugin (newly wired: doctrine, per-turn enforcer, exclusion echo) —
  are insert patches. The new file is built beside the old one, parsed with DSH's own js-yaml and
  DSH's schema (`!!js` allowed, every entry a mapping), and swapped in only when it loads — with a
  timestamped backup; otherwise the original stays untouched and the installer exits 1. Only a
  column-0 `[]` is dropped, so an operator's nested `[]` survives. `doctor`'s DSH row flags both
  broken shapes and a missing enforcement insert.
- **DSH enforcement plugin**: the pre-step handler reads only typed input (`source.kind: "user"`),
  skips subagent sessions (DSH stamps their task prompts `kind: "user"` too — the session header's
  `parentSession` is the signal), takes the session id from the agent's session header (the
  `DSH_SESSION_ID` env var exists only in tool subprocesses), and injects the doctrine once per
  session rather than once per process. Child-process pipes in the DSH, OMP and Command Code
  adapters no longer crash the host when the child exits early (EPIPE).
### Added
- **Exclusion echo on OMP, Command Code, Cline and DSH**: each adapter sends
  `skill_exclusions.py` the payload it builds for the ledger, plus the tool result, and returns the
  skill's own "not for" lines through its host's post-tool channel (OMP `tool_result` content, Command
  Code `afterToolCall` `additionalContext`, Cline `contextModification`, DSH `tools/post-execute`
  `additionalContexts`). The echo now quotes the text the agent actually loaded, falls back to
  every harness's personal skill root when the index is unreachable, and stays silent on a refused
  load (get_skill's error reply). The DSH plugin also records skill
  loads in the ledger. Command Code needs `adapters/commandcode/install.sh` re-run (its mod is a copy);
  the DSH enforcement plugin is now wired (see Fixed below).
- **Re-rule marker**: the doctrine's re-rule line ends `(re-rule: <old>)` and the echo names it;
  `skill-usage-audit` moves the retracted `USING:` into a `re-rules` tally instead of uptake.
- **`doctor`**: the Command Code row warns when the installed mod differs from the repo adapter
  (the installer copies it, so a stale copy was silent).
### Docs
- ADR-0059; `docs/caveats.md` §24 (OQ5 resolved) and §25 (project isolation); the broken §13 link.
- `driftcheck.json` now mirrors README's version badge too (it had drifted to 0.43.1 unnoticed);
  README and the OpenWiki quickstart name all seven harnesses.
- **Epoch boundary** for offer composition under every harness — see `docs/epoch-watch.md` v0.49.0.

## [0.48.0] — 2026-09-25
### Added — ADR-0058: off-list doctrine rule, exclusion echo, row provenance, account-synced skills (default OFF)
Evidence: a local user session's SKILL-FIRST trail (transcript path, session id and prompt text
withheld per the privacy rule in `AGENTS.md` → *Guardrails*).
- **Doctrine** (`hooks/doctrine/skill-first.md`): a skill picked outside the shown hits now has a
  route — line 1 `SEARCH:` → the search → load the body → quote the covering line → `USING:
  <name>` — and a loaded body's own exclusion (a hit's or not) forces an open re-rule in the same
  reply: a new `USING:`/`SEARCH:` line, one sentence quoting the excluding line, and telling the
  user the agent switched. Rule 5 drops "cannot be invoked by name here" for an origin/`disabled_in`
  -gated definition of "counts". Injected body 4,217 → 5,011 chars, once per session, zero per turn.
- **Exclusion echo** (`hooks/scripts/skill_exclusions.py`, new; wired `PostToolUse(Skill|get_skill)`
  in `hooks.json`): deterministically reads a just-loaded skill's own "not for" lines (a description
  sentence, a bold-label line, or a headed section) and echoes them back as `additionalContext` — no
  self-report the agent could omit. Reaches Claude Code and ZCode (both run the plugin's
  `hooks.json`); Command Code, OMP, DSH, and Cline each need their own vehicle and are a follow-up.
- **Row provenance** (`vendor/skill-search/skill_search/server.py`): `search_skills` and
  `consult_candidates` rows drop the slash `command` field on every non-catalog row and gain
  `origin` (which harness's roots hold the copy — 8 families including `claude-synced`) and
  `disabled_in` (present when an installed Claude Code plugin has every installed copy switched off in its merged `enabledPlugins` layers — the per-turn hook's own rule, so a plugin Claude can run is never marked; account-synced rows list every non-Claude harness), plus one response-level `note`. `SKILL_ROW_ORIGIN=0` restores the exact
  pre-provenance shape.
- **Account-synced skills** (`vendor/skill-search/skill_search/skills_discovery.py`):
  `~/.claude/skills/synced/<bucket>/<name>/SKILL.md` — exact depth, only names the bucket's
  `manifest.json` lists, real-path-guarded against a symlink escape — indexed as
  `anthropic-skills:<name>`, scope `claude-synced`, carrying `creatorType`/`source`. The enforcer
  gate keys on **scope**, never on the spoofable `anthropic-skills:` name (a plugin can be published
  under that name and still load); the scope is foreign to every harness but Claude Code and
  deliberately excluded from the cross-harness foreign annex and from `skillOverrides`/third-party
  utterance and capsule generation. **Ships default OFF** (`SKILL_SYNCED_ROOTS=0`) — flipping it on
  is a separate, reviewed step once every harness cache is at ≥0.48.0.
- **Curated trigger layer** (`triggers-curated.json`, operator-owned, beside the utterance corpus):
  takes the first trigger slots within the existing `TRIGGERS_MAX` cap — phrases replayed from real
  routing misses, not generated. Fail-open with one stderr line on a malformed file; no doctor row
  (the ADR-0030 operator-owned-file precedent).
- **`scripts/engine_env.py`** (new): the single `ENGINE_ENV_KEYS` list every reindex path
  (`auto_reindex.py`, `auto_flywheel.py`, `flywheel.py`, `doctor.py`, `setup.sh`) now forwards
  from — closes the ADR-0026 env-forwarding-gap class structurally instead of one path at a time.

Full rationale, the two partial ADR supersessions (ADR-0034, ADR-0056), and the accepted follow-ups
(a pre-existing Codex/OMP foreign-scope gap; the open question on `disabled_in`'s harness scope):
[ADR-0058](docs/adr/0058-off-list-rule-exclusion-echo-row-provenance-synced-default-off.md).

## [0.47.3] — 2026-09-25
### Fixed — Command Code: personal shelf, unsupported hook events, stray root SKILL.md (ADR-0057)
- **Command Code's `personal` scope follows the live shelf.** ADR-0038 made `personal`
  (`~/.claude/skills`) always foreign under Command Code, but on the reference machine
  `~/.commandcode/skills` is a symlink to `~/.claude/skills` (verified live), so every personal skill
  was pushed out of the offer into the "other harness" annex. `_foreign_scopes()` now adds `personal`
  only when `~/.commandcode/skills` does NOT resolve to `~/.claude/skills` — the ZCode rule, through a
  shared `_resolves_to_claude_personal()`. A machine without the symlink behaves exactly as before.
  Selftest (6c) pins both branches.
- **Installer strips `PreCompact` too.** Command Code accepts only `PreToolUse`, `PostToolUse`, `Stop`
  and `SessionStart`; a `PreCompact` key copied in from Claude settings showed up as
  `unknown hook event` in the TUI. `adapters/commandcode/install.sh` now removes it alongside
  `UserPromptSubmit`.
- **doctor: two new Command Code warnings** — any hook event outside the supported four, and a stray
  `SKILL.md` file at the root of `~/.commandcode/skills` or `~/.agents/skills`, which makes Command
  Code discard every skill in that root (observed: 0 skills listed, 647 once the file moved out).
- **doctor `--selftest` passes again.** v0.47.0 added the `keepoff` auto-fixer without updating the
  selftest's fixer allowlist, so `doctor.py --selftest` failed with an `AssertionError`.

## [0.47.2] — 2026-09-25
### Fixed — settings backups are capped at the newest 5
- `scripts/apply-overrides.py` wrote a full copy of `~/.claude/settings.json` (`.bak-skillconcierge-<stamp>`)
  on every setup / SessionStart self-heal run and never deleted one: 82 had piled up on the reference
  machine, each carrying the `env` block's secrets in plain text. It now keeps the newest
  `BACKUP_KEEP` (5), ordered by mtime with the name as tie-break (the pid in the stamp is not
  fixed-width, so name order alone is not arrival order), and logs each deletion.
- Pruning runs only after the atomic settings write and never raises: an undeletable old backup
  prints `prune skipped` and the override write still lands. `glob.escape` guards a non-default
  `SKILL_CONCIERGE_SETTINGS` path. Selftest covers the cap, legacy epoch stamps, and the
  undeletable-backup case (fails with the guards removed). Independent review, two passes.

## [0.47.1] — 2026-09-15
### Changed — ADR-0056: SKILL-FIRST doctrine + enforcer strings rewritten (writing-for-agents audit)
Evidence: `plans/reports/audit-260915-1125-doctrine-writing-audit.md` (line-by-line findings) and
`plans/reports/review-260915-doctrine-writing-for-agents.md` (independent review, two passes).
- **One definition of a lawful skip** (`hooks/doctrine/skill-first.md` rule 4): exactly two
  sources — a `search_skills` call shown in the reply whose hits are not even loosely adaptable,
  or an enforcer `SKILL-CHECK:` line that itself states the turn is non-task / conversational /
  harness-generated / a self-recap (it authorizes the ruling it states; "may be real work" is an
  order to SEARCH). Before, the token line, rule 4, Red-Flags row 7 and the library section gave
  three different answers, and the getaway leg pre-authorized "trivial" turns the doctrine
  refuted — the gap an agent escapes through. "Trivial" is gone from the getaway leg; the
  skip criterion after a search is now checkable ("state, for the top hit, what it does and why
  this task lies outside it").
- **Phantom pointer retired**: `find-skills` is not an installed skill on any harness; the doctrine,
  `MANDATE` and the getaway leg escalate to a term-rich `search_skills` re-query (2–3 intent+domain
  phrasings — the raw prompt is what just scored below the floor), `get_skill` when a hit's fit is
  unclear. Selftest pin updated.
- **Rule 5 generalised** to every hit marked external or other-harness (the enforcer already
  rendered a foreign block with the same `get_skill` path); harness-specific "Skill tool" wording
  replaced by "cannot be invoked by name here" in doctrine and annex/foreign blocks.
- **Pruned from the injected body** (8,074 → 4,238 chars, about 1,000 tokens per session on every
  harness): the stale `~500` catalogue cache (live index 2,714 points), the ADR-0054 label, the
  EFFORT v0.4.0 history note (kept in the file header outside the markers), the rule-6 grouping
  parenthetical written for a 7-row table, rule 4's preview of that table, the CHAIN-HINT row the
  per-turn line already states, the three Not/Yes pairs that spelled the banned outputs, and the
  no-op sentences ("Obey…", "Execute.", "match the symptom…", the token rationale).
- **Enforcer strings** (`hooks/scripts/enforcer.py`): token syntax unified with colons
  (`USING: <skill> | SEARCH: <query> | SKIPPING: none`) in `MANDATE` and the ranked header;
  `MANDATE` no longer claims "shown skills" on the two paths that show none (refusal guard,
  retrieval fallback); intent and selfref legs gain "if the turn hands you work, route it
  (SEARCH/USING)" (parity with the harness leg); harness leg drops its maintainer taxonomy;
  `CONSULT_MANDATE` drops the ADR label, the funnel exposition and the operator kill-switch footer
  (documented in README/quickstart; selftest inverted to keep it out). The four locked audit
  signatures are unchanged and remain absent from the doctrine — pinned durably by the new
  `tests/test_doctrine_text.py` (signature absence, no phantom pointer, no cached count).
- **`hooks/scripts/doctrine.py`**: the OMP rewrite of the consumption hint targets
  `get_skill("<name>")` (the reworded rule 5) and its selftest now adapts the LIVE doctrine body —
  the old fixture kept passing while the real body had drifted off the rewrite target. Harnesses
  with no slash-command form (OMP, DSH, Cline) no longer render the search tool twice: the
  now-identical `or:` bullet is dropped after the rewrite.
- **Selftest hermetic**: case 0041 (multi-intent render) pins `MULTI_INTENT`/`CHAIN_PROJECTION` ON
  locally — under the ADR-0055 env trial `--selftest` had started failing on HEAD.
- **`adapters/omp/install.sh`**: "already current" now requires the cache **manifest** to carry the
  SSOT version, not only the registry record — `omp plugin upgrade` can record the new version
  while pulling old content from a not-yet-pushed remote, which the verify step then caught too
  late.
- Docs: openwiki `enforcement-gate.md` doctrine summary, epoch-watch v0.47.1 (trail-side epoch:
  ledger watches W1–W6 continue, trail metrics re-baseline; W7 getaway follow-through, W8
  not-invocable takes), ADR-0015 status note, ADR index, AGENTS.md pointer, audit-script docstring.

### Changed — ADR-0055: multi-intent offers off (Claude trial), ROUTE projection pending
- Operator config, no code change: `ENFORCER_MULTI_INTENT=0` set in Claude `settings.json` env
  after the human-prompt backtest of the v0.46.0 epoch showed no lift (84 multi-intent offers →
  5 with ≥2 takes, 6 %, vs single-intent control 7/98, 7 %) at ~245 chars on about half of all
  offers, with live false positives on one-intent prompts. Other harnesses keep the code default.
  ROUTE projection stays ON until epoch-watch v0.47.0 W6 has ≥30 clean human-prompt projections.
  Revert = delete the env line. [ADR-0055](docs/adr/0055-multi-intent-off-projection-pending.md).

## [0.47.0] — 2026-09-15
### Added — ADR-0054: harness-message lane + the v0.46.0 usage-audit fixes
Evidence: `plans/reports/audit-260914-2325-concierge-usage-strengthen.md` (first epoch-scoped
audit of daily use; adversarial + over-engineering reviews recorded in the report).
- **Harness-message lane** (`hooks/scripts/enforcer.py`, `ENFORCER_HARNESS_SKIP`, default ON):
  prompts whose head is `<task-notification>`, `<system-reminder>`, cross-session/teammate
  messages, "[Request interrupted…", "This session is being continued…",
  or an OMP `omp-msum` summarizer wrapper are authorized to skip BEFORE the refusal guard,
  consult route, embed and every Qdrant round-trip — 344/581 decisions in the v0.46.0 epoch
  were such text and 168 got a full preview. Ledger band `harness_skip`; a fourth
  `SKILL-CHECK:` leg (locked signature "harness-message lane", mirrored in the audit
  script); no chain hint on this leg. Selftest section (14) pins 10 firing shapes and 6
  human/worker/pasted non-fires.
- **Deterministic routes: config-driven, default ON, before embed** (`ENFORCER_DETERMINISTIC=0`
  disables). `_route_hits` (pure) replaces `_deterministic_hits`; a named skill leads at
  1.0 even when retrieval found it lower (retrieved twin dropped, real description kept),
  and survives an embed/Qdrant timeout via the fallback mandate.
  `config/deterministic-routes.json` seeded with the epoch's 11 named-and-missed prompts
  (`unlazy`, `ak-cook`, `progress-map`, `vn-gov-docx`, `ego-browser`, `session-handoff`,
  `commit & push` → `ak-git`).
- **Keep-off activated** (ADR-0011): map lives in `~/.claude/skill-concierge/keep-off.json`
  (durable home; `config/keep-off.json` is the empty seed); `build_keep_off.py` excludes
  harness-shaped offers, exempts keep-on members (inline USING takes are invisible to the
  ledger) and defaults its window to the v0.47.0 epoch; `doctor` gains a `Keep-off` check
  and `--fix` regenerates on every pass (`REFRESH_FIXERS`); `setup.sh` builds the map at
  install (inert until ≥40 clean offered turns).
- **Routes honour the ADR-0034 invocability invariant**: where `personal` is foreign
  (Command Code, DSH, Cline, divergent ZCode) a bare route target must pass the
  invocable-twin test or the route stays inert (selftest 6c, from code review).
  `tests/test_harness_regex_parity.py` pins the generator's regex mirror byte-identical.
- **`dsh-personal` / `cline-personal` foreign everywhere**: added to every harness's
  `_foreign_scopes` tuple + compound labels; the foreign annex skips a row whose bare name
  is already in the installed offer (re-rooted twins such as `doctor` beside
  `skill-concierge:doctor`, 27/581 offers).
### Changed
- **Timeout defaults** `ENFORCER_EMBED_TIMEOUT` 0.35 → **0.5 s**, `ENFORCER_QDRANT_TIMEOUT`
  0.10 → **0.25 s** (all 53 `qdrant_down` rows at 101-106 ms, all 21 embed timeouts at
  359-381 ms — censoring at the cap; successful p90 257/87 ms). Revert via the env vars.
- **`analyze.py` fallback line counts outage values only** (`OUTAGE_FALLBACKS`); the
  conversational/refusal/harness legs report through the band histogram (the old truthy
  test read 39 % where the outage share was 13 %).
- Operator config (not code): 7 daily-used name-only skills added to always-on
  (`progress-map`, `vn-gov-docx`, `vn-editor`, `officecli-xlsx`, `skill-concierge:consult`,
  `tk-research`, `session-handoff`); `ENFORCER_ANNEX_MARGIN=0.0` Claude-side trial.
- Epoch watch v0.47.0 section; ADR index; version mirrored to 0.47.0. EPOCH v0.47.0.

## [0.46.0] — 2026-09-06
### Added — ADR-0053: cross-harness plugin-offer gates (strict installed+enabled everywhere)
- **OMP joins the Claude plugin gate** (`hooks/scripts/enforcer.py::_plugin_gate_ok`):
  namespaced plugin rows (`plugin:`/`omp-plugin:` scopes) now demand membership in
  `INVOCABLE_PLUGIN_IDS` under omp too — the set already computed from the claude registry
  (merged settings layers) UNION the OMP registry (per-entry `enabled`), mirroring what
  OMP's own provider loads. Closes two live-proven v0.45.0 violations: repo-local-disabled
  `ponytail:*` offered at 0.886 top-of-menu in a real omp session; OMP-registry
  `enabled:false` plugins still offered. `None` (unreadable registries) still filters
  nothing.
- **DSH + Cline drop namespaced plugin rows** from offers and chain-hint/ROUTE
  successors: no skill-plugin registry exists in either harness (ADR-0050/0051), so such
  rows were never invocable there; the foreign annex remains their labeled NOT-invocable
  surface. Previously the ADR-0034 foreign filter was inert (INVOCABLE None) and indexed
  plugin rows of any provenance entered the main offer.
- **Codex/Command Code/ZCode keep lane semantics** (the foreign/twin filter already
  settles their rows; ZCode's twin resolves from its own enablement-filtered registry).
  Codex's own `codex-plugin` scope stays ungated (TOML enablement not stdlib-parseable
  on the dependency-free enforcer floor) — standing caveat, deliberate non-goal.
- Stale docstring fixed in `_invocable_plugin_ids` (the OMP loop DOES apply the merged
  settings-layer view — code was right, doc wrong; matches OMP provider behavior).
- Enforcer selftest §plugin-enablement gate extended (omp survive/drop/UNKNOWN/flag-off,
  dsh+cline namespaced-drop/plain-pass, lane-pass for codex/commandcode/zcode).
  EPOCH v0.46.0 — never pool offer-composition metrics across it. Kill-switch
  `ENFORCER_PLUGIN_GATE=0` reverts all harnesses byte-identically.

## [0.45.0] — 2026-09-05
### Fixed — ADR-0052: plugin skills correctly first-class (layered enablement + root-relative scan + session gate)
- **Layered enablement at index time** (`vendor/skill-search/skill_search/skills_discovery.py`):
  plugin enablement is now the machine-wide UNION across the user settings file AND
  every registered project's `.claude/settings{.local,}.json` (`~/.claude.json`
  `projects` registry). A plugin is excluded only when the USER file says false AND no
  layer anywhere re-enables it. Live bug closed: `agent-skills@addy-agent-skills`
  (user-false, project-re-enabled) had 25 invocable skills indexed nowhere. A readable
  registry that yields zero kept plugins is a POSITIVE empty — no fallback resurrection.
  Kill-switches: `SKILL_PLUGIN_LAYERED_ENABLEMENT=0`, `SKILL_CLAUDE_PROJECTS_FILE`.
- **Root-relative plugin scan, registry-derived ids** (same file): Claude plugin
  skills enumerate per `installPath` (`skills/*/` + one nested depth, phantom-guarded)
  and are named from the REGISTRY KEY. Structurally unreachable: retained old versions,
  plugin payload trees (live phantom `examples:workflow`), `temp_git_*` marketplace
  clones. The whole-cache glob + `sub[si-2]` heuristic survives only as the
  manifest-unreadable fallback and under `SKILL_PLUGIN_FILTER=0`.
- **Per-session enablement gate** (`hooks/scripts/enforcer.py`): `ENFORCER_PLUGIN_GATE`
  (default ON) — Claude sessions demand membership in the (already layer-merged)
  `INVOCABLE_PLUGIN_IDS` for `plugin`-scope offer rows and chain-hint/ROUTE
  successors; `None` filters nothing (ADR-0034 contract); other harnesses untouched.
  Live bug closed: `ponytail:*` offered in the project that disabled it. Epoch note:
  offer-composition metrics change epoch at v0.45.0 — never pool across it.
- **Test-isolation repair** (`vendor/skill-search/tests/conftest.py`): the hermetic
  fixture now pins the ZCode/DSH/Cline harness seams (fixture drift from
  ADR-0042/0050/0051 leaked the live `~/.zcode` cache into discovery and
  disk-signature tests — 12 pre-existing suite failures, all one class). Full engine
  suite green: 77 passed.
- New discovery tests: layered-enablement union (re-enable beats user-disable;
  false-everywhere excluded; project-disable alone never excludes; unreadable
  projects file degrades), root-relative scan (examples tree, registry naming,
  temp clones), scope/scope-parity preserved. Enforcer selftest gains the
  plugin-enablement gate section. Verified: full engine suite 90 green, root tests
  green, enforcer selftest OK with the new marker, driftcheck 0, dev-engine live
  probe, independent blind validator (plans/reports/).

## [0.44.1] — 2026-09-01
### Fixed — ADR-0051 §4 caveat closed: Cline MCP tool naming live-verified
- **Live verification** (2026-09-01, Cline CLI 3.0.60): MCP tools surface **flattened**
  as `<server>__<tool>` (`skill-search__search_skills` / `skill-search__get_skill`) —
  there is no `use_mcp_tool` in the model-facing tool surface. Provenance: the CLI is
  built on the Claude Agent SDK (embedded `@anthropic-ai/claude-agent-sdk` confirmed in
  the shipped binary), matching the tool surface observed live in-session. The phase-1
  **payload shape** (`postToolUse:{toolName, parameters}`, `userPromptSubmit:{prompt}`,
  `taskId: conversationId`) is confirmed **correct** from the binary's own hook-contract
  construction — only the tool *naming* needed the fix.
- `hooks/scripts/doctrine.py` — the `cline` branch now renders the flattened
  `skill-search__search_skills` form instead of the classical
  `use_mcp_tool(server_name, tool_name)`.
- `adapters/cline/skill-concierge.cline-hook.cjs` — `tool_result` capture gains the
  flattened MCP-name lanes (args forwarded directly, no `{tool_name, arguments}`
  wrapper) and accepts the live Skill tool name `skills` alongside `use_skill`;
  the `use_mcp_tool` branch is kept for classical Cline surfaces.
- ADR-0051 itself is untouched (immutable); the resolution is recorded here, in the
  ADR index row, and as dated evidence comments at both fix sites.

## [0.44.0] — 2026-09-01
### Added — ADR-0051 Cline hepta-harness parity: Cline CLI/SDK joins as the seventh first-class citizen

- `adapters/cline/` — native file-hook enforcement vehicle (no TS adapter): a zero-dependency
  bridge (`skill-concierge.cline-hook.cjs`) dispatched by generated `UserPromptSubmit.cjs` /
  `PostToolUse.cjs` shims in `~/.cline/hooks/`; the operator's own extension-less bridges are
  never touched (Cline co-fires same-event hook files and merges `contextModification`
  strings — `hook-file-hooks.ts mergeHookControls`). `install.sh` is idempotent: shims,
  backed-up MCP merge into `~/.cline/data/settings/cline_mcp_settings.json`, skills root.
- `SKILL_CLINE_ROOTS` discovery (`cline-personal` / `cline-project:<abspath>`), forwarded by
  `auto_reindex._mcp_env()`; `=0` + reindex reverts byte-identically.
- Enforcer: `cline` harness identity (`SKILL_CONCIERGE_HARNESS=cline|cline-cli` → `.cline`
  path marker), `UNDER_CLINE`, foreign scopes = every other harness's scopes, registry-None
  twin policy + filesystem twin on Cline's two roots, selftest pins. Doctrine gains the
  `use_mcp_tool(server_name, tool_name)` cline rendering (phase-1 assumption, live
  verification pending — ADR-0051 §4). `.mcp.json` carries `SKILL_CLINE_ROOTS`;
  `check_mcp_env_parity` + `driftcheck.json` mirror the cline surface; `doctor.py` gains
  `check_cline` (WARN-only). Version 0.44.0 across the manifest mirror set.

### Added — OMP installer parity: verified CLI refresh + checkout-sync fallback (ZCode §2-6 shape)

`adapters/omp/install.sh` now reads the `plugin.json` SSOT version, short-circuits when the OMP
deploy already matches it, refreshes via the omp CLI **with a verified outcome** (the CLI can
silently lag — OMP sat at 0.30.1 against a 0.38.0 SSOT once), and falls back to a manual sync
from the checkout when the CLI does not reach SSOT: `git archive HEAD` → the versioned cache
dir `cache/plugins/skill-concierge___skill-concierge___<v>/`, exec bits ensured, then a backed-up
registry repoint (`installed_plugins.json`, list/dict-tolerant like doctor's reader). A
one-directional guard refuses to sync a checkout OLDER than the deployed copy (the launcher's
ADR-0042 doctrine — ZCode's installer lacks this guard). The verify block gained the ZCode §6
checks (cache manifest version, launcher exec bit, enforcer byte-identical to HEAD, doctor's
`OMP integration` row, restart note). Unchanged by design: no `~/.omp/agent/mcp.json` write and
no `--mcp-fallback` flag — installing the OMP fallback alongside the plugin is the caveats §22.3
duplicate-server hazard.

## [0.43.1] — 2026-08-30

### Changed — consult-intent phrase class v2, widened from replayed ledger evidence

The first live routed-task miss (session 4ea5ee04, 2026-08-30): *"which set of skills
that we should be using…"* slipped all three v1 anchors — intervening words, we-form,
progressive tense — so the reflex offer answered instead and the model recovered the
consult lane on its own judgment. Per the epoch-watch W1 rule (widen only from
replayed ledger evidence, never vibes), v2 makes the anchor pairs windowed
(which/what … skills … modal … i/we), accepts the plural pronoun, and adds
`_CONSULT_NEG_RE` guards holding out the blind tester's parked over-fires
(past-conditional "should I have used", reflexive past "did you use", org-talk
"skills gap"). Selftest pins grow to 10 fire / 8 silent; the exact live-miss
phrase now routes, both parked over-fires stay silent, and "what skills can we use"
(the tester's v1 under-fire) now fires. `SKILL_CONSULT_ROUTE=0` unchanged.

## [0.43.0] — 2026-08-29

### Added — consult-intent routing: ADR-0049 phase 2

The enforcer now ROUTES deliberation-shaped turns to the consult lane instead of
answering them with the reflex offer. A high-precision English phrase class
("which skills should I use…", "plan a skill strategy", "best combo of skills",
"consult which skills fit", "curate the skills…") makes the turn emit a
`CONSULT-ROUTE` mandate (`reply line 1 = USING: skill-concierge:consult`) and return
BEFORE the embed/retrieve pipeline — the funnel runs its own wide sieve, so the
reflex offer's I/O is pure waste on those turns. Subagent sessions never route
(ADR-0020 `agent_id` suppression); the ledger kind `consult_route` carries the
prompt verbatim so false routes can be replayed from the ledger before the phrase
list is widened. Routed consults default `--fast` (deep on request). Kill-switch:
`SKILL_CONSULT_ROUTE=0`. Selftest pins: 8 fire / 6 silent + mandate render + gate;
live probes green (route / subagent fallthrough / kill-switch). The deployed hook
picks the routing up at the operator's plugin update.

## [0.42.0] — 2026-08-29

### Added — consult: a deliberation layer over the reflex layer (ADR-0049)

An opt-in, reasoning-driven skill-chain curation step, designed from a live practice
run (the funnel executed manually on a real task before being built). Four parts:

- **`skill-concierge:consult` skill** — the funnel: distill sub-goals → wide sieve →
  admit sieve misses → mandatory analyst-subagent deep body reads (`agents/analyst.md`
  template, strict JSON, untrusted-bodies security) → compose with session context →
  RUN/⚠/ALSO verdict card → verdict log → route by flag (`--fast`, `--advise`,
  `--top N`). External-catalog picks are first-class in the card with a
  promote-on-explicit-accept step; harnesses without a spawn primitive get a
  documented inline fallback.
- **`consult_candidates` engine tool** — the deliberated-lane sibling of
  `search_skills` (byte-identical untouched): one query per sub-goal (≤5) MAX-pooled,
  `top_n` to 40, externals first-class (no annex gating), installed rows carry their
  body path for the analyst's deep Read, blocklist-filtered, staleness warning
  in-band. `SKILL_CONSULT=0` is the kill-switch. Vendored patch recorded in
  `VENDORED.md`; stable-venv re-copy + MCP restart required to serve it live.
- **Capsule dossiers** — `scripts/llm_capsules.py` generates per-skill structured
  capsules (purpose/capabilities/inputs/outputs/avoid_when) into the canonical
  operator-home corpus (`~/.claude/skill-concierge/capsules.json`), incremental over
  a body+description fingerprint, riding the flywheel's bounded-parallel workers.
  Opt-in via `flywheel.py --generate --capsules` (first bulk run is
  operator-commissioned); the sieve attaches capsules LIVE-read and degrades
  gracefully to description-only when absent.
- **Verdict telemetry** — `scripts/consult_log.py` appends `consult_verdict` rows to
  the invocation ledger (fail-silent); uptake was already automatic via existing
  `auto` rows, so recommended-vs-taken closes without analyzer changes.

Phase 2 (enforcer consult-intent phrase routing, `SKILL_CONSULT_ROUTE`) is sequenced
after live verification of this core.

## [0.41.0] — 2026-08-29

### Changed — complement annex: gap-gated, usage-ranked externals (ADR-0048)

Ledger evidence first: 410 of 2,656 offers carried externals, yet only 6 external pulls
ever — all 6 genuine builtin gaps. The 0.40.0 margin rule admitted echoes of well-served
intents nobody consumed. The annex stays an annex (zero displacement, separate query,
marked block) but becomes the builtin's complement:

- **Beat gate** (default ON): installed top ≥ `GETAWAY_FLOOR` (reused by owner pick) →
  an external must beat that top by `ENFORCER_ANNEX_BEAT` (0.04); below it (thin
  inventory) the annex widens at the plain `EXTERNAL_FLOOR`. Well-served intents go
  annex-silent.
- **Usage ranking**: `auto_promote.py` dumps its distinct-session take counts to the
  durable `external-takes.json` digest; the enforcer reads it live (fail-open) — proven
  externals float first and render `used N×`. Provenness reorders, never admits below
  the gate. Promotion valve unchanged above it.
- External query over-fetches (`EXTERNAL_SLOTS × 3`) so gating/reordering never shrink
  the annex. Foreign annex (ADR-0034/0036) untouched.
- Kill-switch `ENFORCER_ANNEX_COMPLEMENT=0` restores the 0.40.0 margin-rule floor and
  score-only order (the over-fetch stays — a legacy annex now fills its slots where
  0.40.0 could return short). EPOCH v0.41.0 for offer-composition and external
  offer→take rates.

## [0.40.0] — 2026-08-29

### Changed — catalog tier parity REVERTED; the external annex is the mechanism again (ADR-0047)

Owner order ("i find the new implementation is a regression rather than an enhancement"):
the ADR-0045 merged offer pool is reverted in full after one day live — its own ship
measurement (6 of 8 offer slots going to `[external:*]` rows the Skill tool cannot invoke)
became the dominant per-turn experience. The ADR-0032 additive annex returns, executed by
reverse-applying the 0.38.0 and 0.38.1 diffs (3-way) with the interleaved ADR-0046
blocklist work preserved.

- **enforcer**: `_retrieve` always carries `must_not tier=external`; zero displacement is an
  invariant again; externals return via the separate `_retrieve_external` query into the
  marked annex block; ledger `ext` records annex rows; chain hints/ROUTE installed-only.
  Annex rows are now blocklist-filtered (ADR-0046 coverage the 0.23.0 code predated).
- **Tuned defaults** (owner refinement "more helpful than the ADR-0032-era"):
  `ENFORCER_EXTERNAL_FLOOR` 0.40 → **0.32**, `ENFORCER_ANNEX_MARGIN` 0.05 → **0.08**
  (just under the measured 0.10 saturation). Revert paths are the env vars themselves.
- **Flag naming**: `ENFORCER_EXTERNAL_ANNEX` primary again; parity-era
  `ENFORCER_EXTERNAL_OFFER` honored as an alias. Either `=0` → ADR-0031 search-only tier.
- **engine**: `_write_next_skills_sidecar` skips `catalog:*` scopes again (parity-era keys
  in the live sidecar pruned once at deploy); no reindex needed (point payloads unchanged).
- **chains**: the 0.38.1 `get_skill` pull-mining layer (`CHAIN_MINE_PULLS`) is removed —
  mining reads invocation events only.
- **flywheel**: `--generate` defaults to installed-only (`--installed-only` flag dropped);
  `--catalog <alias>` stays; auto_flywheel's v0.35.1 installed-then-per-alias loop restored.
  The manifest's explicit `scope` field survives (observability, records truth either way).
- **EPOCH v0.40.0** for offer-composition, external offer→take, and mined-chain metrics —
  parity-era (0.38.x–0.39.x) rates describe a mechanism that no longer exists.

## [0.39.0] — 2026-08-29

### Added
- **The blocklist — a user-ordered disable tier, origin-agnostic (ADR-0046).** The
  concierge had curation lists (keep-on, keep-off) but no disable; command-files surfaced
  as skills (`~/.claude/commands/*.md`) sat outside every retrieval-side filter by design
  (ADR-0001) and were invocable with zero governance — the trigger incident. New flat
  `~/.claude/skill-concierge/blocklist.json` (`{"blocked": [...]}`, absent = no-op, never
  seeded), enforced at four layers: **`skill_guard.py`** — a PreToolUse(Skill) deny hook
  wired in `hooks/hooks.json`, the repo's second deliberate denying gate after the openwiki
  commit guard, and the only layer that catches command-files; **enforcer** — blocked
  names drop from the candidate pool (riding the keep-off `dropped` ledger field),
  deterministic routes, chain hints (a blocked seed suppresses the hint), ROUTE
  projections, and the foreign annex; **engine** — `search_skills` filters blocked rows and
  `get_skill` refuses to serve the body (external deep-pulls included), read LIVE at call
  time so an edit applies with no reindex and no restart (index-neutral; VENDORED.md
  entry); **overrides** — `apply-overrides.py` forces a blocked keep-on skill name-only
  (`keep-on.json` untouched, unblocking restores it). Name semantics identical at every
  layer: a **bare** entry blocks every qualified twin (`plugin:name`, `alias:name`, any
  origin); a **qualified** entry blocks only that exact form. Manage via
  `scripts/blocklist.py` (list/add/remove, mirrors `keep-on.py` incl. the router warning
  and reconcile) or the new `skill-concierge:blocklist` skill. Kill-switch:
  `SKILL_BLOCKLIST=0` turns the whole feature off everywhere. Test seam:
  `SKILL_CONCIERGE_BLOCKLIST`. Doctor gains a `Blocklist` check (absent file healthy,
  present file must parse, missing guard = FAIL). Pinned by enforcer selftest (4b),
  `apply-overrides` selftest (strip + kill-switch restore), and
  `tests/test_blocklist.py` (guard deny/allow/fail-open/kill-switch/non-Skill, enforcer
  semantics, CLI round-trip). Harness coverage honestly scoped: the deny guard rides the
  plugin hook surface (Claude Code + ZCode native); Codex/OMP enforce via
  retrieval-and-offer filtering only.

## [0.38.2] — 2026-08-29

### Fixed
- **MCP launcher resync no longer blocks the handshake:** `bin/skill-search-mcp` ran its
  ADR-0018 engine resync (pip --force-reinstall) synchronously before exec, so the first
  MCP spawn after a plugin upgrade blocked the stdio initialize for ~40s and the client
  aborted with "handshaking with MCP server failed: connection closed" (observed live
  2026-08-28 on the 0.38.1 rollout). The resync now runs detached: mkdir-lock serialized
  (owner-pid stamped, stale locks stolen, pid file cleaned before rmdir — bash-3.2 safe,
  no $BASHPID), stamp double-checked under the lock, SIGHUP-hardened, stdio fully
  redirected away from the protocol pipes. Trade-off (documented in the launcher header):
  ONE-SPAWN STALENESS — the first post-upgrade spawn serves the prior engine build; the
  new engine serves from the next spawn. Interrupted attempts self-repair on retry
  (--force-reinstall rewrites the package wholesale).

## [0.38.1] — 2026-08-28

### Changed
- **Mined chains admit `get_skill` pulls (ADR-0045 option (a), owner pick):**
  `build_chains.load_sequences` now mines `get_skill` body-pull events as full sequence
  nodes alongside invocations, so external-catalog skills — whose only observable usage
  IS a pull — can enter the mined layer (the sidecar and promotion already carried
  them). The CHAIN-HINT **seed** deliberately stays invocation-only
  (`_last_used_skill` untouched): a pull proves interest, not that the procedure was
  followed — learn broadly, suggest conservatively. Sub-stamped (subagent) pulls stay
  excluded (ADR-0020); consecutive-repeat collapse unchanged. Kill-switch
  `CHAIN_MINE_PULLS=0` reverts to invocations-only mining. **EPOCH v0.38.1 for
  mined-chain metrics** (sequence composition changed; live map regenerated at ship:
  18 chained skills from 467 events / 178 sessions).
## [0.38.0] — 2026-08-28

### Changed
- **Catalog tier parity — ONE merged offer pool (ADR-0045; owner decision 2026-08-28
  "no favor, none of the unfairness" after the five-asymmetry audit):** `_retrieve` drops
  `must_not tier=external` — external catalog skills now compete with installed skills on
  score alone, sharing `ITEM_FLOOR` (0.18; the old annex floor was 2.2× higher), the same
  `TOP_K` slots and the same %-share pool, rendering INLINE marked `[external:<alias>]`
  with one `get_skill` footer (the ADR-0032 separate annex block, its floors/slots, and the
  zero-displacement invariant are gone). The getaway/actionability gates run tier-blind, so
  a strong external now carries a turn the installed shelf scores below floor on — the
  exact turns the old annex was silent on. Measured live at ship: a catalog-flavored intent
  fills 6 of 8 offer slots with externals, ranked by score. **Chain routing admits
  externals:** the sidecar records `catalog:*` scopes (write + read, parity-gated), so
  CHAIN-HINT and ROUTE can name them, tagged; KEEPOFF still filters — tier-equal. Mined
  chains don't yet consume externals (`get_skill` takes ARE recorded — auto-promote uses
  them; the chain miners filter `auto`/`manual` events only) — recorded, not built. **Flywheel default covers EVERY scope:** a bare `--generate` runs installed
  first, then each configured catalog, each capped by `--limit` (ADR-0043's installed-only
  default reversed); `--installed-only` restores it, `--catalog <alias>` still narrows, the
  `auto_flywheel` hook collapses to the single default call, and manifest records carry an
  explicit `scope` the status card prefers over total-matching. **Kill-switch**
  `ENFORCER_EXTERNAL_OFFER=0` (legacy `ENFORCER_EXTERNAL_ANNEX=0` honored) restores the
  ADR-0031 search-only tier exactly. Ledger `ext` keeps its `[name, score]` shape but lists
  external rows inside the PRIMARY offer — **EPOCH v0.38.0** for offer-composition and
  external offer→take rates. `ENFORCER_ANNEX_DYNAMIC`/`_ANNEX_MARGIN` survive for the
  ADR-0034 foreign annex only. Docs swept (ADR-0045 + status notes on 0031/0032/0036/0043,
  README, CLAUDE/AGENTS flags, openwiki ×4, catalogs/flywheel SKILL.md).
## [0.37.0] — 2026-08-28

### Changed
- **The utterance corpus is canonicalized at the operator home — one copy, out of the public
  repo (owner decision):** `~/.claude/skill-concierge/triggers.json` is now the single
  source of truth for generated utterances. The pre-0.37.0 dev-surface copy
  (`eval/triggers.json`, gitignored, drifting from the durable-home copy by ~160 entries)
  is retired: the durable-home copy now carries the full corpus (3,406 keys incl. all 1,928
  antigravity entries; both pre-migration copies backed up under
  `~/.claude/skill-concierge/backups/triggers-20260828-2030/`). Generator defaults
  (`build_triggers.py`, `enrich_index.py`, `llm_triggers.py`, `flywheel.py`) resolve
  `SKILL_TRIGGERS` env first, then the durable home — mirroring doctor's
  durable-home-first seam; the `settings.json` `env` override that steered writes back to
  the dev file is removed, and the retired dev path is dropped from `.gitignore`.
- **Vendored engine patch (re-apply on re-vendor):** `_LLM_TRIG_PATH` default in
  `vendor/skill-search/skill_search/server.py` moves to the durable home — the old
  vendored-tree default was never populated in deployed copies, so a bare env-less
  `skill-search --reindex` silently rebuilt the trigger layer WITHOUT utterances (pruning
  the layer). The durable-home default makes the bare path safe by construction.
  Deployed to the stable venv via force-reinstall. Docs swept (README, AGENTS.md,
  openwiki, SKILL.md, script docstrings); rationale recorded in ADR-0044.

## [0.36.1] — 2026-08-28

### Changed
- **"Recent runs" lines redesigned for meaning (operator feedback on the 0.36.0 card):** each
  line now reads as a story — local time + age (`19:46 (8m ago)`), WHICH scope the run touched
  (matched against live scope totals), the utterance delta, errors, the resulting coverage, and
  a verdict (`COMPLETE` / `PARTIAL — rerun to fill the gap` / `no-op`). Dropped the raw
  `generated/error/skipped` counter soup — `skipped N` (skills not attempted because already
  covered) read like failures on healthy, complete runs.

## [0.36.0] — 2026-08-28

### Added
- **Flywheel observability card — `status` mode now answers "is it running, how fast, when
  done" in one command:** coverage is per-scope (installed + every configured external
  catalog, with missing skills named); **State** shows lock state and — while ANY run holds
  the lock, including the detached auto-flywheel pass that had no observable progress before —
  samples coverage twice (5s) and prints live throughput + ETA against the scope totals;
  an **Auto-flywheel** section surfaces the gate, workers/cap/throttle config, the
  throttle-window countdown from the machine stamp, and the last hook log line; **Recent
  runs** lists the last 3 manifest runs with per-skill error detail. Verified live against the
  commissioned antigravity run (1,928/1,928 coverage, 0 failures, retrieval probe 0.92).

### Fixed
- Status coverage lists now truncate long missing-skill listings (10 installed / 5 per
  catalog) instead of printing unbounded lines.

## [0.35.1] — 2026-08-28

### Added
- **The auto-flywheel is now fully autonomous over catalogs too (owner directive, ADR-0043
  update):** the `auto_flywheel` SessionStart hook runs installed skills first, then one capped
  pass per configured external catalog alias (`antigravity` today) in the same detached run.
  Steady-state cost stays bounded by the existing gates — the regeneration cache keys on skill
  content, so only NEW/changed catalog skills ever reach the LLM, each pass is capped at
  `AUTO_FLYWHEEL_MAX_PER_RUN`, and the 6h throttle + flywheel lock are unchanged.
- **`AUTO_FLYWHEEL_WORKERS` (default 4):** the detached auto pass now spawns `--workers`, riding
  the measured 1.9 s/skill parallel path — a capped 25-skill auto run takes ~50 s instead of
  ~7 min.

### Fixed
- `SKILL_AUTO_FLYWHEEL` in `~/.claude/settings.json` was `"false"` — inert under the hook's
  `== "0"` gate (so the hook ran anyway) but a landmine: any future strict-boolean parse would
  have silently disabled the flywheel. Now explicitly `"1"`.

## [0.35.0] — 2026-08-28

### Added
- **ADR-0043 catalog-scoped flywheel generation — the ADR-0031 D10 deferral lands as an explicit,
  named opt-in:** `flywheel.py --generate --catalog <alias>` runs the utterance generator over ONE
  external catalog's `<alias>:*` skills (first commissioned run: `antigravity`, 1,928 skills) —
  `build_triggers.scroll_all_points(catalog=)` lifts the `tier=external` skip for exactly that
  scope filter; the default path stays byte-identical (externals still excluded from default
  coverage counts, preserving the 0.22.1 no-false-gap contract), a catalog with zero indexed
  skills fails loud (exit 5) before any LLM call, and manifest coverage scopes to the catalog for
  that run.
- **Bounded parallel generation, `--workers <N>` (default 1):** only the network phase (chat +
  VN retry) fans out over a `ThreadPoolExecutor` — validate/merge/`triggers.json`/cache writes
  stay single-writer in the main thread as futures complete, so the files never see concurrent
  writers; per-call `rate_s` politeness unchanged so effective gateway load scales with N;
  `llm_eval_gen` gains the same seam for coherence. Measured live: sequential 16.0 s/skill →
  **1.9 s/skill at 4 workers** (21 skills/40 s, zero per-skill failures), turning the commissioned
  catalog's projected 8.4 h into ~50 min.

### Fixed
- **200-wrapped upstream 503s now ride the retry ladder:** the gateway returns HTTP 200 with
  `finish_reason: "stop"` and content literally `[CommandCode error: {… "statusCode":503,
  "isRetryable":true}]` on transient upstream failures — invisible to the HTTP-5xx ladder, it
  surfaced as an opaque parse error, and the first catalog pass died when the client raised a
  `RuntimeError` no per-skill handler catches (one bad skill killed the pass). `chat()` now
  detects the envelope, retries `isRetryable` errors on the existing 3-attempt/5s-10s ladder, and
  raises `URLError` (an `OSError`, caught by every per-skill handler) on exhaustion — a sustained
  outage fails the skill, never the pass (re-verified: 0 WARN lines across hundreds of skills in
  the production pass).
- `flywheel_llm.py` docstring production-model mention updated to the live deployment
  (`cmc/MiniMaxAI/MiniMax-M3`; model choice remains operator env in `~/.config/harness-env.sh`).

### Docs
- `skills/flywheel/SKILL.md` documents `--catalog` / `--workers`; README catalog section and
  openwiki operations flywheel section updated to match; ADR-0043 records the design + live
  evidence (including the model head-to-head that rejected `cmc/xiaomi/mimo-v2.5` at 6-8× the
  latency).

## [0.34.0] — 2026-08-28

### Added
- **ADR-0042 ZCode quintuple-harness parity — ZCode is the fifth first-class citizen, and the
  first harness in the set needing NO adapter vehicle:** ZCode natively reads `.claude-plugin/`
  manifests, fires the plugin `hooks/hooks.json` (SessionStart doctrine + self-heals,
  UserPromptSubmit enforcer + ledger, PostToolUse ledger capture — all verified live from
  inside a ZCode session on 2026-08-28), and auto-connects the plugin `.mcp.json` under the
  `plugin:<plugin>:<server>` namespace. The integration was designed from a live validation of
  the v0.20.8-era install that found four defects, each reproduced:
  - **The MCP retrieval organ was dead in every ZCode session.** ZCode's marketplace cache copy
    shipped `bin/skill-search-mcp` as `-rw-r--r--` (Claude's cache copy of the same file:
    `-rwxr-xr-x`), so every spawn died with `Permission denied` before the stdio handshake —
    no `search_skills`/`get_skill` existed in any session while the doctrine kept naming them.
    Fix (all harnesses): the shared `.mcp.json` moves to the interpreter form
    `"command": "/bin/bash", "args": ["${CLAUDE_PLUGIN_ROOT}/bin/skill-search-mcp"]` — a cache
    copy without exec bits can no longer kill the server anywhere. `SKILL_SERVER_RECORDS`
    drops its `${HOME}` literal for an absolute path (ZCode expands only a whitelist of
    templates for plugin servers — the 0.21.1 `SKILL_TRIGGERS` class; `check_mcp_env_parity`
    stays green across all five descriptors).
  - **ZCode sessions were mis-detected as `claude`** (the marker set had no `.zcode` entry;
    live proof: an offer named `add-harness-to-skill-concierge`, scope `omp-managed` — an
    OMP-managed skill ZCode cannot invoke). `_running_harness()` resolves `zcode` via
    `SKILL_CONCIERGE_HARNESS=zcode|z-code` → `ZCODE_PLUGIN_ROOT` (absolute; ZCode injects it
    into plugin-hook processes) → `.zcode/` path marker; `UNDER_ZCODE` constant;
    `_invocable_plugin_ids()` under zcode reads ZCode's OWN registries (LIST-shaped
    `installed_plugins.json` installPaths + builtin cache plugins, gated by
    `~/.zcode/cli/config.json` `plugins.enabledPlugins` minus `suppressedBuiltins`, absent key
    = enabled); `_invocable_twin()` gains a filesystem twin (`<name>/SKILL.md` under
    `~/.agents/skills` or `~/.zcode/skills`, OSError = keep); `_foreign_scopes()` under zcode
    treats `personal` as invocable **iff `~/.agents/skills` resolves to `~/.claude/skills`**
    (the shared-shelf symlink — the load-bearing structural fact: ZCode's ~400-skill shelf IS
    the already-indexed `personal` scope, so on the reference machine nothing changes for
    personal rows); foreign annex label `claude/codex/omp`; chain-hint scope mirror unions the
    zcode scopes under the same flag; ledger rows stamp `harness: "zcode"`; doctrine needs NO
    zcode rewrite (ZCode flattens plugin MCP ids exactly like Claude Code — pinned by a
    doctrine selftest case). All zcode branches selftest-pinned alongside the existing
    claude/codex/omp pins.
  - **`SKILL_ZCODE_ROOTS` discovery (default ON, one-var revert):** `~/.zcode/skills`
    (`zcode-personal`), `<cwd>/.zcode/skills` + `<cwd>/.agents/skills` (`zcode-project:<abspath>`),
    and ZCode's plugin cache (`zcode-plugin`) — **registry-enumerated** (installPaths + newest
    builtin version dirs, enablement-filtered), never a wholesale append-only-cache glob, with
    `_scope_for()` checking `.zcode` INSIDE the shared `/plugins/cache/` block before the
    generic `plugin` fallthrough (without it every ZCode plugin skill would land in Claude's
    scope). `~/.agents/skills` is deliberately NOT a root (symlinks to `~/.claude/skills`;
    invocability is the enforcer's per-session twin check, not the index's).
    `auto_reindex._mcp_env()` forwards the flag defensively. Live smoke: 9 registry+builtin
    plugin roots, correct namespacing (`zcode-guide:diagnosing-hooks`), `=0` drops everything
    zcode byte-clean.
  - **The ADR-0018 launcher self-heal becomes ONE-DIRECTIONAL:** resync fires only when the
    deployed cache is ≥ the venv stamp; a stale cache warns on stderr and serves the newer
    engine. Closes the latent ping-pong where a stale 0.20.8 ZCode cache would have
    *downgraded* the shared 0.33.x venv on every ZCode spawn until Claude re-upgraded it.
    Both branches proven with a fake venv (refusal warns + stamp intact; upgrade fail-opens
    exactly as before).
  - **Ops mirror:** `doctor.py check_zcode()` (WARN-only: cache presence, version parity vs
    SSOT, launcher exec bits — on the defect machine it flags exactly the two live defects);
    `adapters/zcode/install.sh` (idempotent verifier/repair: chmod +x cached bins, optional
    `--mcp-fallback` merge with backup, doctor row, verification checklist) +
    `adapters/zcode/mcp.json` (manual fallback only, duplicate-server caution);
    README harness-matrix row + uninstall section; driftcheck paths; VENDORED.md engine-patch
    entry. Accepted caveat (stated, not solved): ZCode has no `skillOverrides` seam, so the
    keep-on budget organ is N/A there — the enforcement organ is the only lever. Ledger epoch
    boundary at ship.
## [0.33.1] — 2026-08-28

### Fixed
- **`chat()` retries the transient 5xx class, not just 503.** The overnight flywheel run
  (first under the 0.30.x lock/retry/detail stack) closed coverage to 715/715 with 617
  generated — and its 98 manifest errors, fully diagnosable for the first time via
  `skills[].detail`, were 93 × HTTP 502: a real gateway outage window that the 503-only
  retry ladder let burn one attempt per skill. 502 and 504 now join 503 on the same
  3-attempt/5s-10s backoff. Bounded by design: a *sustained* outage still exhausts the
  ladder in ~15 s/skill and defers the skill to the next run (content-hash unadvanced);
  500 and 4xx keep failing fast. Mocked round-trips pin retry-then-success and the
  500-no-retry boundary.

## [0.33.0] — 2026-08-28

### Added
- **Skill-chain-intelligence Phase 4 — the measurement loop (ADR-0040/0041 L4).**
  The chain annotations now prove whether they earn their lines:
  - Offer events log the fired CHAIN-HINT's `[seed]+successors` as an additive
    `hint` key (`_chain_hint_data`, split from the renderer so the ledger row and
    the injected line cannot disagree).
  - `analyze.py --continuation` computes three follow rates over the windowed
    epoch: **route-follow** (a projected ROUTE successor invoked within
    `ANALYZE_FOLLOW_WINDOW_S`, default 30 min), **hint-follow** (a CHAIN-HINT
    successor likewise), and **multi-intent uptake** (≥2 distinct offered skills
    invoked after an n_intents ≥ 2 offer) against a single-intent control row.
    Subagent lanes excluded (ADR-0020); sub-floor samples (<5) print
    "insufficient data" and never a rate — epoch-scoped, never pooled across the
    0.32.x boundary where the keys first appear.
  First live run (epoch = release day): route-follow n=4 (floor), hint-follow n=0
  (key ships with this release), multi-intent 0/14 vs control 0/49 — honest
  insufficient/small-data state; the rates become meaningful as the epoch accrues.
  Miner automation trigger (documented in the plan): arm a rebuild cadence for
  `build_chains.py` once route-follow shows a non-trivial rate on a healthy epoch.

## [0.32.2] — 2026-08-28

### Fixed
- **Thin-intent precision rule (second smoke pass on 0.32.1).** A *second* announced
  intent must bring ≥ 2 candidates (`_qualifying_intents`): a single stray
  lexically-disjoint row — `ego-browser` on a test-family retrieval, `design-system`
  on a planning retrieval — is retrieval breadth, not evidence of an intent. The
  top's own cluster always qualifies. Renderer and telemetry apply the same
  qualification. Smoke after-fix: "fix the failing test" → 2 intents (genuine
  test/fix family blend, ego-browser demoted to supporting row); "brainstorm and
  plan the feature" → classic single-intent render (design-system demoted);
  "document the endpoints, then deploy" → exactly 2. Known cost, deliberate: a
  thin TRUE third intent may go unannounced — advisory annotations must not cry
  wolf; the Phase-4 continuation metric is the arbiter.

## [0.32.1] — 2026-08-28

### Fixed
- **Multi-intent over-split (found by the 0.32.0 live smoke, minutes after release).**
  Real skill descriptions of the SAME intent family share almost no surface tokens
  ("verify/validate/check/smoke", "fix/debug/repair", "bug/error/failure"), so a
  single-intent "fix the failing test" turn announced **7 fake intents** and a
  blended research/test/commit prompt announced 8. Three fixes, all
  deterministic and selftest-pinned against the live prompt shapes:
  - **Synonym folding** — 8 conservative domain families (verify/validate/check…,
    test/coverage/qa…, fix/debug/diagnose…, bug/defect/error…, research/analyze…,
    document…, plan/roadmap…, deploy/ship…) fold to their family head before
    clustering, so overlap tracks intent rather than vocabulary choice.
  - **Overlap coefficient instead of Jaccard** for the merge test — Jaccard punishes
    the long skill-specific tails siblings carry (playwright/vitest/k6 vs
    execution/analysis/report): a same-family pair at inter=3, |a|=11, |b|=8 scores
    0.19 (split) on Jaccard, 0.38 (merge) on overlap. Threshold default
    `ENFORCER_INTENT_MERGE_J` 0.24 → 0.30 accordingly; disjoint intents stay 0 on
    either metric.
  - **Intent cap** (`ENFORCER_MAX_INTENTS`, default 3) — a task with >3 genuinely
    distinct intents is vanishingly rare; beyond the cap, extra clusters fold back
    as supporting rows instead of being announced. The telemetry path applies the
    same cap (`n_intents` can never exceed it).
  Live after-fix: the single-intent prompt renders the classic note (no intent
  line); the research/tests/commit prompt reads exactly 3. Known residual, bounded
  by the cap: a lexically disjoint near-tied candidate (e.g. `ego-browser` on a
  test-family retrieval) can still appear as a low-value third intent — advisory
  only, leads stay correct; the Phase-4 continuation metric is the arbiter.

## [0.32.0] — 2026-08-28

### Added
- **Multi-intent offers + route projection (ADR-0041, skill-chain-intelligence
  Phases 2–3).** The turn-zero offer no longer assumes one intent and no longer waits
  for a skill to fire before showing chains:
  - **Intent clustering** — deterministic, zero-network greedy lexical clustering of the
    shown candidates (Jaccard ≥ 0.24 over name+description tokens, domain-generic
    stoplist, naive singularization). When ≥ 2 disjoint clusters clear the strength gate
    (second lead ≥ 0.75 × first lead), the render goes leads-first: rows 1..N are the N
    primaries, one per detected intent, with the rest grouped behind their lead —
    "research it, build it, ship it" surfaces three primaries instead of one blurred
    list. Kill-switch `ENFORCER_MULTI_INTENT=0`; tuning `ENFORCER_INTENT_MERGE_J` /
    `ENFORCER_INTENT2_RATIO`.
  - **Route projection** — the top candidate's typical continuation from the merged
    chain map (ADR-0030 overrides > ADR-0029 declared > ADR-0040 mined): a bounded,
    cycle-safe 4-node `ROUTE:` line at the moment of choice (live example:
    `ak-brainstorm -> ak-plan -> ak-cook -> ak-test`). Kill-switch
    `ENFORCER_CHAIN_PROJECTION=0`.
  - Both are context-only: candidate set, scores, gates, floors, and the locked
    header/footer literals are untouched; single-intent turns with no route render
    byte-identically to pre-0.32.0. Offer events gain additive `n_intents`/`route` keys
    (computed by the same pure helpers the renderer uses) — the seed of the Phase-4
    continuation-rate metric.

## [0.31.0] — 2026-08-28

### Added
- **Behavior-mined skill chains (ADR-0040, skill-chain-intelligence Phase 1 of 4).**
  58% of skill-using sessions invoke ≥2 skills (ledger: 110/191 all-time), but the
  ADR-0029 chain-hint layer knew only what it was told — `next-skills:` frontmatter,
  which **3 of 757 skills declare (0.4%)** — plus the operator's curated overrides.
  New `scripts/build_chains.py` mines the ledger's real per-session sequences into
  `~/.claude/skill-concierge/mined-chains.json`: support × lift scored (support ≥ 2,
  lift ≥ 1.5 — closure skills like `session-handoff` follow nearly everything and die
  on lift alone, no hand-maintained drop-list), session-bounded adjacency, subagent
  lanes excluded, names catalogue-resolved. The enforcer merges it as the LOWEST
  layer — operator overrides > declared frontmatter > mined, fills-empty-only
  (the sidecar's `[]` is absent authoring, not suppression; only the override file's
  `[]` deliberately suppresses), visible-catalogue filtered, riding the same
  context-only CHAIN-HINT line (no gate, no floor change). Live first run: 17 mined
  chains, independently reproducing the curated `ak-brainstorm→ak-plan` and declared
  `doctor→flywheel`, plus genuinely new continuations (`whereami→ak-cook`,
  `plugin-scaffold→working-with-claude-code`, `what-next→verify-as-claimed`);
  chained-name coverage in the live map jumps 11 → 23. Kill-switch
  `ENFORCER_MINED_CHAINS=0`; path override `SKILL_CONCIERGE_MINED_CHAINS`.
  Phases 2–4 (proactive chain projection, multi-intent offer shaping, continuation
  telemetry) designed in `plans/260828-0004-skill-chain-intelligence/plan.md`.

## [0.30.1] — 2026-08-27

### Fixed
- **`flywheel_llm.ping()` budget widened 5 s → 10 s** (`FLYWHEEL_LLM_PING_TIMEOUT`, env-tunable).
  The production gateway legitimately serves `/v1/models` in 6-7 s+ under load; at 5 s
  a real preflight miss (2026-08-27 19:58 ICT) silently skipped a whole flywheel pass.
  All ping() consumers are fail-open, so the extra budget only delays the skip.
- **`chat()` now retries timeouts, not just HTTP 503** (3 attempts, same 5 s/10 s backoff,
  with a one-line retry notice in the run log). The gateway is bimodal under load —
  2-10 s or 60-95 s on the same call — so a socket timeout is contention, not a verdict;
  tonight's 11-error pass was all `read operation timed out` per-skill failures that a
  retry would have absorbed. Timeouts in both urllib shapes count (bare `TimeoutError`
  read-phase, `URLError` wrapping a timeout connect-phase). Connection-refused / DNS
  still fail fast — no backoff burned on a gateway that is down, not slow.

## [0.30.0] — 2026-08-27

### Fixed
- **Concurrent flywheel runs could overlap and double the LLM request rate** (auto
  SessionStart hook vs manual `flywheel --generate` — live overlap observed 2026-08-27:
  two manifest runs 13 s apart while a capped run needs ~3 min; that night's error
  spike hit 11 vs the normal 0-4, all `The read operation timed out`). New
  `scripts/flywheel_lock.py` — one lock file at `~/.claude/skill-concierge/.flywheel.lock`
  (`FLYWHEEL_LOCK` override), `fcntl.flock` with an `O_CREAT|O_EXCL` fallback + 2 h
  stale window + PID liveness. `flywheel.py --generate` acquires before any LLM work
  and exits 4 (`SKIP: flywheel already running (pid …)`) when held; the auto hook
  checks `is_locked()` after ping and skips **without stamping**, so a run held at
  session start retries next session; `flywheel.py` (status) prints `Lock: HELD/ free`.
  Fail-open everywhere: any lock error degrades to today's behavior.

### Added
- **Per-skill error messages in the flywheel run manifest.** The generators always
  returned `{"name","status","detail"}` but `flywheel.py:_note` dropped `detail`, so
  an 11-error run stored `totals.error=11` with no way to tell timeout vs validation
  vs rate-limit without re-reading logs. `detail` now flows through to
  `flywheel-manifest.json` `skills[].detail` (optional key — old runs read as `None`,
  backward-compatible), surfaced in `--generate` summaries, `flywheel.py` status, and
  `doctor.py`'s flywheel row (`per-skill errors (N): name: cause`).

## [0.29.0] — 2026-08-26

### Fixed
- **OMP telemetry capture was dead: every MCP tool name arrives flattened to single
  underscores** (`mcp__skill_concierge_skill_search_search_skills`). Both the ext.ts
  telemetry matchers and `ledger.py` `SEARCH_TOOLS`/`GET_TOOLS` only knew the
  hyphen/double-underscore forms, so search/get events from OMP sessions were never
  captured. Both matcher sets now accept the flattened forms; verified end-to-end with
  a live probe row `{"ev":"search","harness":"omp"}`. (Found by the adversarial 5-lens
  review of 0.28.1.)
- **Enforcer offer rows now carry `ev["harness"]`** — per-harness analytics become
  computable; historical unstamped rows are legacy.
- **Flywheel utterance generation missed in detached/background paths** (agent bash
  tools, SessionStart hook spawns, GUI-launched extensions saw a dead local default).
  `flywheel_llm._cfg()` now resolves endpoint/model/key from real env first, then
  `~/.config/harness-env.sh` — secrets stay out of repo.
- **Flywheel deterministic truncations:** deepseek-v4-flash spends the token budget on
  reasoning before content — 7 skills died `finish_reason='length'` at 0–318 chars
  under `max_tokens` 4096. Raised to 8192. Coverage closed 556/645 → **645/645 (100%)**.

### Added
- **`doctor.py` covers all four harnesses** — `check_codex()` and `check_commandcode()`
  join the implicit Claude Code checks and `check_omp`: WARN-only, stdlib-only, probing
  the Codex plugin-cache version vs SSOT and the Command Code mod + SessionStart hooks +
  skill-search MCP registration. Live-verified: all rows `[ok]`, exit 0, selftest extended.
- **README Uninstall section** — all four harnesses plus shared components (durable home,
  Qdrant, venv), every path grounded in the actual installers.
- **Per-harness subagent doctrine table** (`docs/skill-first-enforcement-mental-model.md`
  §12, cross-referenced from openwiki) — CC subagents get no doctrine (UserPromptSubmit
  never fires for them), OMP subagents do (`before_agent_start` per agent, observed live);
  Codex/Command Code marked UNVERIFIED.
- **Adversarial 5-lens review report** (`plans/reports/review-260826-adversarial-5lens-0.28.1.md`)
  with owner verdicts recorded (Fork-1 rename rejected → deterministic gate direction;
  keep-on patch retracted; Fork-2 numbers re-derived from raw ledger).

## [0.28.1] — 2026-08-25

### Fixed
- **Enforcer short-prompt pre-gate was CJK-blind (found in post-0.28.0 live smoke).**
  `MAX_SHORT_WORDS` counted `prompt.split()` — whitespace words — so any
  Chinese/Japanese/Korean prompt, however long, collapsed to one "word" and hit the
  ≤3-word trivia pre-gate: no mandate injection, no skill offer, only a bare turn row
  in the ledger (live repro: a 12-char Chinese prompt logged `ev:turn` and nothing
  else, twice). ADR-0010's "language-aware" floor fixed Vietnamese (space-segmented)
  and missed unsegmented scripts. `_word_count()` now counts CJK chars as ~1 word
  each (`max(len(split()), cjk_chars)`): a ≥4-char CJK prompt passes the gate;
  English behavior is byte-identical (zero CJK chars → plain word count); the
  operator-set threshold value is untouched. Selftest pins the contract
  (CJK task prompt passes, mixed counts, short stays short, English unchanged).


## [0.28.0] — 2026-08-25

### Added
- **Oh My Pi (`omp`) quadruple-harness first-class parity (ADR-0039).**
  - **Extension-module enforcement (`adapters/omp/skill-concierge.ext.ts`):** OMP ignores
    Claude-format hooks, so enforcement rides a TS extension module loaded via root
    `package.json` `omp.extensions`; `before_agent_start` (the UserPromptSubmit equivalent)
    feeds the prompt to `enforcer.py` and returns an injectable persisted
    `{ message: { customType: "skill-concierge", ... } }`; `session_start` dispatches detached
    `auto_reindex`/`auto_overrides`/`auto_flywheel`/`auto_promote`; `tool_result` forwards
    `read` + `skill://` activation and skill-search tool calls to `ledger.py`. Fail-open
    everywhere.
  - **Discovery mirror (`skills_discovery.py`):** adds `SKILL_OMP_ROOTS` discovering
    `~/.omp/agent/skills` (`omp-personal`), `<cwd>/.omp/skills` (`omp-project:<abspath>`),
    `~/.omp/agent/managed-skills` (`omp-managed`), and `~/.omp/plugins/cache/plugins/**`
    (`omp-plugin`) scopes into the shared index; forwarded by `auto_reindex._mcp_env()`;
    `SKILL_OMP_ROOTS=0` reverts.
  - **OMP harness identity (`enforcer.py`):** `_running_harness()` identifies `omp` via
    `SKILL_CONCIERGE_HARNESS=omp/oh-my-pi` → `OMPCODE=1` env (OMP sets both `OMPCODE` and
    `CLAUDE-CODE`, so CLAUDECODE alone is not claude proof) → `".omp/"` path marker; new
    `UNDER_OMP` constant; foreign scopes `codex-plugin` + `commandcode-personal` annexed under
    the `commandcode` label; `_invocable_twin()` active under claude OR omp (unions
    `~/.omp/plugins/installed_plugins.json`).
  - **MCP wiring without a descriptor:** OMP expands `${CLAUDE_PLUGIN_ROOT}` natively, so the
    plugin `.mcp.json` carries over — `adapters/omp/mcp.json` is a manual fallback only
    (never written on the marketplace path: duplicate-server hazard).
  - **Idempotent installer (`adapters/omp/install.sh`):** marketplace path (plugin marketplace
    update + upgrade) or dev path appending to `~/.omp/agent/config.yml` extensions; never
    writes `~/.omp/agent/mcp.json`.
  - **Ops & drift (`scripts/doctor.py` + `check_mcp_env_parity.py` + `driftcheck.json`):**
    `check_omp()` validates install version vs SSOT, catalog staleness, and extension presence
    in cache (fail-open); omp MCP env parity in lockstep; `paths_exist` mirrors the omp surface.
  - **Version quadruple bump:** `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`,
    `.codex-plugin/plugin.json`, and root `package.json` all at 0.28.0.

## [0.27.0] — 2026-08-25

### Added
- **Command Code (`cmd`) triple-harness first-class parity (ADR-0038).**
  - **Mod adapter (`adapters/commandcode/skill-concierge.mod.ts`):** implements `transformInput`
    hook for in-generation semantic enforcement and turn telemetry on every typed prompt;
    observes `skill_loaded` and `tool_completed` events for automatic ledger tracking of skill and
    semantic search invocations.
  - **Discovery mirror (`skills_discovery.py`):** adds `SKILL_COMMANDCODE_ROOTS` discovering
    `~/.commandcode/skills/` (`commandcode-personal`) and `.commandcode/skills/` (`commandcode-project`)
    scopes into the shared index.
  - **Three-way harness identity (`enforcer.py`):** `_running_harness()` identifies `commandcode`,
    isolates foreign scopes (`plugin`, `codex-*`, `personal`), and annexes non-invocable skills
    without displacing installed slots.
  - **Native doctrine tool naming (`doctrine.py`):** adapts tool identifiers to
    `mcp__skill-search__search_skills` and `/skill-search` for Command Code at SessionStart,
    retiring the out-of-repo doctrine monkey-patch.
  - **Idempotent installer (`adapters/commandcode/install.sh`):** installs the mod to
    `~/.commandcode/mods/skill-concierge.ts`, configures `SessionStart` hooks in
    `~/.commandcode/settings.json`, updates user MCP config in `~/.commandcode/mcp.json`, and
    cleans up stale 0.20.8 paths.
  - **Parity & drift tests (`check_mcp_env_parity.py` + `driftcheck.json`):** validates
    `adapters/commandcode/mcp.json` in lockstep with `.mcp.json`.
- **Repo-wide code cleanse & hardening:**
  - 53 files cleansed across hooks, scripts, tests, and skills; all first-party code is 100% Ruff clean.
  - Fixed unexpanded `${HOME}` path variables in `vendor/skill-search/skill_search/server.py` via `os.path.expandvars()`.
  - Hardened hook boundaries with documented `# noqa: BLE001` annotations preserving fail-silent contracts.
## [0.26.2] — 2026-08-24

### Fixed
- **D2 from the Codex revalidation — borrowed-manifest freshness (ADR-0037).** The index
  manifest is keyed per project root (ADR-0028), and ADR-0035 pins the Codex MCP server's cwd
  to the plugin cache — a phantom key nothing ever writes. Health therefore reported
  `degraded — never indexed` forever from Codex, and every search reply carried a false
  "run reindex()" whose obedience would have indexed under the phantom root. The engine now
  borrows the newest OTHER root's manifest when its own is absent: freshness answered
  (`freshness_from` published as data, status healthy), per-root staleness honestly `None`
  (the borrowed signature belongs to another cwd — unknowable, not false), and the wolf-cry
  gone. A genuinely manifest-less machine still degrades. Claude-side visible change, accepted:
  a brand-new project root shows inherited freshness for the one SessionStart it takes the
  auto-reindex to write its own manifest. Chosen by the operator over pinning a stable key in
  the Codex descriptor (new env seam + parity-contract loosening), suppressing the warning only
  from plugin-cache cwds (blind), and leaving it documented (wolf-crying). Three vendored tests
  + live proof under the exact phantom-key condition.

## [0.26.1] — 2026-08-24

### Fixed
Findings of the second live Codex revalidation
(`plans/reports/codex-validation-260824-1823-v0252-live-revalidation.md` — retrieval end-to-end
PASS under Codex; all four defects were telemetry/test-harness class):

- **D1 — the deployed selftest failed from the Codex cache.** Case (12) pins the Claude-side
  twin-rescue world in `FOREIGN_SCOPES`/`INVOCABLE_PLUGIN_IDS` but left `UNDER_CODEX` to the
  module's own path-derived value, so run from a Codex cache the three twin assertions failed —
  a false alarm on the documented post-deploy verification command. The selftest now pins the
  harness direction too, and is verified green from a `/.codex/`-marked path with no env var.
- **Harness detection hardened against env debris.** `~/.claude/settings.json` was found
  injecting a LITERAL `CLAUDE_PLUGIN_ROOT = "$HOME/.claude"` into every session (JSON env
  blocks never shell-expand) — masking D1 locally and the likely origin of the transient
  `'$HOME/...'` ENOENT from the first Codex report. `_running_under_codex()` now skips any
  non-absolute candidate instead of resolving garbage against the cwd; the debris entry itself
  was removed from settings (backed up). Both behaviors selftest-pinned.
- **D3 (latent layer) — ledger capture now accepts Codex's underscore normalization.** A Codex
  session exposes `mcp__skill_search__search_skills` (server-name hyphen flattened) while the
  ledger matched only `skill-search__…` and the hooks matcher named a tool that cannot exist
  under Codex. Both now accept `skill[-_]search__…`. Dormant today — Codex fires no PostToolUse
  (ADR-0033's assumption re-confirmed on live execution) — but without this, capture would
  silently miss the day it does.
- **D4 — doctor's Trigger-hygiene row misled from a fresh cache.** Its env-less default looked
  at `<cache>/eval/triggers.json` (absent by construction) and reported "utterance layer
  unused" against a working config. Durable-home-first resolution with legacy fallback — the
  0.25.1 thresholds pattern, second application.

Open, deliberately not fixed here: **D2** (engine `health` reports permanently degraded from
Codex because `manifest_key()` derives from the MCP server's cwd, which ADR-0035 pins to the
plugin cache — a phantom key nothing ever writes). Its fix shape is a product decision on how a
machine-global index should express per-root freshness; tracked for the next release.

## [0.26.0] — 2026-08-24

### Changed
- **Dynamic annex sizing (ADR-0036), amending ADR-0032/0034's fixed 2-row annexes.** An annex
  row now earns its slot by scoring within `ENFORCER_ANNEX_MARGIN` (0.05, measured) of the top
  installed row: `max(pool floor, top_installed − margin)`, capped at
  `ENFORCER_EXTERNAL_SLOTS` (now 4) / `ENFORCER_FOREIGN_SLOTS` (2). The absolute 0.40 floor
  discriminated nothing — the ~1.9k-skill external pool clears it 8+ deep on essentially every
  turn — so the fixed 2 was an arbitrary slice: it padded strong-inventory turns with rows the
  installed shelf already beat, and starved thin-inventory turns where four externals genuinely
  outbid the installed top. Now the threshold rises with the installed top (well-served intent →
  annex 0–1, LESS noise than before) and falls to the floor when the inventory is thin (annex
  widens to cap — the width itself is a read of what the inventory can offer for this intent).
  Deterministic hits (score 1.0) naturally silence the annexes; an empty installed pool falls
  back to the floor rather than suppressing them. Live: review-PR 2→1 external, odoo/k8s/TDD
  2→4, debug-CI foreign 2→0 (every non-twin loses to the installed 0.784 by more than the
  margin — noise removal, verified against the raw pool). The installed `TOP_K` and the
  zero-displacement invariant are untouched — dynamism governs annex width only.
  `ENFORCER_ANNEX_DYNAMIC=0` reverts byte-identically to fixed sizing including the old
  `EXTERNAL_SLOTS=2` default. **Ledger epoch: annex-width/conversion metrics window from this
  release.**

## [0.25.2] — 2026-08-24

### Fixed
- **Codex MCP wiring (ADR-0035): the retrieval organ was silently dead in every Codex session.**
  The first Codex-side validation (248 tools enumerated, zero `skill-search` matches) found the
  root cause: Codex expands `${CLAUDE_PLUGIN_ROOT}` in plugin **hook** commands but leaves it
  literal in plugin **MCP** `command`/`args` (openai/codex#35762, Codex CLI 0.149.1) — so the
  plugin-declared server spawned a path that cannot exist, while hooks, the ledger and the
  shared index all kept working and the outage was invisible in every metric. ADR-0033's
  "reads `.mcp.json` the same way" claim is hereby corrected: true for hooks, false for MCP.
  - New `.codex-plugin/mcp.json` using Codex's native plugin-root mechanism — a relative
    command (`./bin/skill-search-mcp`) resolved against `"cwd": "."` (openai/codex discussion
    #28145) — portable across versioned cache dirs; `.codex-plugin/plugin.json` repointed at it.
    The shared `.mcp.json` stays untouched (Claude wiring proven; `auto_reindex` env source).
  - `SKILL_SERVER_RECORDS` deliberately omitted from the Codex descriptor: its `${HOME}` literal
    only Claude Code's launcher expands; the engine's `Path.home()` default is correct there.
  - **Env parity enforced:** `scripts/check_mcp_env_parity.py`, wired into driftcheck, fails on
    any shared key drifting between the two descriptors or any key invented only on the Codex
    side — two descriptors for one engine is otherwise a silent split.
  - Retest, executed against the deployed 0.25.2 Codex cache: Codex's loader now registers
    `command: ./bin/skill-search-mcp` with `cwd` resolved to the plugin root, and the server
    spawned exactly as Codex will spawn it completed initialize → tools/list (all four) →
    search_skills with ranked results. The broken registration turned out to be the
    plugin-provided entry itself (not a hand-registered one — `codex mcp remove` finds no
    user-scope server), so the manifest repoint is the whole migration; no user-side cleanup.
  - First Codex-side validation report:
    `plans/reports/codex-validation-260824-dual-harness-v0251.md` — 8 of 9 checks PASS on real
    Codex execution (harness detection `UNDER_CODEX=True / FOREIGN_SCOPES=('plugin',)`, offer
    isolation, `[claude]` annex render, kill-switch revert, live hooks + ledger `xh`,
    shared-index safety); the one FAIL is this wiring defect.

## [0.25.1] — 2026-08-24

### Fixed
- **The calibration artifact now lives in the durable home** —
  `~/.claude/skill-concierge/thresholds.json` — instead of `eval/` under the plugin root.
  Every `/plugin update` mints a fresh cache dir, so a generated file kept under the plugin
  root dies with each release: validating the 0.25.0 deploy showed no installed cache had
  **ever** carried one — doctor's `Corpus health` row only appeared when run from the source
  repo, and the per-skill tau floors (`ENFORCER_PER_SKILL_TAU`) would have silently fallen back
  to the global floor on every fresh install. Same artifact class, same fix as the flywheel
  manifest (ADR-0027) and `SKILL_TRIGGERS` (0.21.1). All three consumers now resolve durable
  home → legacy cache-local fallback, honoring the existing `SKILL_THRESHOLDS` env seam —
  which `doctor`'s corpus-health check previously ignored (it hardcoded the cache path, so the
  env override worked for the enforcer and calibrator but not for the check that reports on
  them). `calibrate_thresholds.py` writes to the durable home.

## [0.25.0] — 2026-08-24

### Changed
- **Cross-harness offer isolation (ADR-0034), amending ADR-0033.** The per-turn installed offer
  now contains only skills the *running* harness can actually invoke. ADR-0033 indexed both
  harnesses into one collection and let the offer span the union; measured live over six
  prompts, **18 of 48 offer rows** named skills the Skill tool cannot invoke here — each burning
  a slot and inviting a `USING:` the harness would refuse. After: **0 of 48**, offers still a
  full 8 rows.
  - `enforcer._retrieve` over-fetches to `TOP_K * 5`, drops rows this harness cannot invoke,
    and trims back to `TOP_K`. The multiplier is headroom, not a guarantee — where the sibling
    harness dominates a domain the menu can come back short, which beats padding it with rows
    the agent cannot act on.
  - `enforcer._retrieve_foreign` re-surfaces them from a **separate** query — top
    `ENFORCER_FOREIGN_SLOTS` (2) scoring ≥ `ENFORCER_FOREIGN_FLOOR` (0.40) — rendered as a third
    block marked `[codex]` / `[claude]` with the `get_skill` read-inline instruction. A
    dedicated query, never a partition of a widened one, is what makes displacement
    structurally impossible.
  - **A post-filter, not a Qdrant `must_not scope`.** Scope records where a skill's indexed copy
    lives, which is not the same question as whether this harness can invoke it. Claude Code
    layers plugin enablement across user → project → project-local settings, but discovery reads
    the user file only — so a plugin enabled for one project is dropped, its Codex twin wins the
    name, and 24 `agent-skills:*` skills Claude invokes fine carry `scope: codex-plugin`. A
    query-side filter deleted all 24 from the offer and printed them as "NOT invocable here".
    `_invocable_twin()` resolves installation (`installed_plugins.json`) **and** the merged
    settings per session — in the hook, where a per-project question belongs, never in a
    machine-global index (the ADR-0028 hazard). A key absent from `enabledPlugins` counts as
    ENABLED, matching Claude Code; marketplace collisions resolve by union, so an enabled copy
    is never lost to JSON key order; and an unreadable manifest means "unknown", which drops
    **nothing** — the drop is conditioned on positive knowledge, because failing the other way
    silently reinstates the mislabelling this replaced.
  - **Foreign scopes are derived, not hardcoded to one.** From Claude: `codex-plugin` +
    `codex-personal` (a surviving `codex-personal` row is always genuinely unreachable, since
    discovery walks the Claude root first and claims any shared name as `personal`). From Codex:
    `plugin` only — `personal` is deliberately not foreign there, because that same walk order
    means a skill in both personal roots is tagged `personal` while Codex can invoke it via
    `~/.codex/skills`, and the twin rescue is unavailable on that side.
  - Nothing at module scope touches the filesystem unguarded: `Path.cwd()` raises when the
    working directory has been deleted, and an import-time raise turns a fail-silent hook into a
    traceback on every turn. Pinned by the selftest.
  - Harness detection uses **precedence** (`CLAUDE_PLUGIN_ROOT`, else the hook's own resolved
    `__file__`) and never resolves a falsy candidate: `Path("").resolve()` is the cwd, which
    would invert the filter for any session sitting under `~/.codex/`.
  - **Both annex queries now run after the getaway and actionability gates**, not before. They
    were issued ahead of the gates, so a suppressed turn paid two Qdrant round-trips for a
    result it discarded; the third round-trip this release adds would have doubled that inside a
    hard per-turn budget. Rendered output is unchanged.
  - `search_skills` and chain hints are untouched: the ADR-0033 union still governs there.
  - Ledger `offer` events gain `xh`, consumed by `analyze.py._cross_harness_annex_stats`
    (conversion keyed on the exact offered name, not a prefix).
  - Kill-switch `ENFORCER_CROSS_HARNESS=0` restores the pre-change request shape and output.
  - **Epoch note:** this changes what `offered` contains — window any offer-composition metric
    at this release rather than pooling across it.

### Added
- **`doctor` gains a `MCP reachable` check.** Every other row answers *is the index healthy*;
  none answered *can the agent reach it*, and the two come apart. An install disabled for the
  current project (`/mcp`) leaves the whole engine green while `search_skills` / `get_skill`
  simply do not exist for that session — observed 2026-08-24, a full session ran with the
  concierge dark while doctor reported OK on every line. `Duplicate MCP` could not catch it: it
  counts installs and says nothing about their state. WARN rather than FAIL, because the
  enforcer's per-turn offer queries Qdrant over REST and keeps working; fail-open to N/A when
  the `claude` CLI is absent or the call fails.

### Fixed
- **Category-grouped plugin skills were invisible to the retriever.** `PLUGIN_GLOB` and
  `CODEX_PLUGIN_GLOB` matched only `skills/<skill>/SKILL.md`, so a plugin that groups its skills
  one level deeper was silently unindexed: **35 installed, invocable `mattpocock-skills`
  skills** could never be offered or retrieved. `_plugin_paths()` now globs both caches at both
  depths. Bounded to exactly one extra level, order-preservingly de-duplicated, with a
  structural phantom guard — a nested hit whose grandparent already matched the flat glob is
  that skill's own payload (`references/`, an example skill shipped as docs), not a sibling
  skill. Derived at call time from the base glob rather than added as a second module constant,
  so the test conftest's existing single monkeypatch keeps discovery hermetic.
- **`scope` and `tier` had no payload index.** Only `name` did, so every enforcer query's `tier`
  condition was a linear scan over ~25k points inside a hard 100 ms cap where a timeout costs
  the entire offer. `server._ensure_collection` now indexes all three. Note this takes effect at
  the next reindex, not at deploy — `_ensure_collection` is only called from `build_index()`.
- **`SKILL_CODEX_ROOTS` was not forwarded to the detached reindex** (`auto_reindex._mcp_env`) —
  the ADR-0026 env-forwarding gap class. Defensive today (`.mcp.json` does not pin it), but
  pinned there it would have made background rebuilds disagree with the live query index in
  both directions. The forward tuple now carries every engine-side flag readable from
  `.mcp.json`, and that invariant is stated at the call site.
- **`_visible_sidecar_names()` called `Path.cwd()` unguarded** (pre-existing). It runs on the
  chain-hint path, which is evaluated before `_inject`, so a session with a chain seed running
  from a deleted working directory silently injected nothing at all — exit 0, no offer, no
  signal. Now falls back to the machine-wide scopes; a project-scoped chain simply does not fire
  for that turn. Pinned by the selftest alongside the import-time case.
- Enforcer module docstring restated the per-turn budget, which had drifted: it still claimed
  "200ms within a ≲300ms total" while `EMBED_TIMEOUT_S` was live at 350 ms. Now states the
  actual sum-of-caps worst case against the 5 s hook timeout.

## [0.24.0] — 2026-08-24

### Added
- **Dual-harness Codex parity (ADR-0033).** skill-concierge now installs and governs in Codex
  as a first-class harness, not just Claude Code.
  - **Codex skill discovery:** the retriever indexes `~/.codex/skills` and
    `~/.codex/plugins/cache/**` alongside the Claude roots, under distinct `codex-personal` /
    `codex-plugin` / `codex-project:{root}` scopes — one shared Qdrant collection, no
    cross-harness point pruning. Codex cache hits are unfiltered (config.toml is TOML, not
    stdlib-parseable on the 3.10 floor); kill-switch `SKILL_CODEX_ROOTS=0` restores Claude-only
    discovery byte-identically (a reindex prunes the codex points).
  - **Codex plugin manifest:** new `.codex-plugin/plugin.json` (skills + mcpServers + interface;
    no hooks field — the validator rejects it, hooks are auto-discovered from
    `hooks/hooks.json`, same format and `${CLAUDE_PLUGIN_ROOT}` expansion). `.codex/hooks.json`
    mirrors the repo-dev openwiki commit gate for Codex sessions.
  - **Chain-hint mirror:** `enforcer.py`'s `_visible_sidecar_names` reads the codex scopes, so
    `next-skills:` chains fire for Codex-scope skills.
  - **Hermetic fixtures:** vendored-test conftest pins the Codex seams (and imports after the
    env-pinning block — `skills_discovery` reads seams at import time; the July branch's three
    failing tests now pass on machines with a populated `~/.codex`).
  - **Codex openwiki gate fails open:** the `.codex/hooks.json` parity-hook command carries a
    file-existence guard — a Codex session with `CLAUDE_PROJECT_DIR` unset no longer
    exit-2-blocks every Bash call (mirrors the `.claude/settings.json` wiring).

## [0.23.0] — 2026-08-23

### Added
- **External catalogs first-class in the per-turn offer (ADR-0032).** External catalog skills
  (ADR-0031) are promoted from the search-only tier to an **additive annex** in the enforcer
  offer — discovered by intent-match, at near-zero resident cost (the offer is an on-demand
  query, not the resident skill listing; mass-installing would blow the 3% listing budget).
  - **Zero displacement (hard invariant):** the installed offer is produced by the UNCHANGED
    installed query (`must_not tier=external`, limit `TOP_K`) — byte-identical whether the
    annex is on or off. A SEPARATE `_retrieve_external` query supplies the annex, so an external
    can never take an installed slot. (Two small queries beat one widened query, which would
    silently drop installed skills when externals ranked high.)
  - **Quota + floor:** at most `ENFORCER_EXTERNAL_SLOTS` (2) externals annex, only those
    ≥ `ENFORCER_EXTERNAL_FLOOR` (0.40, higher than installed's 0.18) — most turns show zero;
    the annex appears only on strong intent-match (the injection-surface safeguard). Rendered
    as a distinct `[external:<alias>]` block with the `get_skill` read-inline instruction.
  - **Usage-promotion (`hooks/scripts/auto_promote.py`, SessionStart):** an external skill used
    across ≥ `PROMOTE_MIN_TAKES` (3) DISTINCT sessions auto-graduates to a real installed skill
    via `catalogs.py promote` (symlink). Organic curation — the resident set grows only by
    demonstrated usage, never mass install. Idempotent, throttled, kill-switch `PROMOTE_ENABLED=0`.
  - **Telemetry:** the `offer` ledger event gains `ext`; `analyze.py` reports external annex
    offers + external offer→take session-conversion, distinct from installed, epoch-scoped.
  - **Kill-switch `ENFORCER_EXTERNAL_ANNEX=0`** restores ADR-0031 search-only exactly.
  - Enforcer selftest cases 10 (installed query byte-identical) + 11 (annex query/floor/slots/
    render/kill-switch); `auto_promote.py --selftest`; `analyze.py` external-annex case.

## [0.22.1] — 2026-08-23

### Fixed
- **doctor flywheel coverage no longer counts external catalog skills as "missing
  utterances."** `_indexed_skill_names()` (`scripts/doctor.py`) now excludes
  `tier: external` points, matching the flywheel/trigger generators that skip externals
  by design (ADR-0031). Without this, a registered catalog made doctor report every
  catalog skill as a permanent false coverage gap (e.g. "1604 missing"); it now reports
  only genuinely-uncovered installed skills. Also cleans the trigger-hygiene scan, which
  shares the same enumerator. Surfaced by validating the 0.22.0 deploy.

### Added
- **External catalog roots — multi-catalog retrieval without import (ADR-0031).** Third-party
  skill collections (e.g. a cloned awesome-skills repo of 1,600 skills) are now indexable for
  semantic retrieval **without installing anything** and at **zero per-turn context cost**.
  Eleven owner decisions from a design interview 2026-08-23; highlights:
  - Operator-owned config `~/.claude/skill-concierge/catalog-roots.json`
    (`{alias: {path, include?, exclude?}}`, env seam `SKILL_CONCIERGE_CATALOG_ROOTS`); absent
    file = byte-identical behavior. Engine discovery folds catalogs in LAST (installed name
    always wins; a promoted symlink's catalog twin is suppressed by realpath), names minted
    `<alias>:<dirname>`, scope `catalog:<alias>` wired into `visible_scopes()` (machine-wide;
    root removal prunes via the existing scope mechanism).
  - **Search-only tier:** every catalog point carries `tier: external`; the enforcer's per-turn
    retrieval excludes the tier with one `must_not` (selftest case 10), so externals never
    enter the offer preview. `search_skills` merges them into the ranking marked
    `external: <alias>` + a `get_skill` consumption note (no `/command` — nothing installed).
  - **Consumption both ways:** read-inline via `get_skill` (payload-path fast lookup), or
    explicit promotion `catalogs.py promote <alias>:<name>` (symlink into `~/.claude/skills`,
    refuses collisions, broken promotions reported by `list` and doctor).
  - New management surface: `scripts/catalogs.py` (list/add/remove/promote, `--selftest`) +
    `skill-concierge:catalogs` skill; doctor gains a `check_catalogs` probe (missing root paths
    WARN). First registered catalog: `antigravity` (1,603 skills).
  - **Telemetry:** ledger logs `get_skill` deep pulls (PostToolUse matcher extended);
    `analyze.py` reports external takes split by catalog alias. Epoch note: window external
    metrics from this deploy.
  - **Exclusions by design:** skillOverrides generation skips catalog scopes (no dead budget
    entries), the next-skills sidecar skips them (chain hints are preview-layer), and the
    flywheel/trigger generators skip `tier: external` points — the utterance layer for
    externals is an explicitly deferred phase, not dropped.
  - SKILL-FIRST doctrine: external hits are `USING:`-eligible via the get_skill read-inline
    path (same take-bar; alias marks provenance, not a lower obligation).

## [0.22.0] — 2026-08-23

### Added — ADR-0031: external catalog roots
- Third-party skill collections are indexed for retrieval without being installed. The operator owns
  `~/.claude/skill-concierge/catalog-roots.json`; each skill is minted `<alias>:<name>` under scope
  `catalog:<alias>`, with `tier: external` on every point.
- Search-only tier: never in the per-turn offer preview; `search_skills` marks hits `external: <alias>`
  with a `get_skill` consumption note. Promotion is a symlink, refused on a name collision.
  skillOverrides, the sidecar and the flywheel exclude catalogs by design.
- New `scripts/catalogs.py`, the `skill-concierge:catalogs` skill and doctor's `check_catalogs`. The first
  catalog, `antigravity` (1,603 skills), is registered and indexed.

## [0.21.3] — 2026-08-20

### Changed
- **Operator-owned chain overrides (ADR-0030, `hooks/scripts/enforcer.py`).** Owner-reported
  critical flaw in ADR-0029's authoring model: `next-skills:` frontmatter lives in the SKILL.md
  upstream owns — an AgentKit upgrade or `/plugin marketplace update` rewrites the file and the
  next reindex silently wipes every curated chain ("GONE without anyone noticed"). Fix: chains
  for third-party skills are curated in `~/.claude/skill-concierge/next-skills-overrides.json`
  (flat `{name: [successors]}`, same durable-home pattern as keep-on), merged READER-SIDE in
  `_visible_sidecar_names()` — the sidecar's only consumer — so no engine patch, no reindex
  coupling, none of the ADR-0026 env-forwarding gap class. Override-wins per name, `[]`
  suppresses, fail-open; catalogue-membership + keep-off filters still apply to override
  successors. Absent file = byte-identical behavior; `--selftest` case 9b pins override-wins /
  dangling-drop / keep-off / suppress / absent-file / malformed-file.
- **8 ak workflow chains seeded in the overrides file.** brainstorm→plan→cook→test→code-review→
  ship→journal plus debug→fix→test (from the agent-playbook router study,
  `plans/reports/study-260820-2250-agent-playbook-router-portability.md`); all loaned frontmatter
  lines in `~/.claude/skills/ak-*` reverted — upstream files pristine, hints verified firing from
  overrides alone with a clean sidecar. `enforcer.py` changed → new ledger epoch.
- **`skills/setup/SKILL.md` declares `next-skills: skill-concierge:doctor`** — activates when
  the 0.21.3 cache materializes on `/plugin marketplace update` + reindex.

### Fixed
- **Keep-on router-guard false gap (prior session's fix, now shipped).** The guard warned about
  a bare `skill-search` entry that no longer exists as a catalogue name; `config/keep-on.json`
  drops it and `apply-overrides.py`/`keep-on.py` accept the namespaced `*:skill-search` form.
  Ships with the 08-07 allowlist proposal + journal and the 260820-0027 plan dir.
- **Dead "ADR-0030" citations retracted** (README / CHANGELOG / openwiki): the drafted
  clause-split number never issued; the real ADR-0030 is the chain-overrides decision above.

## [0.21.2] — 2026-08-20

### Changed
- **Enforcer timing + latency telemetry (`hooks/scripts/enforcer.py`).** Embed cap `0.20s -> 0.35s` (hook budget is `5s`, so the extra `150ms` is cheap) to cut the `65%` fallback rate where turns fell mute with no candidates. Every `offer` ledger event now carries `embed_ms`/`qdrant_ms` so `scripts/analyze.py --latency` can histogram per-epoch latency without guessing. Probe on this epoch: `embed 64ms p90 ~64ms`, `qdrant 13ms` — shim is healthy, timeout was the culprit. Wire-through covers `fallback`/`getaway`/`intent_skip`/`offer`.
- **Flywheel `max_tokens` `2048 -> 4096` (`scripts/flywheel_llm.py`).** Private gateway `api.thinhkhuat.com/deepseek-v4-flash` (confirmed permanent) was truncating `22` generations with `finish_reason=length`; the larger window lets the JSON schema close cleanly.
- **Menu breadth `TOP_K` `10 -> 6` (`.mcp.json`).** Aligns with the code default (`server.py:79`); cuts choice overload behind the `88%` offered-turn dodge (`analyze.py` `574/656`).
- **Chain hint `ak-plan -> ak-cook` (`~/.claude/skills/ak-plan/SKILL.md` `next-skills:`) + reindex.** Sidecar now `3` non-empty chains (`verify->handoff`, `doctor->flywheel`, `ak-plan->ak-cook`); complements the prior incremental win (`389` indexed, `1` changed -> `688` embedded / `5146` skipped vs full rebuild).
- **`scripts/analyze.py --latency`.** Histogram + `50ms` bucket view over `embed_ms`/`qdrant_ms`, epoch-windowed via `--since`/`--until`.

### Fixed
- **Overrides drift `-24` stale `caveman:*` keys** (`config/keep-on.json` vs `~/.claude/settings.json`) cleared via `apply-overrides.py`; `doctor.py` `status: OK` (was `WARN`). `39 on / 350 name-only`, no drift.



## [0.21.1] — 2026-08-19

### Fixed
- **SKILL_TRIGGERS pinned to the durable home (`.mcp.json`) + flywheel `_engine_env` forwards
  all 7 trigger-layer keys.** Audit finding: every automatic reindex built WITHOUT the
  utterance layer (the engine default path points into the versioned plugin cache, absent
  for the deployed venv), so the SessionStart auto-reindex pruned ~2-4k utterance points and
  the next env-corrected run re-embedded nearly everything — a prune/rebuild flip-flop across
  three call sites (auto_reindex, setup.sh, and flywheel's own post-generate reindex).
  Incremental core and flywheel scoping were proven sound by identical-env probes
  (embedded:0 / skipped:all). The path is ABSOLUTE, not ${HOME} — the raw literal survives
  only Claude Code's MCP launcher, not the json.load readers.

### Added
- **`skill-concierge:doctor` declares `next-skills: skill-concierge:flywheel`** — first live
  ADR-0029 authoring (the third-most-frequent observed successor in the ledger chains).

## [0.21.0] — 2026-08-19

### Added
- **Next-skill chain hints (ADR-0029) — engine-side skill chaining.** Skills can declare optional
  `next-skills:` frontmatter (comma/space successor names, catalogue ids exactly). The indexer
  writes a scope-keyed sidecar `~/.claude/skill-concierge/next-skills.json`
  (`{scope: {name: [successors]}}` — per-scope MERGE so concurrent sessions cannot
  last-writer-wins each other, ADR-0028's incident class; atomic `os.replace`; every indexed
  skill keyed so key presence doubles as catalogue membership), and the enforcer appends one
  `CHAIN-HINT:` candidate line to EVERY inject-bearing leg (ranked mandate, mandate-only
  fallbacks, all three AUTHORIZED-SKIP lines) when this session used a skill (auto OR
  slash-manual) within 15 min — a bounded 64KB ledger tail-read, zero new network, zero new
  state files. The hint bypasses nothing: successors are filtered through keep-off (ADR-0011
  outranks any resurfacing path) and catalogue/scope membership, and never enter the candidate
  set. ≤3-word turns stay hint-free (the ADR-0010 pre-gate injects nothing — documented limit).
  `ENFORCER_CHAIN_HINT=0` reverts byte-identically; `ENFORCER_CHAIN_TTL_S` (900) tunes the
  window. Doctrine gains a Red-Flags row (a hint is a preview, not a mandate). Vendored patch
  recorded in VENDORED.md — re-copy the venv engine + reindex to deploy (done: sidecar live
  with 413 keys). Pinned by `tests/test_chain_hint_e2e.py`, the enforcer selftest §9, and
  `test_parse_skill_next_skills_list`.
- **`ledger.py` sub-stamp.** `auto`/`manual` events carry `"sub": true` when the hook input
  has an `agent_id` (ADR-0020 positive proof), so subagent lanes are excluded from chain
  state and chain metrics instead of steering the main session's hint.
- **`analyze.py --chains`.** Cross-turn chain view over existing ledger events: per-session
  skill sequences (sub rows excluded, consecutive repeats collapsed, built-in slashes filtered
  via the live catalogue), successor bigrams, length histogram, longest chains — same
  `--since`/`--until` epoch-windowing as the uptake report. First live run: 130 sessions with
  skill use, 67 with chains (len ≥ 2); top pairs `verify-as-claimed → session-handoff` (×4),
  `skill-concierge:doctor → skill-concierge:flywheel` (×3), longest 15-deep.

### Cut
- **Multi-intent clause-split decomposition (drafted number never issued; the later ADR-0030 is a different decision) — cut on dual review,
  owner-ratified.** Per-intent retrieval already exists (`extra_queries` MAX-pool fusion;
  doctrine rule 2 now says so explicitly); the drafted enforcer-side mechanism failed its
  budget math beyond the embed leg (3 retrieves + up to 6 intent-gate POSTs under serial
  100ms caps) and would have been a fourth default-off limb.

## [0.20.8] — 2026-08-07

### Fixed
- **The engine-drift message named a cause it could not observe, and ruled out the remedy that
  usually works.** One symptom — the manifest was written by a different engine build — hides two
  causes with opposite fixes: a server still live on the old build (only a **restart** helps; a
  reindex writes our build and that server hands the mismatch straight back), or a manifest merely
  left over from the previous release (a **reindex** re-stamps it and clears). The text asserted
  the first — *"a live MCP server is on a different build … reindexing will not fix it"* — while
  **every engine upgrade lands in the second**, because changing the engine necessarily changes
  the build id. Seen on 0.20.7's own deploy: doctor printed `Running engine: 3 servers publish no
  build id` directly above `Retrieval health: a live MCP server is on an older build; restart
  (reindex will not fix it)` — two rows of one pass contradicting each other, one blaming the
  wrong remedy. An engine process can see its own build and no other process, so both emitters
  (`_staleness_warning`, `_health`) now state the observation, name **no** remedy, and route to
  doctor — which holds the live-server records and decides.
  **They must not swing to the opposite error either, and the first draft did.** Offering "run
  `reindex()`" reads as an instruction to the *model*: `_staleness_warning` rides in every
  `search_skills` reply, and `reindex()` is an MCP tool that runs **inside the very process whose
  build is in question**. Build ids are unordered md5 hashes, so a server cannot tell whether its
  own build is the newer or the older one — and if it is the older one, reindexing there re-embeds
  with the stale parser and re-stamps the manifest **backward**, flip-flopping against the
  session-start rebuild. The deleted "reindexing will not fix it" had been the only brake on that.
  Both emitters now say plainly not to reindex from the suspect process. Caught in adversarial
  review before release. Pinned by `test_drift_text_never_rules_out_a_reindex`,
  `test_drift_text_never_orders_a_reindex_from_the_suspect_process`, and
  `test_drift_text_never_asserts_a_live_old_server`.
- **`_write_manifest` truncated a file that a live server reads concurrently.** The SessionStart
  reindex rewrites the manifest while a server may be reading it; a plain `write_text` truncates
  first, so a reader could parse nothing and report "no index manifest — never indexed" on a
  perfectly good index. Write-then-`os.replace` now, matching the server records.
- **`doctor --selftest` mutated real state.** It called the live `_running_engine_state()`, which
  spawns the engine, scans `ps`, and **deletes files from `~/.cache/skill-search/servers/`** — a
  diagnostic self-test with side effects on the thing it diagnoses, and one that could hang on the
  un-timed subprocess. Everything in that assertion is stubbed now: 2.43s → 0.15s, records dir
  untouched.
- **doctor's `Running engine` row could report a server population its own classification never
  saw.** It scanned `ps` a second time for the row's count, after the classification had already
  scanned it — so a server starting or dying between the two calls put the count and the
  drift/unknown split out of step. One scan per pass now, with the live list carried alongside
  the classification it produced.

### Changed
- **doctor decides the drift remedy instead of relaying the engine's guess.** It holds the
  live-server evidence in the same pass, so `_drift_remedy` resolves which of the two causes
  applies and prints only that one — naming the specific pids. When the fleet is proven entirely
  on the current build it also becomes auto-fixable (`fix="reindex"`), so `doctor --fix` clears a
  leftover manifest. That is the **only** state that auto-fixes: a live server on an older build,
  an unproven fleet, and absent evidence all stay `fix=None`, because auto-reindexing past a live
  old server is the v0.20.6 defect re-armed. Any **other** issue in the same report (Qdrant
  unreachable, an embedder dim mismatch) also drops the auto-fix and is surfaced alongside —
  firing a reindex into a broken store repairs nothing and hides the real fault.
- **`_running_engine_state()` returns a named tuple, and the seam it feeds is tested.** The shape
  grew a `live` field mid-change and every consumer had to be renumbered by hand; named fields make
  that class of mis-wire impossible. The seam itself — `check_engine_health` handing the right
  fields to `_drift_remedy` — is now pinned by a stubbed `_selftest` case, after review reproduced a
  plausible mis-wire that reported "pid 11, 22 still run an older build" on a **clean** fleet with
  the selftest green: the same failure shape this release exists to retire, one layer up.
- **The two per-pass caches are cleared from one place** (`_reset_pass_caches`, called at the top
  of `run_all()`), and `_selftest` now asserts the **wiring** rather than the helper: it drives the
  real `run_all()` with a probe check that records what a check actually observes. The previous
  assertion called the reset helper directly and stayed green while `run_all()` referenced a
  renamed function — verified with a negative control, which fails as intended when the reset call
  is removed.

## [0.20.7] — 2026-08-07

### Fixed
- **doctor's `Running engine` check accused every live server after a routine `setup.sh`.**
  0.20.6 added the check to catch a server executing an engine build older than the one on
  disk. It answered that question with timestamps: each process's start time (from
  `ps -o etime=`) against `max(st_ctime, st_mtime)` of the venv engine's `*.py` files. But
  `setup.sh` re-copies the engine on EVERY run — it is idempotent by design — so those
  timestamps advance even when the bytes do not move. The first deploy of 0.20.6 proved it
  within minutes: engine content unchanged (`server.py` md5 identical before and after), mtime
  pushed to 23:30:54, a server started 23:28:43 → three servers flagged, while the engine's own
  `health()` correctly reported `stale: false`. Two diagnostics of the same fact, disagreeing.
  The check now compares **build identity**, which moves only when the code moves. Each MCP
  server publishes the build it runs to `~/.cache/skill-search/servers/<pid>.json` at startup
  (`SKILL_SERVER_RECORDS`), and doctor looks it up instead of inferring it. A no-op re-copy is
  invisible here by construction. `started_at` in each record guards pid reuse — a dead
  server's leftover record can no longer lend its build to whatever process inherits the
  number, which would have been the same false accusation one layer down. CLI runs are
  excluded by their flags: a `skill-search --reindex` can run for minutes and matches the same
  binary path, but writes no record, so counting it would report a permanent unknown-build
  server that is really just a busy reindex. Fail-open (N/A) against an engine too old to
  publish an id, so upgrading doctor ahead of the venv reports nothing rather than everything.
  Pinned by `doctor.py --selftest` (`_classify_servers`, `_parse_server_lines`).
  Adversarial review of the fix itself caught three more instances of the same class before
  release, each now pinned by a selftest case: a record naming **no** build (the engine's own
  `"unknown"` fail-open sentinel) was reported as *proven* drift, so the remedy — restart — would
  re-derive the same sentinel and never clear it; the pid-reuse guard used a **symmetric**
  time window, but the gap it must absorb is one-sided (a record is stamped after the launcher's
  prelude, which contains the ADR-0018 pip resync — long exactly when a plugin update makes
  drift matter most), so a slow start filed a healthy server as unprovable for its whole life;
  and the unknown-build warning **asserted a cause** ("started before this engine") that four of
  its five paths do not share, sending users to restart on the ones a restart cannot fix.
- **`doctor --fix` could report failure after a successful repair.** The `--health` memo added
  above was module-scoped and never invalidated, so the post-fix re-check — whose entire purpose
  is to observe what changed — replayed the report captured *before* the fix ran. Starting a
  stopped Qdrant container or reindexing a stale index would repair the system, then reprint the
  identical failure and exit 1. The memo is now cleared at the top of `run_all()`, keeping the
  within-pass saving (two checks, one engine spawn) and dropping the across-pass staleness.
  Caught in review before release; pinned by `doctor.py --selftest`.

### Added
- **`SKILL_SERVER_RECORDS` is pinned in `.mcp.json`** and doctor resolves the pin **before** any
  environment variable — inverted from every other seam on purpose. Doctor is reading an artifact
  the *server* writes, and the server's environment is the one `.mcp.json` hands it, so a shell
  export on the reader's side could only split the two: doctor would read an empty directory and
  report every live server as unproven. This repo has shipped that writer/reader split twice
  (`auto_reindex._mcp_env()` v0.16.1, `setup.sh env_run()` v0.20.5). Records are written
  write-then-`os.replace`, since they are read by a concurrent process by design and a truncating
  write would let a reader see a torn file and call the build unknown.

### Changed
- **`health()` publishes `engine_build` on every report, not only under drift.** Which build a
  process runs is a fact about that process, true with or without an index; emitting it only
  when something is already wrong made it a drift flag, so the one reader that needs a *healthy*
  process's build — doctor, measuring every live server against it — could not get it, and
  would have had to re-derive `_engine_build()`'s hashing rule in a second copy free to stop
  agreeing. Shape is unchanged, `{running, index_written_by}`; `index_written_by` is now `null`
  when there is no drift. Consumers must key on `index_written_by`, **not** on the field's
  presence — `doctor.py::_is_engine_drift` does, and mere-presence keying would flag every
  healthy run. Pinned by `test_health_always_reports_running_engine_build` and
  `test_health_reports_running_build_even_without_a_manifest`.

## [0.20.6] — 2026-08-06

### Fixed
- **Frontmatter values were embedded with their YAML scalar syntax attached.**
  `skills_discovery.parse_skill` took the regex capture verbatim, so `description: >-`
  carried the literal `">-"` plus every continuation line's newline and indent into the
  indexed text, and `description: "…"` kept its surrounding quotes. That text IS the base
  vector, so the retriever was scoring skills partly on punctuation. New `_unwrap_scalar`
  handles the three shapes frontmatter uses — block scalars (`|` literal keeps line breaks,
  `>` folded folds to spaces on paragraph boundaries; chomping and indent indicators
  tolerated), quoted flow scalars (quotes stripped, `\"` / `''` unescaped), and plain wrapped
  scalars (newline+indent folded to one space) — and is applied to `description:` **and**
  `when_to_use:`. Still dependency-free: not a YAML parser.
  **Measured on the maintainer's catalogue: 210 of 416 skills carried the leak → 0.**
  Distinct from 0.20.4, which fixed the value TERMINATOR (hyphenated next-keys being
  swallowed); this fixes the value's own syntax. Pinned by
  `tests/test_discovery.py::test_parse_skill_description_unwraps_yaml_scalars`.
  **Deploying needs a FORCED reindex** — the parsed text changes while the file content hash
  does not, so the incremental path skips every skill.
- **A replaced engine under a running server was reported as "disk changed".**
  A long-lived MCP server keeps executing the engine bytes it imported at start. When the venv
  engine is replaced underneath it — a `setup.sh` re-copy, or a repo build overwriting the
  deployed one — that server and every fresh CLI process parse the same `SKILL.md` files with
  DIFFERENT parsers, so they derive different `_disk_signature()` values from an UNCHANGED
  disk. Whichever writes the manifest last hands the other a false `disk changed since last
  index — run reindex()`, for the life of that process; the reindex then hands it straight
  back. Observed three times in one evening while deploying this release's own `_unwrap_scalar`
  change (which moves parsed text by design): the server computed `c197a923` while a fresh CLI
  computed `aa2c4f1d` — same CWD, same env, same manifest file.
  `_write_manifest` now stamps the writing engine's build id (`_ENGINE_BUILD`, hashed at import
  from `server.py` + `skills_discovery.py`; computing it lazily would hash the NEW bytes the
  process is not running and the check would be inert). On a mismatch `health()` reports
  `engine_build {running, index_written_by}`, sets `stale` to `null` — unknowable across
  builds, not false — and names the remedy: **restart**, not reindex. Legacy manifests with no
  `engine` key, and an `"unknown"` sentinel on either side, are never treated as drift.
  Pinned by `tests/test_indexing.py::test_health_reports_drift_not_false_disk_changed`.
- **The commit-gate hooks wedged every Bash call when `CLAUDE_PROJECT_DIR` pointed elsewhere.**
  `.claude/settings.json` ran both guards as `python3 "${CLAUDE_PROJECT_DIR}/scripts/…"` on
  matcher `Bash`. In a session launched from another directory that path does not exist, python
  exits non-zero, and a PreToolUse hook error rejects the tool call — so every shell command in
  this repo failed, including the verification the guard exists to protect. Each script's own
  fail-open never applied, because the script never started. Both now no-op when the file is
  absent and `exec` it otherwise, so exit code and stdout still pass through untouched and the
  gate is unchanged wherever the script exists.

### Added
- **doctor: `Running engine`** — flags live MCP servers that started before the current venv
  engine build, naming their pids. `Engine freshness` compares two files on disk (venv vs
  deployed source) and is blind to the process dimension: a server that started before the
  refresh keeps executing the old bytes, and no amount of re-copying changes that. Reported as
  WARN with **no auto-fix**, because the remedy is a restart — routing it through the reindex
  auto-fixer would clear the CLI-side symptom while the live server stayed broken. Compares
  process start time against `max(ctime, mtime)` of the venv engine (`cp -p`, `rsync -a`,
  `tar -x` and `shutil.copytree` all PRESERVE mtimes, which would date the engine to its build
  time and yield a false all-clear), and runs `ps -A -ww` so BSD width-truncation cannot clip
  the match target when stdout is a pipe.

### Documentation
- **`docs/caveats.md` §16 — the always-on allowlist is a budget, not a list.** Two upstream
  behaviours were silently defeating curated keep-on sets, both confirmed against the official
  Claude Code docs (`skills.md`, `settings.md`) and the 2.1.223 binary:
  (1) **`skillOverrides` does not apply to plugin skills at all** — the resolver returns `"on"`
  for anything plugin-sourced before reading the map, so no key format works; measured 63
  plugin skills ≈ 5,280 tok/turn that only `/plugin disable` can reclaim. `apply-overrides.py`
  still reports "in sync" the whole time.
  (2) **Over budget, descriptions are DROPPED, not truncated** — `skillListingBudgetFraction`
  yields `contextWindow × 4 × fraction`; past it, entries are sorted by
  `usageCount × 0.5^(daysSinceUse/7)` (from Claude Code's own `skillUsage` in `~/.claude.json`,
  not this repo's ledger) and greedily fitted, so a long description loses its slot to a shorter,
  less-used skill. Records the remedy order (trim at source → demote → raise the fraction) and
  the measurement paths (`/doctor`, the `/context` Skills row, `--debug`). Also corrects the
  keep-on skill's timing note: overrides apply on the **next turn**, not the next session.


## [0.20.5] — 2026-07-31

### Fixed
- **`setup.sh` rebuilt the index without the trigger layer the server queries with.**
  `env_run()` forwarded only `SKILL_QDRANT_URL` / `SKILL_EMBED_BACKEND` / `SKILL_EMBED_MODEL`
  from `.mcp.json`, so `--reindex` ran at engine defaults — `SKILL_LLM_TRIGGERS` **off**
  (default `"0"`) and `TRIGGERS_MAX` **12** (server: `1` and `16`). Every setup run therefore
  pruned the utterance points and built a layer composition the query server does not serve.
  Observed: trigger points dropped 4605 → 4520, and the MCP reported `stale: true` with
  "disk changed since last index" on a *freshly built* index — so every `search_skills`
  reply carried a spurious "run reindex()" warning while `dark_skills` and `stale_points`
  were both empty.
  This is the same gap `auto_reindex._mcp_env()` closed in 0.16.1 (ADR-0026); `setup.sh`
  was never updated. It now resolves `SKILL_LLM_TRIGGERS`, `TRIGGERS_MAX`, `SKILL_TRIGGERS`
  and `SKILL_BODY_TRIGGERS` through the existing `read_mcp()` single-source-of-truth helper
  — the same key list `auto_reindex` uses — and exports each only when non-empty, because an
  empty `SKILL_LLM_TRIGGERS` reads as `"" != "0"` and would switch the layer ON by accident.


## [0.20.4] — 2026-07-31

### Fixed
- **Frontmatter values no longer swallow the next key when that key is hyphenated.**
  `parse_skill()` ended a `description:` / `when_to_use:` value at `(?=\n\w+:|\Z)`. `\w` is
  `[A-Za-z0-9_]` and excludes `-`, so a hyphenated key did not terminate the capture and its
  raw key/value line was folded into the value. Common offenders on a real catalogue:
  `user-invocable:` (97), `argument-hint:` (31), `allowed-tools:` (23),
  `disable-model-invocation:` (16), `compatible-tools:` (1).
  The damage was twofold: the polluted text went into the skill listing, and — the part that
  matters — into the text that gets EMBEDDED. A skill vector carrying the literal
  "user-invocable: true" is retrieval noise, so this quietly degraded ranking for every
  affected skill. Measured before the fix: **168 of 356** personal skills polluted, ~6.8k
  characters (~1.7k est. tokens) of frontmatter junk in the index. After: **0**.
  The terminator is now the named `_FM_NEXT_KEY = r"(?=\n[\w-]+:|\Z)"`, shared by both
  patterns so they cannot drift apart. Regression test pins all four offending key shapes.

  **Requires a full reindex** (`--reindex --force`) to re-embed the cleaned descriptions —
  an incremental pass will skip unchanged files and keep the polluted vectors.


## [0.20.3] — 2026-07-30

### Fixed
- **Skill identity is the DIRECTORY name — `skillOverrides` finally apply.** `parse_skill()`
  read frontmatter `name:` and fell back to the directory, with a comment claiming that
  "matches Claude Code rule". It does not: Claude Code identifies a skill by its directory and
  ignores frontmatter `name:` entirely. Verified against a live catalogue — `~/.claude/skills/zread-cli`
  ships `name: zread`, a perfectly valid slug rather than an unparseable one, and Claude Code
  still lists and overrides it as `zread-cli`.
  Every skill whose two names differed therefore had its name-only budget override written under
  a key Claude Code never looks up. The override silently never applied and the skill's full
  description stayed resident in every turn — while `apply-overrides --check` reported
  "in sync, no drift", because it only ever compared its own computed map against itself.
  Measured on a 606-skill catalogue before the fix: **122 skills mismatched** (121 personal,
  1 plugin), **~9.6k est. tokens** of description resident per session, and **21 of 32** curated
  `keep-on` entries silently unmatched ("not present on this machine"). After: 0 mismatches,
  all 32 keep-on entries resolve.
  Regression test added covering all three shapes seen in the wild — a valid slug that simply
  differs (`zread` / `zread-cli`), a legacy namespace (`ak:plan` / `ak-plan`), and a spaced
  display name (`Excel Analysis` / `excel-analysis`).

### Changed
- `driftcheck.json` no longer mirrors the version into `.codex-plugin/plugin.json`. That file is
  part of the in-flight dual-harness work and is not in this release; the declaration had been
  committed ahead of the file, leaving the drift guard red at HEAD. The dual-harness branch
  restores it.
- `README.md` version badge and Status lead corrected — both had been bumped to `0.21.0` ahead
  of the release they describe.


## [0.20.2] — 2026-07-17

### Added
- **`doctor` now audits junk ALREADY AT REST in the utterance layer** (`Trigger hygiene`).
  0.20.1 stopped a degraded model from *writing* junk; nothing audited what earlier runs had
  already stored. Found in the wild immediately after: 5 skills held empty strings, one-char
  noise and a phrase repeated three times, written by a degraded model before the write-side
  filter existed.
  The reason it hid so well is the load-bearing part: **coverage measures presence, not
  validity.** A skill whose utterances are all junk still has a non-empty `llm_triggers`
  block, so it counts toward `N/M skills have utterances`, never appears in the "missing"
  list — and the generator then skips it *forever* (cache-hit + layer present). A green
  `467/467` was hiding junk. The check re-runs `clean_triggers()` over each live skill's
  stored layer and WARNs when the layer would not survive generation today; the junk
  definition is imported, never restated, so the check cannot drift from the generator.
- **`doctor --fix` purges junk utterance layers.** Drops the poisoned layer (keeping any
  prose layer), clears the skill's generation-cache key, and reindexes — backing up
  `eval/triggers.json` first. It deliberately does **not** regenerate: doctor never calls the
  LLM. Purging IS the repair — a purged skill falls back to description+body retrieval (no
  worse than junk phrases pointing the wrong way) and, with the cache key gone, the next
  flywheel run rewrites it properly instead of skipping it as already covered.
  Known limit, unchanged from 0.20.1: this is a *mechanical* junk filter. Semantically-wrong
  but well-formed output (a degraded model echoing the prompt's own example vocabulary) still
  passes — utterance quality depends on a healthy endpoint, and no check substitutes for that.

## [0.20.1] — 2026-07-17

### Fixed
- **The flywheel could never reach an uncovered skill.** `auto_flywheel` runs
  `flywheel.py --generate --limit 25`, but `llm_triggers.run()` / `llm_eval_gen.run()` sliced the
  *alphabetically sorted full skill list* to `limit` **before** filtering out the skills that were
  already covered. The first 25 names alphabetically were all covered, so every capped run spent its
  entire budget on no-ops and reported `generated=0` while 29 skills sat with no utterances —
  permanently, no matter how often the hook fired. The cap now applies **after** filtering to
  work-needed skills (measured on the live index: 0/25 → 25/25 slots doing real work). This restores
  the behaviour `openwiki/architecture/enforcement-gate.md` already documented ("generates for just
  those"); the docs were right and the code never matched them.
- **`doctor` reported `0/467` utterance coverage on a fully-covered install.** `check_flywheel()`
  read `ROOT/eval/triggers.json` while every other tool honours the `SKILL_TRIGGERS` env seam. Run
  from the plugin cache — which has no `eval/` — it read an absent file, took the empty set as
  "nothing covered", and contradicted the last-run record it printed on the same line. It now honours
  `SKILL_TRIGGERS`, and reports **"coverage unknown"** (WARN) when the file is missing or unreadable
  instead of miscounting: an absent file is not evidence of zero coverage.
- **A degraded local model could poison the live index.** `validate_reply()` only checked "a list of
  ≥4 strings", so a model that had gone off the rails passed schema validation with empty strings,
  one-character noise (`'>'`, `'Đ'`) and the same phrase repeated — and those merged into
  `triggers.json` and were reindexed into retrieval. The Vietnamese-parity retry made it worse:
  pressed for Vietnamese, a degraded model echoed the literal words `'tiếng Việt'`, which then
  counted as a Vietnamese trigger and satisfied the retry. Validation now runs on *cleaned* phrases
  (`clean_triggers()`): empties, sub-4-character noise, low-variety strings, duplicates and that VN
  echo are dropped before both the count check and the merge. Known limit: this catches malformed
  junk, **not** semantically-wrong-but-well-formed output (a degraded model echoing the prompt's own
  example vocabulary still passes) — utterance quality still depends on a healthy endpoint.

### Added
- **`git commit` is gated on openwiki parity** — a `PreToolUse(Bash)` hook (`scripts/openwiki_parity_guard.py`,
  wired in `.claude/settings.json`) **denies** the agent's `git commit` tool call when `openwiki/quickstart.md`
  names a different version than `.claude-plugin/plugin.json`, or when any relative link under `openwiki/` is
  broken. Version parity is delegated to `driftcheck.py` (the wiki's `**Version:**` line is registered as one
  more mirror) rather than reimplemented, so there is no second checker to drift against. Matches on `Bash`, not
  `Bash(git commit*)`, so the compound `git add . && git commit` cannot bypass it. Fails open on internal error;
  `OPENWIKI_GUARD=0` overrides. A stale wiki gets read as authoritative — the commit is the checkpoint.
- **Graph-staleness NOTICE on `git commit`** — a second `PreToolUse(Bash)` hook
  (`scripts/graph_staleness_notice.py`) reports which **git-tracked** files have moved ahead of
  `graphify-out/manifest.json`, using graphify's own `detect_incremental()` rather than a second staleness
  definition. It **warns and never blocks**, and never emits `permissionDecision` (an `"allow"` there would
  auto-approve every commit and silently disable the permission prompt). Deliberately not a deny: `graphify-out/`
  is gitignored so a stale graph never ships, and doc refreshes cost LLM calls — a gate must be proportionate to
  the harm and the cost of the fix. Scoped to tracked files because graphify indexes scratch dirs that churn every
  turn, and a warning that always fires is one you learn to ignore. `GRAPH_NOTICE=0` overrides.
- **graphify post-commit / post-checkout hooks** (`graphify hook install`) — auto-rebuild the knowledge graph's
  code layer (AST only, no LLM) after each commit. Doc changes are deliberately ignored by that hook; the notice
  above covers that gap.

### Changed
- **`graphify-out/` is gitignored scratch** — the knowledge-graph build (`graph.json`, `graph.html`,
  `GRAPH_REPORT.md`, per-file extraction cache) is derived output, rebuildable from source. Added to the
  tool-state line in `AGENTS.md` / `CLAUDE.md` / `openwiki/operations.md` (kept in parity by
  `scripts/check_doc_parity.py`).
- **Flywheel generation model set to `gemma-4-12b-it-qat-optiq`** via `FLYWHEEL_LLM_MODEL` in
  `~/.claude/settings.json`. This **reverses the 0.20.0 swap to `gemma-4-e4b-it-qat-optiq`** on
  reliability grounds, not on retrieval quality: the e4b model degraded mid-run, emitting junk and
  then regurgitating the system prompt's own example words (`triage`/`sort`/`backlog`/`incoming`)
  as triggers for unrelated skills. 0.20.0's measured case for e4b (MRR `0.231 → 0.462`) is **not**
  refuted here and no re-measurement was run — this is an operational fix for an endpoint that was
  producing unusable output. The code default in `scripts/flywheel_llm.py` is deliberately left at
  e4b; the env var is the live seam and overrides it.

## [0.20.0] — 2026-07-10

### Changed
- **Flywheel generation model is now `gemma-4-e4b-it-qat-optiq`** (was `gemma-4-12b-it-qat-optiq`).
  Set it via `FLYWHEEL_LLM_MODEL`; the code default in `scripts/flywheel_llm.py` follows. Measured on a
  full `--generate` pass (408 skills, 0 errors) plus a 20-probe held-out retrieval eval scored 433-way
  offline against both trigger sets: MRR `0.231 → 0.462`, mean rank `56.6 → 13.1`, top-3 `5/20 → 13/20`.
  Prompt compliance improved too — triggers/skill `7.70 → 9.05`, Vietnamese phrases/skill `2.32 → 3.33`.
  False-fire pressure on true-negative chit-chat queries did **not** rise (mean max-score `0.545 → 0.525`).
  Caveats: on the 14 like-for-like probes (skills both models wrote triggers for) 7 improved and 5
  regressed (`come-clean` 1→7, `git-commit` 9→22); the headline MRR gain is partly carried by 6 newly
  added skills that previously had no utterances at all. `precision_eval.py` could not adjudicate this
  swap because the same run regenerated `eval/scenarios`, making it circular.

### Fixed
- **A truncated completion no longer silently drops a skill from the utterance layer.**
  `flywheel_llm.chat()` read only `choices[0].message.content` and never inspected
  `finish_reason`; its retry loop fires on HTTP 503 alone. So a completion cut short at
  `max_tokens` surfaced as an opaque `JSONDecodeError`, which `llm_triggers.run()` catches with
  a bare `except`, prints `WARN`, and skips — costing that skill its triggers with no signal
  beyond a stdout line. `chat()` now raises `TruncatedCompletion` on any explicit
  `finish_reason != "stop"` (an *absent* field is tolerated: some OpenAI-compatible gateways
  omit it, and absence is not evidence of truncation). The guard keys on the field, never on
  whether the body parses — a `length` cut can leave syntactically valid but semantically short
  JSON that `json.loads` accepts happily. Regression tests: `tests/test_flywheel_llm_truncation.py`.

  Root cause, reproduced and independently validated: LM Studio enforces `json_schema` strictly,
  `pattern` and `minItems` included. A regex the model is unlikely to satisfy (e.g. requiring a
  Vietnamese character while the prompt asks for English) masks the string-closing quote until
  that obligation is met; the model emits non-quote characters until the token cap. Confirmed on
  `gemma-4-e4b-it-qat-optiq` and `gemma-4-12b-it-qat-optiq`. It is **not** unicode-specific — an
  ASCII regex requiring a digit reproduces it — and **not** a broken grammar: the same regex with
  a Vietnamese prompt returns valid JSON at `finish_reason: stop`. The live SCHEMA carries no
  `pattern`, so this was dormant, not active. Analysis:
  `plans/reports/library-fit-evaluation-260710-1634-chonkie-outlines-recommendation-report.md`.
- **The `FLYWHEEL_LLM_MODEL` code default pointed at a model no endpoint serves.** It was
  `gemma-4-12b-it-optiq`; the LM-Studio host serves the `-qat-` variant (`gemma-4-12b-it-qat-optiq`).
  Any machine that never set the env var was configured against a non-existent model. README and
  `references/flywheel-llm-providers.md` documented the same dead default.
- Module docstrings in `flywheel_llm.py`, `llm_eval_gen.py`, and `llm_triggers.py` still described a
  "LAN Qwen client"; Qwen was dropped as the generator well before this swap (32% Vietnamese coverage).

## [0.19.1] — 2026-07-09

### Fixed
- **The global override map is no longer built from a CWD-scoped view.** `skillOverrides` lives in the
  global `~/.claude/settings.json`, but `discover_skill_names()` fed it from `discover_skills()`, whose
  project dir is `Path.cwd()/.claude/skills`. A map computed in one project and a map computed in
  another differ by that project's skills, so each session saw the other's keys as drift and rewrote
  the global file — churning a backup every time. This is the same failure the index had before
  [ADR-0028](docs/adr/0028-multi-session-index-scoping-and-installed-plugin-filter.md): a CWD-scoped
  view driving a globally shared artifact. Project-scoped skills are now excluded; the map is
  identical from every CWD (verified: 427 names from three different working directories).

### Notes
- `doctor`'s `-121 stale` override warning in 0.19.0 was **not** an `auto_overrides` bug. The hook runs
  the *installed* plugin copy, which at 0.18.1 had no installed/enabled plugin filter and so discovered
  548 skills — no drift from its own vantage point. It heals on its own once `/plugin update` lands
  0.19.x. The stale keys were pruned here (548 → 427; the 32 keep-on entries preserved).

## [0.19.0] — 2026-07-09

Concurrent Claude Code sessions each run their own MCP server against one shared Qdrant collection.
They were quietly deleting each other's project skills, and the index described plugin versions
nobody had installed. See [ADR-0028](docs/adr/0028-multi-session-index-scoping-and-installed-plugin-filter.md).

### Fixed
- **Sessions no longer prune each other's skills.** `SKILL_DIRS[1]` is `Path.cwd()/.claude/skills`, so
  every session saw a different skill set, while `build_index()` deleted any indexed point absent from
  *its* view. A reindex from one project reported `"deleted": 32` and wiped the project points another
  had just written; last writer won, forever, on a 30-minute hook throttle. Points now carry an owning
  `scope` (`personal` | `plugin` | `project:<root>`), `_prunable()` deletes only within
  `visible_scopes()`, and `search_skills` / `_indexed_names` filter to them. Verified live: a reindex
  from a foreign CWD reports `deleted: 0` and leaves all foreign project points intact.
- **Only the installed, enabled plugin version is indexed.** The plugin cache is append-only: 587
  `SKILL.md` collapsed to 256 unique `(plugin, skill)` pairs, 89 of them served by multiple versions
  and resolved by arbitrary glob order. `skill-concierge:doctor` was being scored against its **0.3.0**
  description while **0.18.1** was installed (31 versions cached), and `superpowers:*` was recommended
  while `enabledPlugins` had it `false`. `_installed_plugin_roots()` now reads Claude Code's own
  `installed_plugins.json` + `enabledPlugins`. **Fails open** (unreadable manifests → unfiltered cache
  + warning); `SKILL_PLUGIN_FILTER=0` reverts. Index: 548 → 427 skills, nothing invocable lost.
- **`health()` stops false-alarming.** It diffed a CWD-scoped disk view against the shared index and
  reported another project's skills as `dark_skills` — the alarm that invited the destructive reindex.
- **Per-project index manifest.** `_disk_signature()` is CWD-scoped but the manifest was one global
  file, so sessions overwrote each other and all reported a permanent `skills changed on disk since
  last index`. `META_PATH` → `index_meta-<md5(PROJECT_ROOT)[:8]>.json`; `SKILL_META_PATH` still wins.
- **`auto_flywheel` no longer arms its throttle against a stale index.** It and `auto_reindex` fire
  detached and unordered; coverage measured before the reindex lands reports a false `0 missing`, and
  stamping on that silenced the flywheel for 6h — a dozen new skills went a whole morning without
  utterances while the hook ran exactly as written. It now defers **without stamping**, and fails open
  on unknown counts.

### Changed
- **Utterance prompt v2 (ADR-0026 layer).** v1 asked for phrases "a user might type **to invoke this
  skill**", which primed the model to restate the description: ~1.0 against queries that already echoed
  the skill name, 0.5731 against a real paraphrase. Measured on the live embedder, long first-person
  sentences score *worse* (0.34–0.50 each); short phrases with **deliberately different vocabulary**
  score **0.7558** and take rank 1. The lever is vocabulary distance, not sentence-likeness.
- **`PROMPT_VERSION` namespaces the utterance cache key.** It hashed only the skill description, so a
  prompt rewrite regenerated nothing. Bumping it invalidates the cache; `auto_flywheel` regenerates
  `AUTO_FLYWHEEL_MAX_PER_RUN` (25) per session rather than one long GPU burn.

### Added
- `tests/test_auto_flywheel.py` — first tests for the hook layer (stale-index deferral, fail-open).
- Engine tests for scope tagging, scope-bounded pruning, installed/enabled filtering, and a regression
  guard pinning `SKILL_DIRS` to a **non-recursive** glob (a `**` there would walk the whole project
  tree — 6,334 `SKILL.md` under `CLONED/` on the dev machine).

## [0.18.1] — 2026-07-09

### Fixed
- **Flywheel regen cache moved to the canonical durable home.** `.flywheel-cache.json` now resolves to
  `~/.claude/skill-concierge/.flywheel-cache.json` (`SKILL_CONCIERGE_HOME`,
  [ADR-0025](docs/adr/0025-autonomous-override-freshness-and-keep-on-management.md)) instead of
  `ROOT/eval/` — the versioned plugin cache dir that `/plugin update` wipes. A cache under the ephemeral
  dir went cold after every update, so the next run treated all ~530 skills as cache-misses and
  regenerated the whole catalogue against the local LLM. `flywheel_llm.py` now owns the path
  (`CACHE_FILE`), shared by both generators (`llm_triggers.py`, `llm_eval_gen.py`).

## [0.18.0] — 2026-07-08

Flywheel Phase 2 ([ADR-0027](docs/adr/0027-flywheel-first-class-multi-provider.md)): the "just works"
auto-flywheel + a first-class slash surface. Utterances now flow to new skills automatically, with a
readable audit trail, and every skill-concierge slash command shows its argument hint.

### Added
- **`auto_flywheel` SessionStart hook** (`hooks/scripts/auto_flywheel.py`): when a LLM endpoint is
  configured **and** reachable, it detects skills missing utterances, generates for just those, and
  reindexes — **detached/non-blocking**, throttled (`AUTO_FLYWHEEL_THROTTLE_S`, default 6h), per-run
  capped (`AUTO_FLYWHEEL_MAX_PER_RUN`, default 25), gated `SKILL_AUTO_FLYWHEEL` (**default ON**), fully
  fail-open (unconfigured/unreachable → silent no-op → description+body fallback).
- **Global run manifest** (`~/.claude/skill-concierge/flywheel-manifest.json`, `scripts/flywheel_manifest.py`):
  every run (auto or manual) records timestamp, endpoint+model, per-skill status, totals, coverage,
  last error (last 20 runs). Any agent or user can read what the background flywheel did. Surfaced in
  the flywheel skill's status output and in `doctor`.
- **Smart `--generate`**: runs BOTH scenarios + triggers for new/changed skills (each generator
  content-hashes the description); `--triggers-only` skips the measurement-only scenario pass;
  `--limit <N>` caps skills per pass.
- **Namespaced slash commands + argument hints on all six skills**: `name: skill-concierge:<skill>` +
  `user-invocable: true` + `argument-hint` (the ClaudeKit pattern) so the hint surfaces on the
  `/skill-concierge:<skill>` form the menu shows (fixes the bare-`name:` hint-invisibility, CC #22063).

### Changed
- `doctor` `check_flywheel()` now also reports the last flywheel run from the manifest.

## [0.17.0] — 2026-07-08

Retrieval flywheel promoted to **first-class** ([ADR-0027](docs/adr/0027-flywheel-first-class-multi-provider.md)).
The utterance layer (ADR-0026) was the biggest 0.16.x gain but was buried behind a manual,
single-endpoint generation step. Now it's multi-provider, visible in `doctor`, and self-service via a
menu skill. The graceful fallback (no utterances → description+body) is unchanged — first-class is not
mandatory.

### Added
- **Multi-provider flywheel LLM routing** (`scripts/flywheel_llm.py`): `FLYWHEEL_LLM_API_KEY`
  (optional `Authorization: Bearer` → any OpenAI-compatible gateway) and `FLYWHEEL_LLM_SCHEMA_MODE`
  (`json_schema` | `json_object` | `off`, for endpoints that don't honor strict schemas), plus a
  `ping()` reachability preflight. Covers LM-Studio, Ollama (`/v1`), and 3rd-party gateways — see
  `references/flywheel-llm-providers.md`.
- **`skill-concierge:flywheel` skill** (`skills/flywheel/`): menu-visible. Status mode (default,
  read-only) shows endpoint health + per-skill utterance coverage; `--generate` runs the incremental
  generator (only new/changed skills call the LLM) then reindexes, gated on a live `ping()`.
- **`doctor` flywheel check** (`scripts/doctor.py` `check_flywheel()`): read-only, fail-open — reports
  configured? / reachable? / coverage (which skills lack utterances), so the flywheel is discoverable.

### Deferred (proposed, not shipped)
- The "just works" `auto_flywheel` SessionStart hook (auto-generate utterances for new skills when a
  LLM endpoint is configured + reachable), mirroring `auto_reindex`. Designed in ADR-0027 / the plan;
  Phase 2 pending operator green-light.

## [0.16.1] — 2026-07-08

### Fixed
- **Utterance layer was unstable across reindexes** ([ADR-0026](docs/adr/0026-llm-utterance-trigger-layer.md)):
  the detached SessionStart `auto_reindex` hook forwarded only the embedder/store keys from `.mcp.json`,
  so it rebuilt the index at engine defaults (`SKILL_LLM_TRIGGERS` off, `TRIGGERS_MAX` 12) and pruned the
  utterance points on every run. `hooks/scripts/auto_reindex.py` `_mcp_env()` now also forwards
  `SKILL_LLM_TRIGGERS`, `TRIGGERS_MAX`, `SKILL_TRIGGERS`, `SKILL_BODY_TRIGGERS` so the indexer builds the
  same index the query server serves. Found by the v0.16.0 go-live verification.

## [0.16.0] — 2026-07-08

LLM-utterance trigger layer landed live ([ADR-0026](docs/adr/0026-llm-utterance-trigger-layer.md)).
An offline free-local-LLM flywheel generated per-skill natural-utterance trigger phrases (532/532
skills, 100% bilingual EN+VN); these now feed the multivector index as MAX-pooled trigger points,
lifting retrieval recall without diluting the base vector. The generative model never touches the
≤300ms enforcer hot path — it runs offline at generation time only.

### Added
- **LLM-utterance trigger source** (`vendor/skill-search/skill_search/server.py` `_trigger_phrases`,
  behind `SKILL_LLM_TRIGGERS`, default OFF = byte-identical): layers the offline-generated utterance
  phrases (`eval/triggers.json` `llm_triggers` block) FIRST in the MAX-pool trigger layer, ahead of
  description- and body-derived phrases, deduped and capped COMBINED at `TRIGGERS_MAX` (raised to 16
  in the live deploy so utterances add slots rather than evict). Mirrors ADR-0016's engine-only fold;
  `build_triggers.py` carries a sync note. [VENDORED.md v0.16.0].
- **Flywheel generators** (`scripts/flywheel_llm.py`, `llm_eval_gen.py`, `llm_triggers.py`): offline
  LM-Studio client producing the per-skill eval corpus (`eval/scenarios-shadow/`) and utterance-trigger
  layer. Strict `json_schema`, thinking-off. Generated data is gitignored (regenerates from the scripts).

### Changed
- **`scripts/precision_eval.py` ranks skills, not points** — `search()` now uses `group_by name`
  MAX-pool (`/points/query/groups`), mirroring the live engine, so the shadow-vs-live gate measures
  skill-rank correctly on the multivector index (a raw point-search inflated rank/floor/crowding).

## [0.15.0] — 2026-07-06

Autonomous `skillOverrides` freshness + seamless keep-on management
([ADR-0025](docs/adr/0025-autonomous-override-freshness-and-keep-on-management.md)). Closes the
gap the 2026-07-06 name-only audit exposed: the retrieval index self-healed but the settings
budget never did, so newly installed skills leaked their full description on every turn until
someone re-ran apply-overrides. Additive, default-ON; no retrieval-scoring change (epoch anchor untouched).

### Added
- **Autonomous override self-heal** (`hooks/scripts/auto_overrides.py`): a SessionStart hook
  mirroring `auto_reindex.py` (fail-silent, throttled `AUTO_OVERRIDES_THROTTLE_S`=1800, detached)
  that reconciles `~/.claude/settings.json` `skillOverrides` **only when the discovered catalogue
  drifted** — the name-only budget stays fresh with zero human discipline, and a no-op session
  never rewrites settings or churns a backup.
- **`apply-overrides.py --check / --if-changed`**: `--check` reports drift and exits 1 without
  writing (the read-only detector); `--if-changed` reconciles only on real drift (the hook path).
  Shared compute-diff core; all existing safety (backup, atomic write, refuse-empty) preserved.
- **`scripts/keep-on.py` + the `keep-on` skill**: view / add / remove the always-ON allowlist
  (`config/keep-on.json`); add/remove re-apply the overrides immediately. The seamless surface
  for curating what stays fully-described vs name-only.

### Changed
- **`doctor` now detects override drift.** `check_overrides()` was existence-only — the blind
  spot that hid the 42-skill leak. It now runs `apply-overrides.py --check` and WARNs
  (auto-fixable) when the override map has drifted from the installed catalogue.
- **Single canonical durable home — `~/.claude/skill-concierge/`.** All state that must survive a
  `/plugin update` now lives under one user-owned dir, resolved in `scripts/_keepon.py`: the
  keep-on allowlist (`keep-on.json`, seeded once from the shipped default), the engine venv
  (`venv/`, was `~/.local/share/skill-concierge/venv`), and the ledger/logs/stamps (`logs/`, was
  `~/.claude/skill-telemetry/logs`). Supersedes the storage paths in ADR-0004/0006.
  **One-time deploy step:** the update carrying this needs a single `setup` run — it copies the
  old ledger over and rebuilds the venv at the new home (a venv can't be moved); after that the
  self-heal is normal.

## [0.14.1] — 2026-07-06

### Fixed
- **Chronic false `disk changed since last index` — root-caused and fixed** ([ADR-0024](docs/adr/0024-staleness-detector-content-not-mtime.md)).
  `doctor`'s retrieval-health check FAILed constantly and every `search_skills` warned stale, cleared only
  briefly by a reindex. Cause: the staleness detector (`server.py:_disk_signature`) fingerprinted
  `(path, mtime)` while reindex skips on `_content_hash` — so any mtime-only event (`/plugin update`
  re-materializing the version-pinned cache dirs, a re-clone, `touch`, a formatting-only save) tripped
  "stale" forever, and a reindex only masked it by rewriting the mtime snapshot. Fix: `_disk_signature`
  now fingerprints CONTENT (deduped skill name + `_content_hash`), the SAME signal reindex uses, so the
  detector stops false-firing and the all-cached-versions path churn (852 paths) collapses to the deduped
  indexed set (~530). Deploy runs a reindex (rewrites the manifest signature into the new content format).

## [0.14.0] — 2026-07-06

Anti-dodge integration — five superpowers-derived mechanisms fold anti-skip **doctrine craft** + a
**measurement loop** into the enforcement layer. Full arc + accepted caveats:
[`docs/anti-dodge-integration-v0.14.md`](docs/anti-dodge-integration-v0.14.md). Each ships default-ON
behind a one-var revert, with a selftest and an ADR.

### Added
- **H5 — over-fire authorized-skip lane** (`ENFORCER_SELFREF_SKIP`, default-ON): a narrow self-referential
  lane so the gate stops forcing pointless `search_skills` on trivial recap turns, guarded by a
  whole-prompt task-verb veto ([ADR-0019](docs/adr/0019-over-fire-lane-and-gate-legibility.md)).
- **H3 — subagent session-scoping** (`SKILL_SUBAGENT_STOP`, default-ON): `doctrine.py` suppresses
  injection inside subagents via the hook payload's `agent_id`; the audit excludes subagent/dispatch
  transcripts from the usage denominator ([ADR-0020](docs/adr/0020-subagent-session-scoping.md)).
- **H1 — rationalization harvest loop**: the audit captures verbatim false-skip rationalizations
  (scrubbed, gitignored) to feed doctrine, keeping `_skip_verdicts` pure
  ([ADR-0021](docs/adr/0021-rationalization-harvest-loop.md)).
- **H2 — Red Flags table**: `skill-first.md` rule-6/4 rationalizations rendered as a symptom→refutation
  table ([ADR-0022](docs/adr/0022-red-flags-rationalization-table.md)).
- **H4 — trigger-purity lint** (`SKILL_TRIGGER_PURITY`, shadow default / inert at release): rejects
  workflow-summary phrases from the MAX-pool trigger surface; ships shadow-only
  ([ADR-0023](docs/adr/0023-trigger-purity-lint.md)).

### Changed
- The `SKILL-CHECK` cross-file contract now recognizes the H5 SELFREF signature; count-side and
  harvest-side share one `_AUTHORIZED_SIGNATURES` tuple (anti-drift).

## [0.13.1] — 2026-07-05

Deploy-flow fix — the MCP engine can no longer go stale after a plugin update.

### Fixed
- **Self-healing launcher: `/plugin update` now refreshes the MCP engine automatically**
  (`bin/skill-search-mcp`, `setup.sh`, [ADR-0018](docs/adr/0018-self-healing-launcher-engine-resync.md)).
  The stable venv holds a COPIED engine (ADR-0004); an update ships new engine code to the cache but
  never touched the copy, so the MCP silently served STALE code until a manual `setup.sh` — exactly
  what left v0.13.0's query fanout dark after `/plugin update` + restart (doctor caught it, ADR-0013).
  Two causes fixed: (1) the launcher now stamps the deployed plugin version and, on a mismatch at
  spawn, resyncs the engine into the venv before exec — O(1) guard on the fast path, once-per-update
  resync, best-effort + fail-open (never blocks the MCP connect), stdout-clean; (2) `setup.sh`
  force-reinstalls the engine (`--force-reinstall --no-deps`), since the vendored package version is a
  static `0.1.0` that made plain `pip install` "already satisfied"-skip the changed copy. Residual: a
  dependency change (not just engine code) still needs a `setup.sh` rerun.

## [0.13.0] — 2026-07-05

Recall upgrades — help the right skill surface when a single conversational query would bury it,
and let the automatic offer show more of what retrieval found.

### Added
- **Query fanout / MAX-pool fusion in `search_skills`** (`vendor/skill-search/skill_search/server.py`).
  The tool now takes an optional `extra_queries: list[str]` — the caller passes 2–3 varied phrasings of
  the same need, the server embeds each and scores every skill by its single best-matching phrasing
  across the union (MAX-pool), so a skill a single phrasing buries still surfaces. Backward-compatible:
  omitting `extra_queries` is byte-identical to the old single-query top-k. Verified live (fusion lifts
  `codebase-onboarding` from below the cut to rank 3) and by new unit tests (`tests/test_fusion.py`).

### Changed
- **Enforcer offer-menu breadth `ENFORCER_TOP_K` default 5 → 8** ([ADR-0017](docs/adr/0017-enforcer-gate-thresholds-v2-widen-offer-menu.md),
  supersedes ADR-0009). A fired offer may now list up to 8 candidates (those clearing `ITEM_FLOOR`).
  Trades more visibility for more push-noise — env-overridable, revert default 5.
- **`search_skills` deployed `SKILL_TOP_K=10`** (`.mcp.json`, was default 6) — a 488-skill catalogue with
  near-synonym clusters needs a wider pull window; the precise skill often ranks 7+.
- **SKILL-FIRST doctrine** (`hooks/doctrine/skill-first.md`) — instruct querying by intent + domain terms
  with 2–3 phrasings via `extra_queries`, not the raw user sentence.

## [0.12.1] — 2026-07-05

Two correctness fixes from a grounded review of the enforcer + ledger, each landed
test-first (failing selftest → fix → green) and independently reviewed.

### Fixed
- **Keep-off suppression can no longer be bypassed by a deterministic route**
  (`hooks/scripts/enforcer.py`, ADR-0011). `_deterministic_hits` now takes the keep-off set
  and skips any route whose skill is keep-off'd, so a chronic never-take skill can't resurface
  at score 1.0 (gate-bypassing) when an operator co-configures a matching route. Both features
  are opt-in/off by default, so this closes a latent interaction, not a live regression. New
  combined selftest case (6b) guards it.
- **Ledger offer→turn join no longer misattributes offers on duplicate prompt-prefixes**
  (`scripts/analyze.py`). The join keyed on `(sid, prompt[:120])` with a plain dict, so two
  turns in one session sharing a 120-char prefix (e.g. a retried "continue") collapsed both
  offers onto the last turn — silently corrupting `hit@k`, offered-turn conversion, and
  per-skill offer→take. The segmentation loop is now a `_segment_windows()` function pairing
  each offer to its own turn in arrival order (`defaultdict(deque)` + `popleft`). New
  dup-prefix selftest case guards it.

## [0.12.0] — 2026-07-04

Usefulness-rate upgrades — surface the verdict the enforcer already computes, and get
each skill's BODY-level "when to use" signal into retrieval. Implements the Opus-validated
proposal `plans/reports/proposal-260704-0244-…`. **Operator directive: everything ships
DEFAULT-ON**, each behind an ON-default env kill-switch (rationale + the ADR-0009 risk this
overrides are recorded in `plans/260704-0415-usefulness-rate-upgrades/decisions-audit-log.md`).

### Added
- **AUTHORIZED-SKIP enforcer tier** (`hooks/scripts/enforcer.py`, ADR-0015). The two silent
  verdict legs (getaway `top<floor`, intent_skip conversational) now inject a one-line
  `SKILL-CHECK:` authorization instead of nothing, so the agent stops re-running
  `search_skills` to re-derive a verdict the hook already made. The getaway line keeps the
  burden of proof on SKIP (escalate real/ambiguous work to `find-skills`; `get_skill` nudge).
  Env `ENFORCER_AUTHORIZED_SKIP` (default ON). Fail-silent, additive.
- **Library doctrine** (`hooks/doctrine/skill-first.md`, ADR-0015). Skip = reasoning-based
  intent classification with asymmetric cost; burden of proof on SKIP; ambiguous/no-fit
  escalates to `find-skills`, never a self-declared skip.
- **Body-derived trigger points** (`vendor/skill-search/…`, ADR-0016). Each skill body's
  labeled decision sections (`## When to Use`, `Triggers:`, `Use when:`) are mined for short
  phrases and folded into the existing MAX-pool trigger layer (previously description-only) —
  separate points, deduped, capped COMBINED at `_TRIG_MAX`. Env `SKILL_BODY_TRIGGERS`
  (default ON). Live reindex added +1339 points (2231→3570). Recorded in `VENDORED.md`.

### Changed
- **skill-usage audit** (`skills/skill-usage-audit/…`) now recognises the `SKILL-CHECK:`
  marker: a hook-authorized skip is tallied as `authorized_skip`, excluded from
  false-SKIPPING, keeping the doctrine's hardest-rule metric honest.

## [0.11.1] — 2026-07-01

Staleness self-guards — make two latent staleness vectors impossible to miss, so freshness
never depends on someone remembering to run a command.

### Added
- **doctor `Engine freshness` check** (`scripts/doctor.py`, ADR-0013). Content-hashes the engine
  COPIED into the stable venv against the deployed `vendor/skill-search/skill_search` source. The
  MCP launcher EXECs the engine from that venv (built once by `setup.sh`, not editable), so a
  `/plugin update` ships new code to the cache but never refreshes the venv copy — the MCP could
  serve STALE engine code while `Engine venv ✓`. A mismatch now WARNs → rerun `setup.sh`. Pinned
  by `--selftest`.
- **SessionStart index self-heal** (`hooks/scripts/auto_reindex.py`, ADR-0014). A detached,
  throttled (`AUTO_REINDEX_THROTTLE_S`, default 1800s), incremental reindex fires on session start,
  so a stale index re-freshens itself — no manual reindex, no reliance on discipline. Fail-silent,
  non-blocking; guarded on engine-present + Qdrant-up.

### Changed
- **doctor** SKILL.md (→ 0.2.0): documents the `Engine freshness` row + the "search behaves like an
  old version after an update" symptom shortcut.
- **caveats §6** downgraded to "self-heals" (auto_reindex); new **§11** documents the stale-engine
  landmine + the `diff -rq` decisive test + the `setup.sh` remedy.
- **README** refreshed to `0.11.1` (badge + status), recent trajectory (`0.5.0`→`0.11.1`) and the
  compliance open-question filled in.

### Fixed
- **Docs staleness:** the ADR index was missing `0011` and `0012` (existed on disk, unlisted) —
  added, along with `0013`/`0014`.

## [0.11.0] — 2026-07-01

Gate-prompt upgrade driven by a 5-day transcript analysis: the SKILL-FIRST gate was
~93% compliant on *form* (the line-1 token) but only ~47% on *behavior*. This release
closes the dominant failure modes and adds the telemetry to keep measuring them.

### Changed
- **SKILL-FIRST doctrine rewritten** (`hooks/doctrine/skill-first.md`):
  - **Task-gated the obligation.** `SKIPPING: none` is now lawful on a genuinely no-task turn
    (harness/system notification, await-only ping, an inbound message that hands you no work)
    *without* a search. The old absolute "every reply, no exception" rule was being routed
    around — most skips classified a real task as "exempt" and skipped the required search.
  - **Named the dodges that are NOT exemptions** — self-confident domain judgment, a prior
    turn's search, "you told me to use <tool>" — and stated that a shown candidate means a
    task is present (the no-task class then does not apply). Hardened the agent-dispatch case:
    dispatching work *to* another agent is itself a task.
  - **`SEARCH:` now requires the `search_skills` call in the SAME reply.** Narrating an
    imagined or earlier search ("Search returned nothing…") is a disguised skip.
  - **Prohibited `USING: none`** — an invalid hybrid token agents were emitting; a no-skill
    outcome is `SKIPPING: none`.
  - Welded the skip-bar to the take-bar (a loosely-adaptable fit is a `USING:`, not a skip);
    replaced the unbacked "no token = no reply" line with a self-imposed-protocol framing.
- **Per-turn enforcer strings trimmed** (`hooks/scripts/enforcer.py` `MANDATE` /
  `_ranked_mandate`) toward the per-turn budget — the reasoning lives in the SessionStart
  doctrine. The candidate %-share is relabeled as RELATIVE rank, not confidence.

### Added
- **False-SKIPPING telemetry** (`skills/skill-usage-audit/scripts/audit_skill_usage.py`):
  per-turn detection of a `SKIPPING` declared with no same-turn `search_skills` call — the
  doctrine's hardest rule — plus a `--selftest`. Reproduces the independent diagnostic (~68%).
- **Substantive-compliance line** in `scripts/analyze.py` (used-or-searched vs pure dodge).

### Notes
- **`config/keep-off.json` unchanged by design.** Re-running the auto-generator over its
  post-enrichment window yields no suppressions: the v0.5.0 enrichment already resolved the
  chronic 0-take offers. Hand-editing the auto-generated map is contraindicated (ADR-0011).

## [0.10.2] — 2026-06-30

### Fixed
- **Plugin skills no longer double-prefixed (`ck:ck:…`).** `skills_discovery._namespaced_name`
  unconditionally prepended the plugin id, so a plugin whose frontmatter `name:` already self-namespaces
  (ClaudeKit ships `name: ck:plan`) was indexed as `ck:ck:plan` — 81 live skills, invisible to anything
  keying the correct `ck:<skill>` name (eval corpus, per-skill τ, search/enforcer display). Now skips the
  prefix when the name already starts with `<plugin_id>:`. A reindex applies it (drops the doubles).
- **Per-skill τ calibration now mirrors live MAX-pool.** `calibrate_thresholds.py` scored each prompt
  against a skill's single `base` vector — no longer matching live retrieval (max over base+trigger
  points). Now takes the max cosine over all of a skill's indexed points, and drops the prior `limit:50`
  fetch truncation. With the double-prefix fixed, the eval corpus resolves 14/14 skills (was 4):
  12 ok · 1 weak · 1 no-signal. Per-skill τ stays default-INERT (`ENFORCER_PER_SKILL_TAU` off) — only
  1 of the 12 ok skills clears the 0.45 floor.

## [0.10.1] — 2026-06-30

### Fixed
- **`setup.sh` no longer corrupts the multi-vector index.** It ran `enrich_index.py --reapply`
  unconditionally; on a multi-vector index that MEAN-enriches (corrupts) the base vectors on top of
  the trigger layer. Now guarded behind `SKILL_MULTIVECTOR=0`, mirroring `doctor`'s `fix_reindex`.
  This mattered because re-running `setup.sh` is REQUIRED to refresh the stable venv after the 0.10.0
  update (the venv holds a non-editable COPY of the engine — ADR-0004), so without the guard the very
  step that activates 0.10.0 would have corrupted the index.

### Changed (docs)
- `doctor` SKILL.md check-matrix: added the Enrichment overlay, Multi-vector layer, and Corpus-health
  rows (the table had drifted behind the actual checks).
- `skill-usage-audit` SKILL.md: caveat that the "cosine anti-correlated with adoption" findings were
  measured on the single-vector index; multi-vector ~doubled separation, so re-measure before reuse.

### Notes
- **Activation reality:** the stable venv at `~/.local/share/skill-concierge/venv` is a COPY, refreshed
  only by `setup.sh` — `/plugin marketplace update` + `/reload-plugins` do NOT refresh it. So 0.10.0's
  new retrieval code reaches the live MCP only after re-running `setup.sh` (now safe) + reloading.

## [0.10.0] — 2026-06-30

### Added
- **Multi-vector MAX-pool retrieval — ADR-0012 (the headline).** Each skill is now indexed as a base
  point (`name+desc+body`) PLUS one trigger point per intent phrase from its description, and scored at
  query time by its single BEST point (Qdrant `query/groups`, `group_by=name`, `group_size=1`). This
  imports the BM25-routing design's MAX-pool mechanism the project had missed (it shipped the opposite —
  a dormant MEAN-centroid overlay). Validated on a shadow A/B: **rank-1 2.2×, top-5 1.8×, separation
  2.2×, false-fire flat**. Live index 500→2312 points; groups query ~2 ms. `build_index` builds the
  trigger layer natively (reindex-safe, per-chunk upsert), with a keyword payload index on `name`.
  Gated by `SKILL_MULTIVECTOR` (default ON; `=0` + reindex reverts to one bare vector per skill).
- **`doctor` checks: Multi-vector layer + Corpus health.** The former counts trigger points (and WARNs
  if `SKILL_MULTIVECTOR` is on but the index has none — silent single-vector degradation); the latter
  surfaces the per-skill calibration `ok`/`weak`/`no-signal` fix-list from `eval/thresholds.json`.
- **Per-skill calibrated τ + deterministic route tier — wired, default-INERT.** `enforcer.py` can gate
  an `ok`-calibrated skill on its own τ (`ENFORCER_PER_SKILL_TAU`) or guarantee an exact-substring →
  skill route (`ENFORCER_DETERMINISTIC`, `config/deterministic-routes.json`). Both OFF by default and
  selftested: on the current compressed-cosine band all 5 `ok`-τ sit below the 0.45 floor, so arming τ
  today would add false offers — recalibrate against multi-vector scores first.

### Changed
- **`analyze.py` offered-turn denominator unified to `band=="offer"` — ADR-0011 Open→Resolved.**
  `_offer_conversion` now counts only actually-SHOWN menus (getaway/intent_skip excluded), matching
  `build_keep_off.py`; the shared band-filter is stamped in build_keep_off's window builder so the two
  can never diverge. The global all-turn `dodge` line is unchanged (still a labelled proxy).
- **Getaway floor kept at 0.45.** A floor sweep showed the multi-vector "flooding" was a 0.20-floor
  artifact; at 0.45 crowd-median is 11 (< bare's 34 @0.20) with 64.9% positive-clear, so no re-tune.
- The legacy MEAN enrichment overlay is superseded by the trigger layer; `doctor --fix` no longer runs
  the reapply step when `SKILL_MULTIVECTOR` is on (it would mean-corrupt base vectors).

### Notes
- **Activation:** the persistent skill-search MCP must restart/reconnect to load the new groups code —
  until then its `search_skills` returns duplicate points on the multi-vector index (the enforcer, a
  per-prompt subprocess, already uses the new code).
- Recall lever is proven; the adoption payoff (offered-turn conversion) needs a post-deployment traffic
  window to judge. Independent code-review: no blockers; tester: all selftests green.

## [0.9.0] — 2026-06-29

### Added
- **Ledger-derived offer suppression ("keep-off" map) — ADR-0011.** `scripts/build_keep_off.py`
  derives chronic never-take skills (offered ≥15, take-rate ≤5%) from a POST-ENRICHMENT clean
  window into `config/keep-off.json`; `enforcer.py` hard-drops those names from the offer menu
  (still search-reachable), fail-open. Reuses `analyze._offer_conversion` and counts only
  `band=="offer"` (actually-shown) menus. Ships INERT — on the current clean window zero skills
  qualify (the never-takers were a pre-enrichment artifact), so `keep_off: []`.
- **Runner-up-gap menu collapse (default-OFF).** `enforcer.py` can collapse the offer to the top
  skill when its raw-score gap over the runner-up ≥ `ENFORCER_DOMINANCE_RATIO` (off unless the env
  is set; %-share never concentrates). Collapse decided in `_apply_dominance` so the ledger logs the
  post-collapse menu.

### Notes
- Both features are behavior-inert on merge. Independent review: SHIP-WITH-FIXES (all applied).
  Auto-regen wiring and the `analyze.py` headline-denominator question are deferred operator
  decisions (see ADR-0011 → Open).

## [0.8.0] — 2026-06-29

### Added
- **Vietnamese support in the actionability gate's imperative-veto.** `_is_imperative` now recognizes
  Vietnamese task prompts — a Unicode+NFC tokenizer that keeps diacritics, a VN single-verb +
  two-syllable-bigram lexicon, and VN polite openers (hãy / xin / làm ơn / vui lòng). It was
  English-only, so Vietnamese commands could be wrongly suppressed by the intent gate. (commit 0b065e0)

### Changed
- **Word floor `MAX_SHORT_WORDS` 5 → 3 — ADR-0010 (supersedes ADR-0009's word floor).** Prompts of
  4–5 words now reach the language-aware veto instead of a silent getaway, so short commands (incl.
  Vietnamese) get skill offers; ≤3-word ultra-short trivia is still skipped. Score floor 0.45 unchanged.

## [0.7.1] — 2026-06-29

### Fixed
- **Docs reconciled with the 0.7.0 runtime.** README "How a request flows" now includes the
  enforcer / doctrine / actionability-gate layer (it described only the pre-0.6 ledger→retrieve→curate
  path); Status 0.4.2→0.7.0; AGENTS.md now lists four bundled skills + the in-generation hook layer
  (was "three skills" / "ledger capture").
- **Gate-knob comments de-footgunned** — `enforcer.py` GETAWAY_FLOOR / MAX_SHORT_WORDS no longer say
  "revert to 0.40 / 2" (which invited silently undoing ADR-0009); they point to the ADR.
- **ADR-0008 timeout reconciled** — note added for the 90ms→200ms relaxation (no decision reopened).
- **`build_prompt_intent.py`** documents the in-sample caveat for threshold tuning.

### Added
- **driftcheck guards the prose that drifted** — README Status is now a version mirror, and a
  `skill-list-parity` command-check asserts AGENTS.md names exactly the on-disk bundled skills.

## [0.7.0] — 2026-06-29

### Added
- **`skill-usage-audit` bundled skill — a *valid* usage-measurement arm.** The invocation
  ledger measures gate compliance (offer→take), which the operator flagged INVALID for
  skill-USAGE analysis. This skill ships the correction beside the ledger that tempts the
  misuse: it routes usage questions to the transcript SKILL-FIRST declaration trail
  (`USING`/`SEARCH`/`SKIPPING`) — the signal that captures inline skill use the ledger and
  the usage-tracker both miss — and bundles `scripts/audit_skill_usage.py` (windowed by
  ship-time, self/meta dogfood sessions flagged, builtin slashes excluded). Auto-discovered
  on install; no manifest wiring needed.

## [0.6.1] — 2026-06-29

### Changed
- **Gate thresholds re-tuned by operator order (ADR-0009), against the data-backed
  recommendation.** `MAX_SHORT_WORDS` 2→5 (pre-gate now skips ≤5-word prompts) and
  `GETAWAY_FLOOR` 0.40→0.45 (an offer needs top cosine ≥0.45). Both floors raised to cut
  perceived offer-noise. The ledger+corpus analysis argued against both: the score floor is
  anti-correlated with adoption (taken offers score lower than dodged), and the word floor
  misses the long-form noise (~93% of it is >5 words) while nicking short commands. See
  ADR-0009 for the evidence and the one-line revert (set 2 / 0.40, or
  `ENFORCER_GETAWAY_FLOOR=0.40`). Behaviour change only; both stay env-overridable.

## [0.6.0] — 2026-06-28

### Added
- **Actionability gate (the headline).** A new per-turn gate in the enforcer suppresses an offer
  when the prompt is non-imperative AND leans CONVERSATIONAL over ACTIONABLE in embedding space —
  the conversational/status/meta turns that clear the relevance floor topically but reliably get
  dodged. Prior-independent class-margin rule (mean top-K cosine to each class over a *balanced*
  `prompt_intent` corpus), tuned to ~2% false-suppression of actionable turns on a held-out
  transcript backtest and validated to fire on out-of-distribution prompts. Fail-OPEN everywhere
  (missing collection / imperative / any error -> offer). Logs a new `intent_skip` ledger band.
  Tunable via `ENFORCER_INTENT_MARGIN` / `ENFORCER_INTENT_K`.
- **`scripts/build_prompt_intent.py`** — reproducible build of the gate's grounding corpus: mines
  the transcript store for (prompt -> agent-action) pairs, labels by outcome (Edit/Write or >=3
  tools = actionable; 0 tools = conversational), balances the classes, embeds via the warm shim,
  and (re)builds the `prompt_intent` Qdrant collection. Stdlib, idempotent, fail-soft (too little
  history -> gate fails-open). Wired into `setup.sh` and `doctor.py --fix`.
- `doctor.py` — "Actionability gate" health check (warns when `prompt_intent` is missing/empty and
  the gate is silently failing-open; auto-fixable by rebuilding).

## [0.5.0] — 2026-06-28

### Added
- **Retrieval enrichment (the headline).** Each skill's indexed vector is now enriched with
  query-style trigger phrases (centroid of the stored vector + per-phrase embeddings), so the
  router discriminates the right skill far better. `scripts/build_triggers.py` derives per-skill
  prose-phrase triggers from each skill's description; `scripts/enrich_index.py` applies them via
  the engine fastembed path with an embed-parity gate (cos=1.0 vs the live index), vector-only
  updates (never payload-wiping upsert), a Qdrant snapshot before any live swap, and
  `--shadow`/`--live`/`--revert`/`--reapply` modes. Measured on the eval corpus: correct-skill
  rank-1 ~12%->30% (prose floor; utterance ceiling ~67%), clears-floor and offer quality up.
- `scripts/precision_eval.py` — full 495-way recall + offer-set crowding gate (cross-skill
  confusion matrix + cross-domain true-negatives).
- `eval/scenarios/` labeled corpus + `scripts/calibrate_thresholds.py` per-skill separation harness.
- **Reindex-safe enrichment re-apply.** `enrich_index.py --reapply` (idempotent; recomputes the
  bare base from source text so it cannot double-enrich) is wired into `doctor.py --fix`
  (reindex -> reapply) and `setup.sh`, so a reindex never silently drops the enrichment overlay.
- `doctor.py` — "Enrichment overlay" freshness check (warns when points are un-enriched after a
  reindex, auto-fixable).
- **Drift guard.** `scripts/driftcheck.py` + `driftcheck.json` verify the version triple
  (`plugin.json` <-> `marketplace.json` <-> latest CHANGELOG), that doc-referenced paths exist, and
  that `CLAUDE.md` and `AGENTS.md` name the same scratch dirs (`scripts/check_doc_parity.py`).

### Changed
- **Enforcer offer floor `GETAWAY_FLOOR` 0.20 -> 0.40**, tuned for the enriched score distribution
  (centroid enrichment shifts cosines up; at 0.20 the enriched index over-offers ~2/3 of all
  skills per query). At 0.40 the enriched index offers a live-comparable set with ~79%
  correct-skill-offered vs ~54% before enrichment.

### Fixed
- `doctor.py` duplicate-MCP false positive: the repo's own root `.mcp.json` (unexpanded
  `${CLAUDE_PLUGIN_ROOT}`, auto-loaded as a project MCP only when CWD is the source repo) was
  miscounted as a second install, and the line parser split namespaced server names on the first
  colon. Now excludes template projections and splits on the name/command separator.
- `.gitignore`: added `.handoff/`, generated `eval/` artifacts (`triggers.json`, `thresholds.json`),
  `.pytest_cache/`, `.env`.

## [0.4.2] — 2026-06-27

### Added
- `scripts/analyze.py` — `--since WHEN` / `--until WHEN` flags window the ledger by event
  time (`WHEN` = epoch seconds or local ISO `YYYY-MM-DD[ HH:MM:SS]`), so before/after
  compares (e.g. around a fix or go-live commit time) no longer need hand-splitting the
  ledger. Prints a `window` header; positional-path and no-flag invocations are unchanged;
  stays stdlib-only. Documented in `README.md`, `AGENTS.md`, and the mental-model doc.

### Fixed
- `README.md` ledger example claimed `hit@k` was "pending (needs offer events)" — stale:
  `offer` events land and hit@k computes. Updated the example line and the note.

## [0.4.1] — 2026-06-27

### Fixed
- **`search` events were never logged (0% across all ledger history).** The PostToolUse
  matcher (`hooks/hooks.json`) and the `SEARCH_TOOL` constant (`hooks/scripts/ledger.py`)
  expected the bare `mcp__skill-search__search_skills`, but the live MCP tool is
  plugin-namespaced `mcp__plugin_skill-concierge_skill-search__search_skills` — so the hook
  never fired on searches, blinding the gate's primary "SEARCH before SKIP" lever. Now matches
  by suffix (`endswith`) + a namespace-tolerant matcher regex, so a future namespace change
  can't silently break logging again.
- `analyze.py` docstring freshened: hit@k computes once `offer` events land (they do), no
  longer "pending".

## [0.4.0] — 2026-06-27

### Changed
- **EFFORT decoupled into its own standalone `effort-gate` plugin.** The EFFORT doctrine was
  promoted to a universal plugin applicable to every task, not just skill selection. Removed
  from skill-concierge: the `EFFORT — STANDING ORDER` section of `hooks/doctrine/skill-first.md`,
  the `EFFORT_TRIGGER` from `hooks/scripts/enforcer.py` (per-turn message is SKILL-FIRST only
  again), with the extraction noted in the mental-model doc as design origin. Division of labor:
  **skill-concierge governs which/whether a skill; effort-gate governs how much work.**

## [0.3.1] — 2026-06-27

### Changed
- EFFORT given co-equal per-turn presence: a shared `EFFORT_TRIGGER` re-asserted its gate every
  turn (run every step, cutting work to "save tokens" forbidden, a cut must be named and halted)
  on both the fallback and offer paths. In-generation only, no detection. (Superseded in 0.4.0,
  which extracted EFFORT entirely.)

## [0.3.0] — 2026-06-27

### Added
- **Caveman-style SKILL-FIRST doctrine gate — the other half of caveman's split.** A SessionStart
  hook (`hooks/scripts/doctrine.py`, mirrors `caveman-activate.js`) injects the rich SKILL-FIRST
  standing order, read at runtime from a single-source doctrine file (`hooks/doctrine/skill-first.md`).
  The per-turn enforcer message was reworded from soft persuasion into a cheap **gate trigger**
  (forced line-1 token; "previewed few don't fit → SEARCH the full index, never skip"). Retrieval,
  fallback, and telemetry paths untouched.

### Notes
- Governance is **in-generation only** — no Stop/PostToolUse detection gate. A post-hoc gate was
  rejected by design because it polices already-spent tokens instead of shaping disposition (the
  anti-caveman). The hard finding driving this redesign: retrieval was never the bottleneck —
  compliance is. See `docs/skill-first-enforcement-mental-model.md`.

## [0.2.1] — 2026-06-26

### Changed
- **Enforcer embed timeout 90ms → 200ms, total per-turn budget ≲150ms → ≲300ms**, and the
  embed shim is now **threaded** (`ThreadingHTTPServer`). Live dogfooding (the plugin's own
  ledger) showed ~60% of real turns were hitting `embed_timeout` → mandate-only: the
  single-threaded shim's mpnet inference, under real in-turn CPU contention (concurrent
  UserPromptSubmit hooks + overlapping sessions), slipped past 90ms even though it's ~18ms idle.
  Threading flattens concurrent embeds (8 parallel: 288ms serial → 65ms wall) and the wider
  budget recovers the semantic candidates on the common path; the hook is non-blocking additive
  context so ~250ms worst-case is imperceptible. Both knobs env-overridable
  (`ENFORCER_EMBED_TIMEOUT` float-seconds, `ENFORCER_QDRANT_TIMEOUT`). See ADR-0008.

## [0.2.0] — 2026-06-26

### Added
- **P1 fusion — semantic skill-enforcement (the headline of 0.2.0).** Retires the lexical
  per-turn enforcement hook and points it at the SAME semantic Qdrant index `skill-search` serves:
  - **Warm embed shim** — `scripts/embed_server.py` (stdlib http.server holding fastembed
    mpnet-768 in memory; `POST /embed`, `GET /health`), shipped as a Docker sidecar next to the
    Qdrant container on `127.0.0.1:6363` (`Dockerfile`, `bin/embed-shim`, `setup.sh`). Reuses the
    engine embed path; `vendor/skill-search/pyproject.toml` pins `fastembed==0.8.0` for index
    parity (cosine 1.000000 verified, EN+VN).
  - **Semantic enforcer** — `hooks/scripts/enforcer.py` (UserPromptSubmit): embed → Qdrant top-k →
    inject mandate + semantic candidates; fail-silent, additive-only, never blocks. Hard ~90ms
    client-side embed timeout → mandate-only fallback on embed/Qdrant down or slow (see ADR-0008
    for the 90ms calibration). Replaces the lexical scorer + `library.json`.
  - **Telemetry** — `scripts/analyze.py` catalogue repointed off `library.json` onto the Qdrant
    index; now reports hit@k / fallback rate / bands from new `offer` events.
  - Go-live: lexical `skill_first_nudge.py` deregistered from `~/.claude/settings.json`; this
    plugin version is the live enforcement layer.
- **Maintenance skills** — `skill-concierge:setup` and `skill-concierge:doctor`:
  - `setup` — wraps the idempotent `setup.sh` bootstrap (stable venv, Qdrant, index,
    overrides) for first-time install and post-update refresh, then verifies with doctor.
  - `doctor` — `scripts/doctor.py`, a pure-stdlib deployment-layer health check with safe
    `--fix` (start Qdrant, reindex, re-apply overrides). Delegates the retrieval diagnostic
    to the engine's own `skill-search --health` so the two never drift.
- `scripts/doctor.py` — the diagnostic engine behind the doctor skill (has a `--selftest`).
- `docs/adr/` — Architecture Decision Records (0001–0006) capturing the design rationale:
  model-invocable-only indexing, the WHICH×WHETHER fusion, embedder/Qdrant choice, the MCP
  launcher + stable venv, the overrides applier, and the compounding ledger.
- `docs/caveats.md` — operational landmines (wrong-universe eval, override-generator nuke,
  Qdrant dependency, python-picker, namespacing, reindex, version sync, logman retention).
- `vendor/skill-search/eval/README-LOCAL.md` — loud note that the vendored eval is calibrated
  to the upstream author's environment and its recall@k is not a quality bar here.
- `CHANGELOG.md`.

### Notes
- Both maintenance skills declare `name:` (matching the directory) so Claude Code registers
  them as `skill-concierge:setup` / `skill-concierge:doctor` — the registration pattern proven
  by the existing `skill-search` skill in this deployment (158/159 installed plugin skills use
  it). Descriptions are single-line because the vendored engine parses frontmatter with a regex,
  not a YAML parser, so a `>-` block scalar would leak into the indexed text.
- The ADR/caveats docs slice documents existing reality; the P1 fusion (above) is the
  behavioural change in 0.2.0 — the enforcement organ moved from the lexical scorer to the
  semantic index. See `docs/plan.md` build log, ADR-0002, and ADR-0008.

## [0.1.2] — 2026-06-26

### Fixed
- Keep the bundled router skill `skill-concierge:skill-search` always-on: added it to
  `config/keep-on.json` (32-skill keep-on policy). Without it a cache `setup.sh` rerun could
  revert the router to `name-only`.


## [0.1.1] — 2026-06-26

### Fixed
- Bundled MCP failed to connect (`-32000` / ENOENT). `.mcp.json` had pointed at a venv inside
  the plugin **cache** (wiped on every reinstall). Now `.mcp.json` points at a launcher
  (`bin/skill-search-mcp`) that execs a **stable** venv at `~/.local/share/skill-concierge/venv`,
  surviving plugin cache wipes. (See ADR-0004.)

## [0.1.0] — 2026-06-26

### Added
- Initial scaffold: plugin manifests, README, `.gitignore`.
- Vendored skill-search MCP engine (MIT · sowhan/skill-search) under `vendor/skill-search/`
  with `LICENSE` + `VENDORED.md` attribution and customization log.
- Router skill `skills/skill-search/SKILL.md`.
- Telemetry ledger: `hooks/scripts/ledger.py` + `scripts/analyze.py` (reviewed + tested).
- Reproduction layer: `.mcp.json`, `setup.sh`, `scripts/apply-overrides.py`,
  `config/keep-on.json`.
- Build plan + ops docs under `docs/`.

[Unreleased]: https://github.com/thinhkhuat/skill-concierge/compare/v0.29.0...HEAD
[0.29.0]: https://github.com/thinhkhuat/skill-concierge/compare/v0.28.1...v0.29.0
[0.4.2]: https://github.com/thinhkhuat/skill-concierge/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/thinhkhuat/skill-concierge/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/thinhkhuat/skill-concierge/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/thinhkhuat/skill-concierge/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/thinhkhuat/skill-concierge/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/thinhkhuat/skill-concierge/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/thinhkhuat/skill-concierge/releases/tag/v0.2.0
[0.1.2]: https://github.com/thinhkhuat/skill-concierge/releases/tag/v0.1.2
[0.1.1]: https://github.com/thinhkhuat/skill-concierge/releases/tag/v0.1.1
[0.1.0]: https://github.com/thinhkhuat/skill-concierge/releases/tag/v0.1.0
