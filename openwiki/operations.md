# Operations — setup, health, telemetry, config & deploy

Everything needed to install, keep healthy, measure, configure, and ship skill-concierge. The
loud landmine list is [`docs/caveats.md`](../docs/caveats.md) (canonical — read it before
operating); this page maps the tooling and flags and points into it.

## Bootstrap — `setup.sh`

[`setup.sh`](../setup.sh) is idempotent and safe to re-run; the **`skill-concierge:setup`** skill
runs the same thing and verifies it. Four numbered steps (with sub-steps):

1. **[1/4] Stable venv.** Build a venv at `~/.claude/skill-concierge/venv` (outside the
   wipe-on-reinstall plugin cache — [ADR-0004](../docs/adr/0004-bundled-mcp-launcher-stable-venv.md)),
   pip-install the vendored engine + deps, then `--force-reinstall --no-deps` the engine (the
   vendored version is a static `0.1.0`, so plain pip would see "already satisfied" and skip
   copying changed code — this is the stale-engine trap; see below). Stamps
   `$VENV/.engine-plugin-version` so the launcher can auto-resync after a `/plugin update`.
2. **[2/4] Index owner.** Start the local index owner (`python -m skill_search.index_owner`, from
   the stable venv) — no Docker, no container. It binds `127.0.0.1`/`::1` on port `6333`
   (Qdrant-compatible REST) and `6363` (`/embed`+`/health`+`/jev`); a running owner is stopped and
   restarted first so freshly-reinstalled code takes effect
   ([ADR-0070](../docs/adr/0070-local-index-owner-replaces-qdrant-and-docker-embed-shim.md)).
3. **[3/4] Index.** `skill-search --reindex` (multi-vector built by the reindex itself).
   **[3b/4]** Build the actionability-gate `prompt_intent` corpus (fail-soft).
   The keep-off map is not built here: it is consent-only
   ([ADR-0077](../docs/adr/0077-keep-off-map-is-consent-only.md)).
4. **[4/4] Overrides.** `apply-overrides.py` writes the curated always-on policy to
   `~/.claude/settings.json` (Claude Code's `skillOverrides`). In Codex this step is a harmless
   no-op — Codex doesn't use `skillOverrides`; governance works via the hooks alone.

The model and store are read from [`.mcp.json`](../.mcp.json) as the single source of truth, so
the built index can never diverge from the model the live MCP server uses.

> **`setup.sh` picks the first `python3.12` on PATH** — which on some machines has a broken
> `ensurepip`. If venv creation fails, point the build at a known-good interpreter (`SKILL_PYTHON`)
> or pre-create the stable venv, then re-run. [caveats §4](../docs/caveats.md).

## Health — `doctor.py`

[`scripts/doctor.py`](../scripts/doctor.py) (or the **`skill-concierge:doctor`** skill) is the
read-only deployment health check; a green `status: OK` is the bar to claim "done". The check
list is owned by `CHECKS` in [`scripts/doctor.py`](../scripts/doctor.py) (`check_python` returns
N/A once the venv exists) and delegates the retrieval diagnostic to `skill-search --health` (DRY):
Python, venv, **engine freshness**, running engine, MCP wiring, **the index owner** (`/health` +
`code_version` + its SQLite file's integrity/point counts, ADR-0070), owner ports (FAIL if any
container still publishes 6333/6363), owner log (FAIL on a downgrade or port-conflict line), embed
parity, engine health (stale-but-serving = WARN, not FAIL), multi-vector layer, prompt-intent
corpus, corpus health (reads `eval/thresholds.json`), **retrieval flywheel** (configured? /
reachable? / utterance coverage), trigger hygiene, overrides, blocklist, **keep-off** (report only: no
approved map / unapproved map ignored / approved map active), external catalogs, one row per harness integration, ledger dir,
duplicate-MCP, and MCP reachability. Exit 0 unless a check FAILs.

`--fix` performs only **fast, safe** repairs (`AUTO_FIXERS`): start a stopped index owner (also
stopping + disabling a revived `skill-search-qdrant`/`skill-concierge-embed-shim` container on the
owner's ports), reindex, re-apply overrides, rebuild the prompt-intent corpus, purge junk
utterances. It never builds or refreshes the keep-off map — that is consent-only
([ADR-0077](../docs/adr/0077-keep-off-map-is-consent-only.md)). It **never** rebuilds the
venv or the owner from scratch — heavy bootstrap is handed off to `setup.sh`.
[ADR-0007](../docs/adr/0007-maintenance-skills-setup-doctor.md), [ADR-0013](../docs/adr/0013-doctor-engine-freshness-check.md).

## Live proof — `smoke.py`

Doctor is a precondition; [`scripts/smoke.py`](../scripts/smoke.py) is the proof that a harness works
([ADR-0090](../docs/adr/0090-live-smoke-is-the-release-proof.md)). It runs one real headless turn per harness, each in
its own empty temp folder with its own `SKILL_CONCIERGE_LOG`, so nothing reaches the live ledger. A harness passes
only when that ledger holds an `offer` row whose band is `offer`, `jev_skip`, `getaway` or `intent_skip` with no outage fallback (retrieval ran; an early-exit band such as `negation` fails) and a `search` row (`search_skills` reached the model);
a `turn` row alone proves less and does not count. A harness whose CLI is not on PATH is NOT INSTALLED and does not block (`--strict` makes it block), but a run with such a row and no PASS fails. ZCode has no command line and is UNPROVEN.
A harness named in `--advisory` (default `$SMOKE_ADVISORY`) still reports its row but does not block the release. OpenCode runs on a fresh private `opencode serve` (`SMOKE_OPENCODE_PORT`, default
4473) driven over its HTTP API, and waits for skill-search to report connected first
([caveats §28](../docs/caveats.md)). The pass rule is `verdict()` in the script, tested by
[`tests/test_smoke.py`](../tests/test_smoke.py); this page does not repeat it.

`adapters/install-all.sh` ends with the smoke, so a release is the same command every time. The smoke spends one
model call per harness. It never touches live state: each run seeds its own throttle stamps and `auto_promote.py` writes beside the ledger it reads ([caveats §30](../docs/caveats.md)).

## Telemetry — `analyze.py`

The standing per-epoch watch items (what to monitor, triggers, env-first actions) live in
**[`docs/epoch-watch.md`](../docs/epoch-watch.md)** — the single canonical watching reference;
this section governs the measurement tooling.

[`scripts/analyze.py`](../scripts/analyze.py) is a read-only, **stdlib-only** analyzer over the
append-only ledger at `~/.claude/skill-concierge/logs/skill-invocation-ledger.log`. It reports:
**uptake** (turn used a skill), **search rate**, **dodge** (no skill + no search — the behavior
Enforce exists to kill), **substantive**, **hit@k** (used skill was in the offered set),
**fallback rate** (offers degraded to mandate-only), **offered-turn conversion/dodge** (the clean
compliance denominator — `band=="offer"` turns only), and per-skill offer→take rollups. It pairs
each enforcer `offer` back to its `turn` by `(sid, q-prefix)`, and pulls the real-skill catalogue
live from Qdrant so the real-vs-builtin split can't drift.

```bash
python3 scripts/analyze.py                 # whole ledger (see epoch warning below)
python3 scripts/analyze.py --since "2026-07-05 21:00:00"   # window from a boundary
python3 scripts/analyze.py --until "$T"    # the "before" side of a fix/go-live compare
```

`--since`/`--until` accept epoch seconds or local ISO (`YYYY-MM-DD [HH:MM:SS]`) and filter by
event time; a commit time makes a clean boundary. **Events without a timestamp are dropped in a
windowed run** — only a full-ledger run counts them.

### Reading the ledger: the epoch-scoped trap

**Never cite a ledger rate pooled across config changes.** This repo changes the very things the
ledger measures almost daily, so the ledger is a sequence of short config epochs, not one dataset.
Window every rate with `analyze.py --since "<epoch start>"`, exclude subagent and self-session
traffic, and say **"insufficient data"** rather than pool backward. The full five-step checklist
(finding the epoch start included) is in [`AGENTS.md` → Guardrails](../AGENTS.md), the canonical
copy.

An epoch-pooled or tiny-sample rate is **UNMEASURED**, never "measured". Remember the ledger measures **gate compliance only** — for real *usage* use the
**`skill-usage-audit`** skill against the transcript SKILL-FIRST trail, not this ledger
([enforcement-gate.md](architecture/enforcement-gate.md#ledger--usage-a-hard-line)). Its script
(`skills/skill-usage-audit/scripts/audit_skill_usage.py`) also takes `--harvest [PATH]` (v0.14.0,
H1, [ADR-0021](../docs/adr/0021-rationalization-harvest-loop.md)): writes the deduped, secret-
scrubbed corpus of verbatim false-skip excuses (`NO SKILL:` clauses, and `SKIPPING:` from before v0.52.0) to a gitignored sink (default
`./logs/skill-rationalizations.txt`), to feed future doctrine authoring — never counts a lawful
hook-authorized skip as a rationalization.

## The local index owner

The per-turn enforcer must embed the prompt in ≲ its budget, and the store must answer in
sub-millisecond time — one local process holds the model **and** the vectors warm in memory,
replacing both the Docker `skill-search-qdrant` container and the Docker warm embed shim with
zero config changes anywhere ([ADR-0070](../docs/adr/0070-local-index-owner-replaces-qdrant-and-docker-embed-shim.md)):

- **Server** [`vendor/skill-search/skill_search/index_owner.py`](../vendor/skill-search/skill_search/index_owner.py):
  a `ThreadingHTTPServer` holding the fastembed mpnet-768 model and every collection's vectors.
  On port `6333` it answers a Qdrant-compatible REST subset (`GET/PUT/DELETE /collections/{c}`,
  `points/scroll`, `points/query`, `points/query/groups`, …) backed by one SQLite file (default
  `~/.cache/skill-search/index.sqlite`, `SKILL_INDEX_DB`), which it alone writes (an exclusive
  `fcntl` lock). On port `6363` it answers `POST /embed {text}` → `{vector[768]}`, `GET /health`,
  and `POST /jev` (the Jev skill router's relay, ported from the retired shim — ADR-0061). It
  reuses the engine's **exact** embed function under the deployed env (a parity contract) so its
  vectors match the live index — otherwise retrieval degrades with no error. Threaded because a
  single-threaded process timed out ~60% of turns under contention when this was still a bare
  embed shim. **fastembed pinned at 0.8.0.**
- **Autostart replaces Docker's restart policy:** [`bin/skill-search-mcp`](../bin/skill-search-mcp)
  starts it when `/health` doesn't answer; the enforcer hook starts it on a refused connection
  (never on a timeout or a 503, which mean busy or loading); `setup.sh` stops and restarts it
  after (re)install. A duplicate start is harmless — the loser of the owner's file lock exits in
  milliseconds. `SKILL_OWNER_AUTOSTART=0` disables both hook-side autostarts.
- **`scripts/embed_server.py`/`bin/embed-shim`** (the old shim) are retired, archived in v0.64.1 —
  nothing starts them; their code lives on only as the historical starting point `index_owner.py`
  was grown from (`VENDORED.md`).

Verify health with `curl -s http://127.0.0.1:6363/health` — there is no container to check. A
stopped/slow owner shows up as a sustained `fallback: true` rate in the ledger's `offer` events;
`doctor --fix` starts it (and stops/disables a revived legacy container first, if one is found on
the owner's ports). See [caveats §3](../docs/caveats.md).

## The stale-engine trap (post-update)

Historically the most dangerous silent failure — **self-healing since v0.13.1, and the settled
behavior on every release since.** The v0.13.1 tags below mark where each fix
*shipped*, not the deployed version — confirm the live state with `doctor` (`Engine freshness`),
never by reading a version out of this section. The MCP
launcher ([`bin/skill-search-mcp`](../bin/skill-search-mcp)) execs `skill-search` from the **stable
venv**, where the engine is **copied** into site-packages by `setup.sh` (not an editable install).
A `/plugin update` ships new code into the version-pinned **cache** but historically **never touched
the venv copy** — so the MCP would silently serve old engine code while every surface looked green
(`Engine venv ✓` only proves the bin *exists*, not that it's *current*). This is what left
v0.13.0's query fanout dark after an update.

**v0.13.1 auto-repairs it** ([ADR-0018](../docs/adr/0018-self-healing-launcher-engine-resync.md),
which amends ADR-0013): the launcher stamps the deployed plugin version at
`$VENV/.engine-plugin-version` and, on a version mismatch at spawn, resyncs the engine into the venv
(`pip install --force-reinstall --no-deps`) before exec — an O(1) guard on the fast path, once per
update, best-effort and **fail-open** (a failed resync never blocks the MCP connect). `setup.sh`
force-reinstalls the engine for the same reason: the vendored package's static `0.1.0` version made
a plain `pip install` "already satisfied"-skip the changed copy.

- **Detect (belt-and-suspenders):** `doctor`'s **Engine freshness** check still content-hashes the
  venv engine against the deployed source and WARNs on mismatch ([ADR-0013](../docs/adr/0013-doctor-engine-freshness-check.md)).
- **Residual manual case:** a **dependency** change (not just engine code) still needs a `setup.sh`
  rerun — the launcher resync is `--no-deps`.
- Full symptom→fix background: [caveats §11](../docs/caveats.md).

## Runtime governance flags

Every flag, with its default, code owner and ADR, is indexed in [`AGENTS.md` → Runtime flags](../AGENTS.md);
each flag's full text, tuning knobs and deploy preconditions (the utterance-layer caveat for
`SKILL_LLM_TRIGGERS` and `TRIGGERS_MAX` included) are in
[`docs/runtime-flags.md`](../docs/runtime-flags.md). The one list every reindex path forwards from
`.mcp.json` is `ENGINE_ENV_KEYS` in [`scripts/engine_env.py`](../scripts/engine_env.py). Per-skill tau and the
runner-up dominance collapse were removed in v0.65.0
([ADR-0088](../docs/adr/0088-maintenance-consolidation-0650.md)); the getaway floor is always
`GETAWAY_FLOOR` ([enforcement-gate.md](architecture/enforcement-gate.md#the-authorized-skip-tier-five-legs)).

## The retrieval flywheel (v0.17.0+, ADR-0027)

The flywheel generates **natural-utterance trigger phrases** (EN+VN) for each skill offline via a
local LLM, then layers them FIRST in the MAX-pool trigger layer (ADR-0026). Without it, retrieval
relies on description + body triggers only — the graceful fallback is unchanged.

**Configuration** (all machine-local, none in the repo):

| Variable | Default | Effect |
|----------|---------|--------|
| `FLYWHEEL_LLM_ENDPOINT` | `http://localhost:4310/v1/chat/completions` | **Set all four `FLYWHEEL_LLM_*` vars in `~/.config/harness-env.sh`** (the cross-harness env file, sourced from `~/.zshenv` + bash entry files) — a `settings.json` `env` entry reaches Claude sessions only and left the flywheel invisible from Codex ([caveats §20](../docs/caveats.md)). The OpenAI-compatible chat endpoint. **This is what "configured" means:** `auto_flywheel.py` treats the presence of `FLYWHEEL_LLM_ENDPOINT` *or* `FLYWHEEL_LLM_MODEL` in the env as the signal to run at all — with neither set it silently no-ops |
| `FLYWHEEL_LLM_API_KEY` | *(unset)* | optional `Authorization: Bearer` → any OpenAI-compatible gateway (LM-Studio, Ollama `/v1`, 3rd-party) |
| `FLYWHEEL_LLM_MODEL` | `gemma-4-e4b-it-qat-optiq` | the generation model (swapped in v0.20.0 from `gemma-4-12b-it-qat-optiq`; MRR `0.231 → 0.462`) |
| `FLYWHEEL_LLM_SCHEMA_MODE` | `json_schema` | `json_schema` / `json_object` / `off` (for endpoints that don't honor strict schemas) |
| `SKILL_AUTO_FLYWHEEL` | `1` | the SessionStart `auto_flywheel` hook generates utterances for new skills when the endpoint is reachable; `=0` disables |
| `AUTO_FLYWHEEL_THROTTLE_S` | `21600` (6h) | minimum interval between auto-flywheel runs |
| `AUTO_FLYWHEEL_MAX_PER_RUN` | `25` | per-run skill cap (avoids one long GPU burn) |

**Usage:**
- **`skill-concierge:flywheel`** skill — status mode (default, read-only) shows endpoint health +
  per-skill utterance coverage; `--generate` runs the incremental generator (only new/changed
  skills call the LLM) then reindexes. A bare `--generate` covers installed skills only (the
  v0.38.0 every-scope default was reverted by ADR-0047);
  `--catalog <alias>` (v0.35.0, ADR-0043) runs ONE catalog's `<alias>:*` skills. `--workers <N>` (v0.35.0,
  default 1 = sequential) fans only the LLM network phase out over N concurrent calls; all file
  writes stay single-writer, and effective gateway load scales with N (measured 16.0 → 1.9
  s/skill at N=4).
- **`auto_flywheel`** SessionStart hook — runs the same generator detached + throttled when a
  local LLM endpoint is configured + reachable; it runs installed skills first, then each
  configured catalog via the v0.35.1 per-alias serial loop (reinstated by ADR-0047), with
  `--workers` (`AUTO_FLYWHEEL_WORKERS`, default 4).
  Every run is recorded in the global manifest
  (`~/.claude/skill-concierge/flywheel-manifest.json`, records carry an explicit `scope` since
  v0.37.0). The regeneration cache lives in the
  canonical durable home (`~/.claude/skill-concierge/.flywheel-cache.json`, v0.18.1 fix — was under
  the versioned cache dir that `/plugin update` wipes).

**v0.35.0 hardening:** `flywheel_llm.chat()` detects the gateway's HTTP-200-wrapped upstream 503
envelope (`[CommandCode error: {… "isRetryable":true}]` with `finish_reason: "stop"`), retries it
on the existing 3-attempt ladder, and raises `URLError` on exhaustion — a sustained outage fails
the skill, never the pass.

**v0.20.0 hardening:** `flywheel_llm.chat()` now raises `TruncatedCompletion` on any explicit
`finish_reason != "stop"` — a truncated completion previously surfaced as an opaque `JSONDecodeError`
that the catch-loop silently swallowed, costing that skill its triggers. See
`references/flywheel-llm-providers.md` for provider setup.

## Configuration files

| File | Purpose |
|------|---------|
| [`.mcp.json`](../.mcp.json) | registers the MCP; single source of truth for embed backend/model, the local index owner's Qdrant-compatible URL, `SKILL_TOP_K=6` |
| [`config/keep-on.json`](../config/keep-on.json) | the **shipped SEED** for the curated always-on allowlist (**31 entries** in `keep_on`); on first run it is seeded once into the canonical durable home `~/.claude/skill-concierge/keep-on.json` (survives `/plugin update`, [ADR-0025](../docs/adr/0025-autonomous-override-freshness-and-keep-on-management.md)). [`scripts/apply-overrides.py`](../scripts/apply-overrides.py) writes the policy to `~/.claude/settings.json` (atomic, backs up, refuses empty). Curate it with the `keep-on` skill / `scripts/keep-on.py`. **Do not** run the upstream `generate_overrides.py` — [caveats §2](../docs/caveats.md), [ADR-0005](../docs/adr/0005-overrides-target-and-applier.md) |
| [`config/keep-off.json`](../config/keep-off.json) | the **empty seed** for ledger-derived offer-suppression — chronic never-take skills dropped from the enforcer menu ([ADR-0011](../docs/adr/0011-ledger-derived-offer-suppression.md)); since v0.47.0 the generated map lives in `~/.claude/skill-concierge/keep-off.json` (durable home; consent-only — saved by `build_keep_off.py --apply` after Thinh's yes, honoured only with `"approved_by_user": true`, never regenerated by `doctor --fix` or `setup.sh`; harness-shaped offers excluded, keep-on members exempt — [ADR-0077](../docs/adr/0077-keep-off-map-is-consent-only.md), [ADR-0054](../docs/adr/0054-harness-message-lane-and-audit-fixes.md)) |
| `~/.claude/skill-concierge/blocklist.json` | the **user-ordered disable tier** ([ADR-0046](../docs/adr/0046-blocklist-disable-tier.md)) — flat `{"blocked": [...]}`, absent = no-op, **never seeded**. Enforced at four layers: PreToolUse(Skill) **deny** (`hooks/scripts/skill_guard.py`, the plugin-level gate), enforcer offers/hints/routes, engine search-filter + `get_skill` refusal (live-read, index-neutral), and an apply-overrides strip of blocked keep-on names. Bare entry blocks every qualified twin; qualified entry is exact-only. Manage with the `blocklist` skill / `scripts/blocklist.py`; kill-switch `SKILL_BLOCKLIST=0` |
| `~/.claude/skill-concierge/reputation.json` | the **owner's ranking** ([ADR-0083](../docs/adr/0083-owner-reputation-badges.md)) — `{"heart": [...], "star": [...]}`, exact names or patterns, never seeded. Renders ❤️/⭐ next to menu rows without moving them and pulls a ranked skill Jev placed 6th-10th (`fits` ≥ 0.5) under the five rows. Manage with the `reputation` skill / `scripts/reputation.py`; kill-switch `SKILL_REPUTATION=0` |
| `~/.claude/skill-concierge/proven.json` | the 🔥 digest ([ADR-0083](../docs/adr/0083-owner-reputation-badges.md)) — skills invoked in ≥ 5 distinct sessions in 30 days, written by `auto_promote.py` at session start (throttled); advisory, fail-open |
| [`config/deterministic-routes.json`](../config/deterministic-routes.json) | exact-route overrides — **default ON since v0.47.0** ([ADR-0054](../docs/adr/0054-harness-message-lane-and-audit-fixes.md)): a named skill leads the offer at 1.0, computed before embed; `ENFORCER_DETERMINISTIC=0` disables; seeded with the audited named-and-missed prompts |
| `triggers-curated.json` (beside `SKILL_TRIGGERS`, no env var of its own) | operator-curated trigger phrases — `{"<skill>": ["phrase", …]}` replayed from real routing misses, take the FIRST trigger slots within `TRIGGERS_MAX` ([ADR-0058](../docs/adr/0058-off-list-rule-exclusion-echo-row-provenance-synced-default-off.md)); absent file is byte-identical, a malformed one fails open with one stderr line; no doctor row (the ADR-0030 operator-owned-file precedent) |

`apply-overrides.py` uses the **same** discovery module as the index, so overrides and the
retriever never drift, and it reports any `keep_on` entry missing on the target machine (the list
is catalogue-specific). It stays fresh on its own: the SessionStart `auto_overrides.py` hook runs
`apply-overrides.py --if-changed` on catalogue drift, and `doctor` flags drift via `--check`
([ADR-0025](../docs/adr/0025-autonomous-override-freshness-and-keep-on-management.md)). Curate the
allowlist with the `keep-on` skill / `scripts/keep-on.py` (`list` / `add` / `remove`, reconciles
immediately).

The **blocklist** is the third list and the only *disable*: keep-on and keep-off curate
attention, the blocklist removes the skill from every concierge surface and denies its
invocation ([ADR-0046](../docs/adr/0046-blocklist-disable-tier.md)). It is the sole mechanism
that also covers command-files surfaced as skills (`~/.claude/commands/*.md`), which the index
deliberately excludes (ADR-0001) — only the invocation guard can catch those. Edits apply
live (read at call time; no reindex, no restart) and the list is index-neutral, so unblocking
is instant.

## Commit guardrails

Three `PreToolUse(Bash)` hooks are wired in [`.claude/settings.json`](../.claude/settings.json)
(project scope, not the plugin's `hooks/hooks.json`, whose hooks would fire in every project the
plugin is enabled in): `scripts/openwiki_parity_guard.py` (denies `git commit` on version drift or a
broken `openwiki/` link), `scripts/graph_staleness_notice.py` (warns, never blocks), and
`scripts/git_stash_guard.py` (denies state-changing `git stash`). One more denying gate sits at
plugin level, not project scope: the ADR-0046 `skill_guard.py` `PreToolUse(Skill)` blocklist guard. What each checks,
its override variable, and why one warns while the others deny are in
[`AGENTS.md` → Guardrails](../AGENTS.md), the canonical copy. None of them judges whether prose is
semantically current; that is what `/openwiki:wiki update` and `/graphify . --update` are for.

## Versioning & deploy discipline

- **Bump ALL OF `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, AND root `package.json` versions together, plus a `CHANGELOG.md` entry.** Never bump one
  alone — the downstream update keys on the version, so a mismatch is a silent no-op
  ([caveats §7](../docs/caveats.md)). `package.json` carries the OMP extension hook
  (`omp.extensions`) and is versioned in lockstep even though `driftcheck` does not regex it.
- **A repo edit does not go live by itself.** The release order is: bump the manifests →
  `python3 scripts/driftcheck.py driftcheck.json` → commit → `adapters/install-all.sh` (every harness installer,
  then doctor, then the live smoke; it installs the local commit) → push only when it ends green → restart. The
  runtime reads a version-pinned cache. Why the smoke, and why the push waits:
  [ADR-0090](../docs/adr/0090-live-smoke-is-the-release-proof.md). As of v0.13.1 the launcher
  auto-resyncs the venv engine on an engine-code change; a **dependency** change still needs a
  `setup.sh` rerun (see [the stale-engine trap](#the-stale-engine-trap-post-update)).
- **Drift guard:** `python3 scripts/driftcheck.py driftcheck.json` (exit 0 = synced) checks the
  version across all six sources (`plugin.json` ↔ `marketplace.json` ↔ `.codex-plugin/plugin.json`
  ↔ latest `CHANGELOG.md` heading ↔ `README.md` ↔ `openwiki/quickstart.md`), that every
  doc-referenced path exists, and that `AGENTS.md` / `CLAUDE.md` name the same scratch dirs. Run it
  after a version bump or after editing a fact shared across docs.
- **ADRs are immutable** — supersede with a new one, never edit an accepted record.
- **Tool state is not source:** `.ijfw/`, `ijfw/`, `.handoff/`, `logs/`, `graphify-out/` are gitignored scratch.
- **The vendored engine** must not diverge from upstream silently — log any customization in
  [`vendor/skill-search/VENDORED.md`](../vendor/skill-search/VENDORED.md).
- **Non-Claude adapters are copies, not live links — a repo change needs a reinstall to reach
  them.** Command Code's mod (`adapters/commandcode/skill-concierge.mod.ts`) is copied into
  `~/.commandcode/…` by [`adapters/commandcode/install.sh`](../adapters/commandcode/install.sh);
  a repo-side change — such as `0.49.0`'s exclusion echo reaching Command Code
  ([ADR-0059](../docs/adr/0059-harness-complete-offer-isolation-echo-everywhere.md)) — does not
  take effect there until that installer reruns (since `0.49.0`, `doctor`'s Command Code row warns
  when the installed mod differs from the repo copy, rendered with the checkout path the copy carries;
  it fails when that path no longer reaches `hooks/scripts/enforcer.py`, e.g. after the clone moved).
  The same mod can instead load as a Command Code package (`cmd mods add -g
  thinhkhuat/skill-concierge`; the packaging manifest lives in this repo's
  [`package.json`](../package.json), ADR-0092): the clone under `~/.commandcode/mods/.registry/`
  refreshes with `cmd mods update`, and doctor's Command Code row accepts either source and
  flags both loaded at once. SessionStart hooks and the MCP entry are still installer-wired. Cline's
  plugin mode loads the code plugin from the checkout through
  `~/.cline/plugins/skill-concierge.ts`, so a change takes effect at the next Cline session; the Agent
  Plugin in `~/.agents/plugins/skill-concierge/` is a generated copy that is re-synced at each Cline
  session start, and `doctor` flags drift
  ([ADR-0086](../docs/adr/0086-cline-native-plugin-and-agent-plugin.md)). Plugins do not run when the
  CLI attaches to a running hub (the VS Code extension's sidecar), so run Cline with
  `CLINE_SESSION_BACKEND_MODE=local` to make the CLI host the session itself (ADR-0086, Consequences).
  How a Cline turn gets its menu (two enforcer passes, the 2 s wait, the billing consequence) is in
  [`docs/caveats.md` §26](../docs/caveats.md) and
  [ADR-0087](../docs/adr/0087-staged-jev-menu-and-honest-cline-offer-row.md).
  OMP loads the adapter from its plugin cache, so it
  needs that cache refreshed. **DSH** loads everything through its profile patch layer:
  [`adapters/dsh/install.sh`](../adapters/dsh/install.sh) writes the skill-search MCP server, the unlazy
  stop-hook and the enforcement plugin into each profile's `cordis.patch.yml` as `- insert:` patches
  (a bare `- id:` only overrides an existing entry and is skipped), then checks each file with DSH's own
  YAML parser; `doctor`'s DSH row flags a patch file DSH cannot load. Re-run the installer after
  changing it; DSH picks the plugin up at its next start
  ([ADR-0050](../docs/adr/0050-dsh-hexa-harness-parity.md) §5, ADR-0059 §4).
- **Four installers refuse a plugin-cache copy.** Cline, Command Code, DSH and OMP (dev mode) write their own
  checkout path into the harness config, so they exit 1 when run from `*/plugins/cache/*`; the next plugin update
  deletes that copy. Run them from a clone
  ([`tests/test_installer_cache_guard.py`](../tests/test_installer_cache_guard.py)).
- **Codex skips a changed hook until you trust it again.** A hook definition change in `hooks/hooks.json` needs a
  `CHANGELOG.md` line telling Codex users to open Codex and trust the skill-concierge hooks;
  [`tests/test_hook_definitions_pinned.py`](../tests/test_hook_definitions_pinned.py) enforces that
  ([caveats §27](../docs/caveats.md)).
- **Codex and Claude Code plugin caches are also copies, refreshed only by their own installer**
  ([`adapters/codex/install.sh`](../adapters/codex/install.sh) and
  [`adapters/claude-code/install.sh`](../adapters/claude-code/install.sh)). What each does, what it
  refuses (a downgrade, a disabled Codex plugin) and which parts are unverified is explained once, in
  [`docs/repository-layout.md`](../docs/repository-layout.md) (`adapters/`) and each installer's
  header. For backup-first same-version Claude Code cache refreshes (`0700`/`0600` + `SHA256SUMS`
  under `~/_ARCHIVE/` plus same-version export fallback), run
  [`scripts/refresh_claude_cache.sh`](../scripts/refresh_claude_cache.sh) (`--apply`, then start a
  fresh session). `doctor`'s Codex and Claude Code rows warn when the cached content lags the SSOT.

## See also

- [`docs/caveats.md`](../docs/caveats.md) — the landmine list (canonical).
- [`docs/adr/README.md`](../docs/adr/README.md) — the decisions behind these choices.
- [`README.md` → Troubleshooting](../README.md) — the symptom→fix table.
