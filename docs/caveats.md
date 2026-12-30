# Caveats & Landmines — read before operating

The loud list. Each item is a real trap that has bitten (or is one config-slip from biting).
Symptom → cause → what to do. ADRs hold the *why*; this holds the *don't*.

> **Before reading the whole list:** run `skill-concierge:doctor` (or `python3 scripts/doctor.py`).
> It mechanically checks the deployment layer + retrieval health and auto-fixes the common
> ones (§3 index owner down, §6 reindex, the overrides applier) with `--fix`. This file is the
> human reference for what doctor can't or won't touch. (ADR-0007.)

---

## §1 — The vendored eval is calibrated to a DIFFERENT machine (do not trust its recall@k)

**Symptom:** `vendor/skill-search/eval/run_eval.py` prints recall@1/@3/@6 ≈ `0.00 / 0.08 / 0.08`.
Looks like the retriever is broken.

**Cause:** `eval/labeled_queries.jsonl` is the **upstream author's** label set. Its expected
answers target skills **not in this index** — both the author's plugins (`gsd-*`,
`superpowers:*`, `claude-mem:*`, `chrome-devtools-mcp:*`) and **built-in slash-commands**
(`loop`, `schedule`, `verify`, `run`, `code-review`, `update-config`, `keybindings-help`).
This engine **deliberately** indexes only model-invocable `SKILL.md` skills (ADR-0001), so
those labels can never be retrieved here. The number measures the wrong universe.

**Do:** Treat the vendored eval as a **harness smoke-test only** (does the pipeline run?), not
a quality bar. For a real number, **relabel** with ground truth drawn *only* from the indexed
catalogue (`get_skill` / `search_skills` to confirm membership; use **namespaced** ids — §5).
A near-zero score here is **not** evidence the embedder is weak.

> This one cost a whole analysis detour. It is the reason the ADRs and this file exist.

---

## §2 — Never run upstream `generate_overrides.py` against this deployment

**Symptom:** the curated always-on set collapses to ~2 skills; overrides appear in
`settings.local.json`.

**Cause:** `vendor/skill-search/skill_search/generate_overrides.py` targets
`~/.claude/settings.local.json` with a **2-item keep-on default**. A rerun nukes the curated
set and writes the wrong file.

**Do:** Apply overrides ONLY via `scripts/apply-overrides.py` (writes `~/.claude/settings.json`,
atomic, backs up, refuses empty keep-on — ADR-0005). Guard/avoid the upstream generator.

---

## §3 — The index owner must be up

**Symptom:** search/health errors; MCP returns nothing useful; per-turn latency spikes over budget
and `offer` events show a high `fallback: true` rate.

**Cause:** the engine needs the local index owner — one process
(`python -m skill_search.index_owner`, from the shared venv) that answers Qdrant's REST
subset on `localhost:6333` and `/embed`+`/health`+`/jev` on `:6363` (ADR-0070; supersedes
the Docker-Qdrant half of ADR-0003).

**Do:** `curl -s http://127.0.0.1:6363/health` → expect `{"status":"ok",...}`. There is no
container to check anymore: `bin/skill-search-mcp` starts the owner when `/health` doesn't
answer, the enforcer hook starts it on a refused connection, and `setup.sh` starts/restarts
it after (re)install. `skill-concierge:doctor --fix` starts a stopped owner, and also stops
and disables a revived `skill-search-qdrant`/`skill-concierge-embed-shim` container if an old
harness copy brought Docker back onto these ports. In the live fusion, an owner outage
degrades, not a crash (ADR-0002): if the owner is down, still loading, or the model fails, the
enforcer hits `ENFORCER_EMBED_TIMEOUT` (0.5 s default) and serves the Jev verdict when one arrived,
else the named-skill hits, else the bare mandate (`_fallback` in `hooks/scripts/enforcer.py`). A sustained high `fallback: true` rate in
`~/.claude/skill-concierge/logs/skill-invocation-ledger.log` signals an owner health problem. The old
embed shim (`scripts/embed_server.py`, `bin/embed-shim`) is retired, archived in v0.64.1; there is no
`skill-concierge-embed-shim` container to restart.

---

## §4 — `setup.sh` picks the first `python3.12` — which may have broken `ensurepip`

**Symptom:** `setup.sh` venv creation fails on a fresh machine.

**Cause:** the picker takes the first `python3.12` on `PATH`. On this machine
`~/.local/bin/python3.12` has a **broken `ensurepip`**; the working build used
`/opt/homebrew/bin/python3.12`.

**Do (workaround):** point the build at a known-good interpreter, or pre-create the stable
venv (`~/.claude/skill-concierge/venv`) with brew python, then rerun `setup.sh`.
**Deferred fix:** harden the picker to test `venv`+`pip` per candidate and fall through
(portability-only — the owner's machine already works).

---

## §5 — Plugin skills are NAMESPACED in the index

**Symptom:** `get_skill('worktree')` → not found, even though the skill exists.

**Cause:** plugin-bundled skills are indexed as `<plugin>:<skill>` (e.g. `ck:worktree`),
matching how Claude Code references them (`skills_discovery.py:35-52`).

**Do:** look up / label with the prefix — `get_skill('ck:worktree')`, `ck:deploy`,
`skill-concierge:skill-search`. Personal/project skills keep their bare name.

---

## §6 — `disk changed since last index — run reindex()`

**Symptom:** `--health` reports `degraded`; `search_skills` results carry a
`skills changed on disk since last index` warning.

**Cause:** skill files changed/were re-touched on disk since the last index build
(e.g. after `/reload-plugins` re-attaches skills).

**Do:** **nothing — this now self-heals.** The SessionStart `auto_reindex.py` hook
(ADR-0014) fires a detached, throttled, incremental reindex every session, so a stale index
re-freshens on its own without anyone remembering. Manual paths still exist if you want it
*now*: `skill-search --reindex` (with the `.mcp.json` env), the MCP `reindex` tool, or
`doctor --fix`. Incremental either way: unchanged skills are skipped (`embedded: 0, skipped: N`).
Throttle: `AUTO_REINDEX_THROTTLE_S` (default 1800s).

---

## §7 — Version is the update signal (keep-on drift now self-heals)

**Symptom:** a `/plugin marketplace update` does nothing.

**Cause:** downstream update keys on the version — if the manifests' versions aren't bumped
**together**, the update is a silent no-op.

**Do:** bump every manifest listed in [`AGENTS.md`](../AGENTS.md) → *Conventions* on any shippable change.

> **The old cache/source keep-on drift is gone (v0.15.0, [ADR-0025](adr/0025-autonomous-override-freshness-and-keep-on-management.md)).**
> The live allowlist no longer lives in the wipe-on-update plugin cache — it is seeded once into
> the canonical home `~/.claude/skill-concierge/keep-on.json`, and the SessionStart
> `auto_overrides.py` hook reconciles `settings.json` whenever the installed catalogue drifts, so
> a new/removed skill no longer leaks its full description until someone re-runs the applier.

---

## §8 — logman will DELETE the ledger after 90 days unless `RETENTION_DAYS=0`

**Symptom (latent):** the compounding invocation ledger loses history after 90 days.

**Cause:** the ledger (`~/.claude/skill-concierge/logs/skill-invocation-ledger.log`) is
designed to compound forever (ADR-0006), but its downstream archiver **logman** defaults to
`RETENTION_DAYS=90`, which **deletes** old archives.

**Do:** when wiring logman to this `logs/` dir, run it with **`RETENTION_DAYS=0`** (unlimited).
The ledger code itself never rotates/caps/deletes — the risk is entirely in logman's default.

---

## §9 — (folded into §3)

The warm embed port is the same index owner §3 covers; its symptom and fix now live there.

---

## §10 — (removed)

The workbench write-guard bypass this section described no longer applies: the workbench now lets
through any repo whose git remote is the owner's own. The section was also machine-specific.

---

## §11 — The MCP can serve STALE engine code after a `/plugin update` (venv ≠ cache)

**Symptom:** a plugin update + restart is done, the new version is installed, `doctor` shows
`Engine venv ✓` — yet the MCP *behaves like the old version* (a retrieval/engine fix you
shipped isn't live). `/mcp` shows skill-search connected; nothing looks broken.

**Cause:** the MCP launcher EXECs `skill-search` from the **stable venv**
(`~/.claude/skill-concierge/venv`, ADR-0004), where the engine is **COPIED into
site-packages by `setup.sh` — not an editable install.** `/plugin update` ships new code into
the version-pinned **cache** but **never touches the venv copy**. So the cache is new and the
venv engine is old; the MCP runs the old one. `Engine venv ✓` only proves the bin *exists*,
not that it's *current* — the original blind spot.

**Detect:** `doctor` now has an **`Engine freshness`** check (ADR-0013) that content-hashes the
venv's installed engine against the deployed vendored source and WARNs on a mismatch. Manual
equivalent — the decisive test:

```bash
diff -rq \
  "$CLAUDE_PLUGIN_ROOT/vendor/skill-search/skill_search" \
  "$HOME/.claude/skill-concierge/venv/lib/python3.*/site-packages/skill_search"
```

Empty output = fresh; any difference = stale.

**Do:** restart Claude Code. The launcher `bin/skill-search-mcp` re-syncs the venv engine itself in
the background when its stamp (`$VENV/.engine-plugin-version`) is older than the plugin version
(ADR-0018): the first spawn after an update still serves the previous engine, the next one the new
build. Engine-code updates therefore need no `setup.sh` rerun. Rerun **`setup.sh`** (the `skill-concierge:setup`
skill) only for a dependency change or when `doctor` still reports `Engine freshness` after a
restart. Hooks read their code straight from the cache, so they update with the plugin.

---

## §12 — bge-m3/Ollama dense-embedder migration: built, measured, then explicitly SUSPENDED by the operator — do not re-propose without new evidence

**Symptom:** someone (agent or human) proposes swapping the embedder to a dense/Ollama model
(bge-m3 or similar), assuming the idea is unexplored or was merely a technical dead end.

**Cause:** it was already fully built and measured end-to-end on `feat/bge-m3-ollama-migration`
(`a86d3d6`) — **feasible** on latency (159ms p95 warm, under the 200ms enforcer cap) but
**lateral, not a win**, on retrieval quality (mean 0.738 vs mpnet's 0.734; the targeted
cross-lingual EN→VN win never materialized), and it **weakens the getaway-suppression floor**
(measured 10/10 non-task fire on bge-m3's cosine band vs mpnet's 4/10). **The operator personally
decided to suspend/defer** the migration on that evidence — a human call, not an automated verdict
or an agent's own judgment. `main` was reverted to clean mpnet 0.13.1; nothing was ever cut over
live.

**Do:** read the full journal
(`docs/journals/journal-2026-07-06-bge-m3-migration-built-measured-lateral-archived.md`) and the
archive plan (`plans/260706-0024-bge-m3-archive-to-feat-and-revert-main/plan.md`) before
re-raising this migration. The work is **preserved, not abandoned** — deployable later via the
runbook on the feat branch — but re-proposing it needs new evidence, not a repeat of the same
measurement. A verified operator decision does not reverse on an abstract concern alone.

## §13 — The LIVE plugin code is the VERSIONED cache dir, not `marketplaces/` and not the repo

**Symptom:** you verify a deployed fix by reading
`~/.claude/plugins/cache/skill-concierge/skill-concierge/<version>/` — or worse
`~/.claude/plugins/marketplaces/skill-concierge/` — and get a wrong/absent answer.

**Cause:** there are THREE copies and only one is live. (1) the **repo working copy**
(`in-PROD/.../skill-concierge/`) is your source you edit + push; (2)
`~/.claude/plugins/marketplaces/skill-concierge/` is the **marketplace registration** checkout,
NOT what the harness runs; (3) the harness actually runs the **versioned cache** at
`~/.claude/plugins/cache/skill-concierge/skill-concierge/<version>/` (e.g. `.../0.16.1/`) — that
is the live, in-use code (its `bin/skill-search-mcp` is what `.mcp.json` launches, and the stable
venv is stamped to that version in `~/.claude/skill-concierge/venv/.engine-plugin-version`).

**Do:** to check deployed state, read the **versioned cache** dir for that version and confirm the
venv `.engine-plugin-version` stamp matches. A repo edit only reaches the cache after a push +
`/plugin marketplace update` (+ reload/restart). Note the DISCOVERY scope is the opposite nuance
(skills are indexed from `cache/**/skills/`, deliberately **not** `marketplaces/**` — see
[retrieval-engine.md](../openwiki/architecture/retrieval-engine.md) / §5); §13 is about which PLUGIN CODE runs, §5 is about
which SKILL files get indexed.

## §14 — A background reindex must receive the engine flags, or it silently reverts them (v0.16.1)

**Symptom:** you enable an engine trigger flag (`SKILL_LLM_TRIGGERS`, `TRIGGERS_MAX`) in
`.mcp.json`, reindex, confirm the index is right — and a session or two later the index is back to
the old shape (utterance points gone), with no error.

**Cause:** the query MCP is launched by Claude Code with the FULL `.mcp.json` env, but the
`auto_reindex.py` SessionStart hook runs the reindex via its own `_mcp_env()`, which historically
forwarded only `SKILL_QDRANT_URL`/`SKILL_EMBED_BACKEND`/`SKILL_EMBED_MODEL` from `.mcp.json`. So
the detached reindex rebuilt at engine DEFAULTS (`SKILL_LLM_TRIGGERS` off, `TRIGGERS_MAX` 12) and
pruned the utterance points — an index unstable by design. Fixed in **v0.16.1**: the `_mcp_env()`
whitelist now also forwards `SKILL_LLM_TRIGGERS`/`TRIGGERS_MAX`/`SKILL_TRIGGERS`/`SKILL_BODY_TRIGGERS`.

**Do:** any engine-config env that must shape the INDEX has to reach the DETACHED indexer, not just
the query MCP. Two durable layers: (a) forward it in `auto_reindex._mcp_env()` (portable, in the
plugin), and (b) put it in `~/.claude/settings.json` env → `os.environ` → `merged = dict(os.environ)`
wins over `.mcp.json` regardless of the whitelist. The machine-local `SKILL_TRIGGERS` path (the
gitignored ~733K `eval/triggers.json`) lives in settings.json env for exactly this reason —
absent elsewhere it degrades gracefully to description+body. [ADR-0026](adr/0026-llm-utterance-trigger-layer.md), CHANGELOG [0.16.1].
*Since 0.68.5:* `.mcp.json` pins `SKILL_TRIGGERS` and `SKILL_SERVER_RECORDS` as `${HOME}/…`, not one machine's
absolute path, so the forwarded value is right on every machine; every reader expands `${HOME}` (the engine,
`scripts/build_triggers.py`, doctor).

## §15 — Plugin skill `name:` fields are bare

All ten skill-concierge skills carry a bare `name:` (the directory name, for example `name: doctor`)
plus `user-invocable: true`, and `argument-hint` where they take arguments; Claude Code shows them
as `/skill-concierge:<skill>`. A self-namespaced `name: skill-concierge:<skill>` was used at one
point and is no longer in any `SKILL.md`; do not reintroduce it without testing the argument hint
live. Personal and project skills keep a bare `name:` as well.

---

## §16 — `skillOverrides` CANNOT demote a plugin skill, and the listing silently drops descriptions when over budget

**Symptom:** `apply-overrides.py` reports "in sync: N on / M name-only, no drift", yet every
plugin-bundled skill still ships its full description in the turn's skill listing — and, worse,
some skills you deliberately kept `on` render as a bare `- name` with no description at all.

**Cause — two separate mechanisms in Claude Code. Both are DOCUMENTED upstream; neither is a bug,
and neither is anything `apply-overrides.py` can fix.** Sources: the official `skills.md`
(*"Override skill visibility from settings"* and *"Skill descriptions are cut short"*) and
`settings.md`, both carried in the `working-with-claude-code` skill's `references/`; mechanism
below confirmed against the 2.1.223 binary.

**1. Plugin skills bypass overrides entirely.** Upstream states it plainly — *"Plugin skills are not
affected by `skillOverrides`. Manage those through `/plugin` instead."* The resolver returns `"on"`
for anything plugin-sourced before it ever reads the map:

```js
function $3e(e){
  if(e.type!=="prompt" || e.source==="plugin") return "on";   // ← plugin skills never consult skillOverrides
  let n = r?.[e.name] ?? (e.unqualifiedName!=null ? r?.[e.unqualifiedName] : void 0) ?? "on";
  ...
}
```

This is **not** a key-format mismatch — writing `plugin:skill`, the bare `skill`, or both changes
nothing. For personal/project skills the same line shows the lookup *does* fall back from the
qualified name to `unqualifiedName`, so those keys are forgiving; plugin skills simply never reach
that code. Measured cost on the maintainer's machine: 63 plugin skills ≈ 21,100 chars ≈ **5,280
tokens/turn** that no allowlist can touch. The only lever is `/plugin disable` on plugins whose
skills do not earn their listing cost. Note this cost is NOT inert: plugin skills are contenders in
the same budget as your curated keep-on set (mechanism 2), so a dormant plugin actively evicts
descriptions you paid to keep.

**2. Over budget, descriptions are DROPPED, not truncated.** `skillListingBudgetFraction` (default
`0.01`, this deployment `0.03`) yields `budget = contextWindow × 4 × fraction`. If the rendered
listing exceeds it, Claude Code switches to `budgetMode: "priority"`: name-only and bundled skills
are exempt, the rest are sorted by a usage score and greedily fitted, and every skill that does not
fit renders as a bare `- name`. The score is:

```js
Q4t(name) = usageCount × max(0.5 ^ (daysSinceLastUse / 7), 0.1)     // 0 if never invoked
```

read from `skillUsage` in `~/.claude.json` — Claude Code's own counter, **not** skill-concierge's
ledger and not the transcript trail. The fit is greedy *with continuation*: an expensive entry that
does not fit is skipped while cheaper, lower-priority ones still land. So a 512-char description is
structurally disadvantaged — a high-usage skill can lose its description to a never-used one that is
simply shorter.

**Consequences that bite:**
- A skill being `on` guarantees nothing. Confirm by reading the actual listing, never by trusting
  `apply-overrides.py`'s "in sync".
- Long descriptions are the failure mode. `skillListingMaxDescChars` (512 here, upstream default
  1536) caps the render, but a capped-length entry is exactly the one greedy fitting drops first.
  Keep an always-on description **well under the cap** — the goal is to be cheap, not to be maximal.
- Demoting a never-used skill helps twice: it leaves the contender pool AND frees budget for the
  ones that matter.
- Raising `skillListingBudgetFraction` ends truncation but bills the full listing every turn,
  including the plugin block you cannot demote. Trim descriptions first.

**Do:** treat the always-on set as a **budget**, not a list — upstream's own remedies, in the order
they cost least:

1. **Trim `description` + `when_to_use` at the source, key use case first.** Upstream's wording:
   *"put the key use case first, since each entry's combined text is capped … regardless of budget."*
   Cheapest fix, and the only one that shrinks the listing rather than paying more for it.
2. **Demote low-priority entries to `name-only`.** They leave the contender pool AND free budget.
3. **Raise `skillListingBudgetFraction`** (or set `SLASH_COMMAND_TOOL_CHAR_BUDGET` to a fixed char
   count). Last resort: it bills the full listing every turn, including the plugin block you cannot
   demote.

**Measure, don't infer:** `/doctor` estimates the listing's context cost and names its biggest
contributors, and the Skills row in `/context` reports the size *after* the budget is applied (so it
matches what the model actually receives). An over-budget listing also writes a warning to the debug
log, visible with `--debug`. Confirm from one of these — never from `apply-overrides.py`'s "in sync".

**Timing:** `skillOverrides` is applied **on the next turn**, not the next session. The keep-on
skill's own note ("takes effect next session") is conservative; a demotion lands almost immediately.

---

## §17 — A file timestamp is not a build identity: `setup.sh` re-copies the engine on EVERY run

**Symptom:** doctor's `Running engine` row accuses live MCP servers of executing an older engine
build, right after a routine `setup.sh` — while the engine's own `health()` reports `stale: false`
in the same minute. Two diagnostics of the same fact, disagreeing. Restarting "fixes" it, so the
alarm looks real; it is not.

**Cause:** `setup.sh` is idempotent by design and re-copies the engine into the stable venv on
every run, whether or not the bytes changed. `st_mtime` and `st_ctime` therefore advance on a
no-op re-copy. Any check that dates a process against those timestamps concludes that every
server predating the copy is running old code — including servers running the exact same bytes.
Measured 2026-08-06 while deploying v0.20.6: `server.py` md5 identical before and after the
re-copy, mtime pushed to 23:30:54, a live server started 23:28:43 → three false accusations.

**The general rule:** "did the code change?" is a question about **content**, never about
timestamps. `check_engine_freshness` was always right for the same reason — it content-hashes
two trees. The process dimension needs the same discipline, which is why each MCP server now
publishes its own build id (`~/.cache/skill-search/servers/<pid>.json`, seam
`SKILL_SERVER_RECORDS`) and doctor **looks it up** rather than inferring it. A no-op re-copy
moves no id, so it is invisible to the check by construction (v0.20.7).

**Do NOT "fix" a false alarm here by loosening the comparison** (a tolerance window, a
"recently copied" grace period). That trades a false positive for a false negative on the same
axis and leaves the real bug — the permanent false `stale: true` of §11's cousin — undetected.
Compare identities, or report N/A.

**Corollary for anything reading `health()`:** `engine_build` is emitted on **every** report
since v0.20.7, not only under drift. Key on `engine_build.index_written_by` being non-null.
Keying on the block's *presence* — which was sufficient in v0.20.6 — now flags every healthy run.

**`SKILL_SERVER_RECORDS` is pinned in `.mcp.json`, and doctor reads the pin FIRST — do not
"fix" that to an env-var-wins precedence.** It is the one seam where the reader must resolve
what the *writer* used, and the writer's environment is the one `.mcp.json` hands it. An env
export in the reader's shell would only split the two, and doctor would then find an empty
directory and report every live server as unproven, permanently. This repo has already shipped
that writer/reader split twice — `auto_reindex._mcp_env()` (v0.16.1) and `setup.sh env_run()`
(v0.20.5) — both recorded as "a seam honoured by one side and not the other".

**Related trap when reading a diagnostic twice:** doctor memoizes `skill-search --health` for
one check pass, because two checks need it and spawning the engine is its slowest step. That
memo is cleared at the top of `run_all()` and must stay cleared there. `doctor --fix` runs a
second pass whose whole purpose is to observe what the fix changed; a memo carried across that
boundary makes the re-check reprint the failure it just repaired and exit 1 on a healthy system.

---

## §18 — One drift symptom, two causes, opposite remedies — and the engine can see neither

**Symptom:** after any engine release, `health()` (or a `search_skills` reply) says the index was
built by a different engine build. The v0.20.7 text went on to assert *"a live MCP server is on a
different build … reindexing will not fix it"*. Both halves are usually false at that moment.

**Cause:** manifest drift means only that `manifest["engine"] != _ENGINE_BUILD`. Two very different
states produce it:

| State | Remedy | Why |
|---|---|---|
| A server is still live on the old build | **restart** | a reindex writes *our* build; that server keeps computing its own signature and hands the mismatch back — flip-flop |
| The manifest is left over from the previous release, no old server survives | **reindex** | it re-stamps the manifest with the running build and clears |

**Every engine upgrade lands in the second state first**, because `_ENGINE_BUILD` hashes
`server.py` + `skills_discovery.py` — so changing the engine at all changes the build id, and the
manifest written by the previous release is instantly "drift". Asserting state A is therefore wrong
on the commonest path.

**The structural point: an engine process cannot tell them apart.** It knows its own build and
nothing about other processes. So the engine states the observation and offers both remedies as
alternatives — it must not pick one. **doctor** picks, because it holds the live-server evidence
(§17's `<pid>.json` records) in the same check pass: `_drift_remedy()` resolves the state, names the
pids, and prints only the remedy that applies.

**`fix="reindex"` is returned for exactly ONE state — a fleet proven entirely on the current
build.** Drift pids, unknown pids, and absent evidence all stay `fix=None`. Auto-reindexing while an
older server is live is the v0.20.6 defect re-armed: it clears the CLI-side symptom, re-embeds every
point whose text moved under the new parser, and leaves that server exactly as broken.

**The engine must name NO remedy — not even as an option.** `_staleness_warning` rides in every
`search_skills` reply and `_health` surfaces through the `health()` tool, so both are read by the
MODEL. `reindex()` is an MCP tool that runs **inside the process whose build is in question**, and
build ids are unordered md5 hashes: a server cannot tell whether its own build is the newer or the
older one. If it is the older one, reindexing from there re-embeds with the stale parser and
re-stamps the manifest BACKWARD, fighting the session-start rebuild. So "reindexing will not fix
it" was wrong, and the obvious correction — "run `reindex()` if every server is on this build" —
is worse, because the model cannot evaluate the condition and will just call the tool. Both
emitters state the observation and route to doctor. Nothing else is safe from inside the engine.

**Do not "simplify" this back into one unconditional message.** The two rows must agree; a doctor
run that says *"3 servers publish no build id"* directly above *"a live server is on an older build,
reindex will not fix it"* is two diagnostics of one fact contradicting each other, which is the
failure this and §17 both exist to end.

**Testing lesson banked here, worth more than the fix:** the guard that was supposed to prevent a
regression in this area passed while the code was broken, because it exercised the reset *helper*
instead of the *wiring* — `run_all()` referenced a renamed function and doctor died with a
`NameError` on the first real run, selftest still green. Assertions about a pass boundary must drive
the real entry point (`run_all()`), with a probe check observing the state a check actually sees.
Verify any such guard with a negative control: break the wiring on purpose and watch it fail.

## §19 — Dual-harness: the Codex cache is indexed UNFILTERED, and Codex skill-use is invisible to the ledger

ADR-0033 indexes `~/.codex/plugins/cache/**` wholesale. Claude's cache is filtered to
installed+enabled plugins via `installed_plugins.json` + `settings.json`; Codex tracks
enablement in `config.toml` (TOML, not stdlib-parseable on the 3.10 floor), so the filter
cannot be reused without a TOML dependency. Consequence: a disabled Codex plugin or a stale
version dir CAN appear in retrieval until a later reindex prunes it. Accepted trade — a few
stale results beat a blind spot over Codex's whole skill universe. `SKILL_CODEX_ROOTS=0` +
a reindex restores Claude-only discovery if this ever bites.

Second: Codex has no `Skill` tool-call event, so the ledger's `auto` rows (skill-invocation
capture via PostToolUse) are Claude-only. Codex sessions still log `turn`/`offer` rows
(the enforcement trail works — doctrine + enforcer + search uptake), but offer→take
conversion for Codex must be read from `search_skills` calls, not `Skill` invocations.
And per the epoch rule: enabling skill-concierge in Codex is a config change — start a new
`analyze.py --since` epoch; never pool across it.

## §20 — `settings.json` `env` is a CLAUDE-ONLY environment; cross-harness env has one canonical home

The `env` block in `~/.claude/settings.json` injects variables into **Claude Code sessions and
nothing else**. Codex (and any other harness) never reads it. Three incidents on 2026-08-24, one
day, all this class:

1. **The flywheel went invisible from Codex.** `FLYWHEEL_LLM_*` lived in the settings env, so
   doctor run inside a Codex session honestly reported *"not configured"* against a fully
   configured machine, and `auto_flywheel`'s SessionStart self-heal silently no-opped in every
   Codex session while Claude sessions kept the shared utterance layer fresh.
2. **A literal that can never expand.** `CLAUDE_PLUGIN_ROOT: "$HOME/.claude"` — JSON env values
   do not shell-expand, so every Claude session carried the literal string. It masked a real
   Codex-side selftest failure (harness detection trusted the env candidate) and is the likely
   origin of a transient `'$HOME/...'` ENOENT MCP entry. **But it is NOT debris**: it is the
   deliberate hookify workaround (upstream claude-code#46915) feeding `${CLAUDE_PLUGIN_ROOT}` to
   the USER-level hooks in `~/.claude/hooks/hooks.json`, whose commands are expanded by the
   hook's own shell — two-stage expansion that works for shell-form hook commands and poisons
   anything reading `os.environ` directly. The enforcer defends itself by skipping non-absolute
   candidates (v0.26.1); the entry stays.
3. **A shell-rc export of the expanded path.** `~/.bash_profile` exported the EXPANDED absolute
   `CLAUDE_PLUGIN_ROOT` — redundant for Claude (settings supplies it) and a live inversion
   hazard for any other harness launched from a bash login shell. Commented out with a dated
   revert note.

**The rule:** env that more than one harness needs goes in `~/.config/harness-env.sh`
(mode 0600; sourced from `~/.zshenv` — every zsh: interactive, non-interactive, login, scripts —
plus `~/.bashrc` and `~/.bash_profile`). Exported values propagate to every child process, so
coverage is everything descended from a shell; the only residual is launchd/GUI processes with no
shell ancestor, which need the env in their own plist. Harness-specific env stays in that
harness's own config **by design** — exporting an absolute Claude path machine-wide is exactly
incident 3. Verified from clean `env -i` environments across six launch shapes (zsh -c/-lic,
bash -lc/-ic, bash-under-zsh, python child) on 2026-08-24.

## §21 — Triple-harness: Command Code uses mods for per-turn enforcement, not settings hooks

Command Code (`cmd`) limits its settings hook events (the exact set is in §23 item 6),
with tool matchers restricted to built-in commands (`SHELL`, `READ`, `WRITE`, `EDIT`).

Consequences:
1. **`UserPromptSubmit` does not exist in cmd settings hooks:** Attempting to wire `enforcer.py` or
   `ledger.py` under `UserPromptSubmit` in `~/.commandcode/settings.json` is a silent dead-end.
   Enforcement and prompt-turn telemetry MUST run via a Command Code **mod** (`cmd.hooks({ transformInput })`).
2. **MCP tool calls are not intercepted by settings hooks:** `PostToolUse` matchers in cmd do not fire on
   MCP tools or `activate_skill`. Tool invocation telemetry MUST run via mod event observers
   (`cmd.on('skill_loaded')`, `cmd.on('tool_completed')`).
3. **SessionStart hooks work natively:** `doctrine.py`, `auto_reindex.py`, `auto_overrides.py`,
   `auto_flywheel.py`, and `auto_promote.py` run from `~/.commandcode/settings.json` `SessionStart` hooks
   with native tool name adaptation.
4. **`${CLAUDE_PLUGIN_ROOT}` literal in `.mcp.json` is unresolvable by cmd:** Command Code does not
   expand plugin root variables in `.mcp.json`. The `adapters/commandcode/install.sh` script writes
   absolute paths to `~/.commandcode/mcp.json` and local project overrides to avoid this failure class.

## §22 — Quadruple-harness: OMP ignores Claude-format hooks.json; enforcement is an extension module (ADR-0039)

Oh My Pi (OMP) accepts the Claude plugin *package* (skills surface, `.mcp.json` with native
`${CLAUDE_PLUGIN_ROOT}` expansion, marketplace install) but **does not execute Claude-format
`hooks/hooks.json` command hooks**. Between v0.26.2 and v0.27.0 the OMP-installed plugin therefore
looked healthy (skills listed, MCP connected) while doctrine, per-turn enforcement, ledger capture,
and SessionStart self-heal were all silently dead. OMP's hook surface is TS/JS factory modules
(`pi.on(...)` events) loaded from `package.json` `omp.extensions` manifests — enforcement rides
`adapters/omp/skill-concierge.ext.ts` (`before_agent_start` is the UserPromptSubmit equivalent).

Landmines verified live 2026-08-25:

1. **`OMPCODE=1` AND `CLAUDECODE=1` are both set under OMP.** `CLAUDECODE=1` alone is NOT proof of
   Claude Code — harness detection must key on `OMPCODE` (or `SKILL_CONCIERGE_HARNESS=omp`).
   `running_harness()` in `hooks/scripts/harness.py` (which `enforcer.py`'s `_running_harness()` wraps) checks OMPCODE before path markers for exactly this reason.
2. **OMP's codex skill provider reads no plugin cache** (`pi-coding-agent src/discovery/codex.ts`
   scans only `~/.codex/skills` + `<cwd>/.codex/skills`). `codex-plugin` skills are therefore
   foreign under omp: `_foreign_scopes()` for omp is `("codex-plugin", "commandcode-personal")`.
3. **OMP auto-imports every other harness's MCP declarations.** Never declare `skill-search` in
   `~/.omp/agent/mcp.json` while the marketplace plugin is installed — two same-server entries
   launch twice. The plugin's own `.mcp.json` is the single declaration; `adapters/omp/mcp.json`
   is a manual fallback for plugin-less setups only.
4. **Extensions snapshot at session start.** Config/marketplace changes require a session restart
   (or `/reload-plugins` for skills/MCP; extension modules need the restart).
5. **Extension `tool_call` handlers are fail-closed** (a throw blocks the tool) — all telemetry
   observation lives in `tool_result`, fully try/caught. Same doctrine as the repo's hook rules,
   but enforced by OMP's runtime rather than our discipline.
6. **`omp-plugin` scope is EMPTY when every OMP plugin twins a Claude install — by design, not a
   wiring failure.** Discovery dedups by NAME (first writer wins; precedence personal → project →
   plugin → catalog; `skills_discovery.discover_skills()`), and `discover_skill_paths()` yields
   Claude hits before OMP hits. `skill-concierge:doctor`, memsearch, effort-gate etc. exist in
   both `~/.claude/plugins/cache` and `~/.omp/plugins/cache`, so ONE `plugin`-scope point survives
   and the OMP twin collapses into it. Benign: OMP's claude-plugins provider reads the Claude
   cache, so the collapsed point stays invocable under OMP (verified live — `skill-concierge:doctor`
   offered to an OMP session, 2026-08-25 smoke probe). `omp-plugin` fills only for OMP-ONLY
   plugins. Diagnosing "why is omp-plugin empty?" without this note costs a full false-bug hunt.
7. **Session start INSIDE the source repo prints a `skill-search` connect failure — expected
   noise, not a defect (verified live 2026-08-29, OMP log `omp.2026-08-29.10663.log` line 195).**
   Harnesses that read project-scope MCP (OMP confirmed; Codex same banner, user-observed)
   auto-load the root `.mcp.json` as a bare project declaration `mcp:skill-search` when CWD is
   this repo. Project scope never expands `${CLAUDE_PLUGIN_ROOT}`, so `/bin/bash
   ${CLAUDE_PLUGIN_ROOT}/bin/skill-search-mcp` exits instantly → `connection closed:
   initialize response`. The deployed plugin-namespace server (`mcp:skill-concierge:skill-search`,
   log line 198) still loads and serves every tool. The file STAYS — it is the plugin payload
   and the env SSOT (ADR-0003/0004; `auto_reindex._mcp_env()`). Claude Code suppresses the same
   project copy via `disabledMcpServers` in `~/.claude.json` (this repo + `skills-dev`).

## §23 — Command Code hardening notes (ADR-0038 parity review; ADR-0057)

Covers the Command Code parity gaps found against the ZCode reference (`adapters/zcode/`).

1. **`SessionStart` hooks run WITHOUT `SKILL_CONCIERGE_HARNESS`.** The Command Code Mod (`cmd.hooks({ transformInput })`) threads `SKILL_CONCIERGE_HARNESS=commandcode` for per-turn enforcement, but `settings.json` `SessionStart` hooks (`hooks/scripts/doctrine.py` etc.) spawn without the Mod's env — so the shared detector `hooks/scripts/harness.py` (used by `doctrine.py`, `ledger.py` and `enforcer.py`) **must** also detect Command Code via its `.commandcode/` path-marker fallback (checked before the `.claude` marker, same precedence ZCode's `ZCODE_PLUGIN_ROOT` gets). Without it, doctrine/ledger render with the Claude `@`-namespace tool name and the install looks healthy while prefix/wiring is wrong.
2. **Foreign-scope isolation must include `personal` unless the shelf is shared** (ADR-0057). Command Code reads `~/.commandcode/skills`, not `~/.claude/skills` — so `hooks/scripts/enforcer.py` `commandcode` foreign scopes include `("plugin", "codex-plugin", "codex-personal", "omp-*", "zcode-*", …)` plus `personal`, not just Claude/Codex caches. Without `personal`, Claude personal skills leak into the Command Code top-k as if invocable. The exception: when `~/.commandcode/skills` resolves to `~/.claude/skills` (a symlink, as on the reference machine), every `personal` skill IS invocable and `personal` must NOT be foreign — `_commandcode_shares_personal_shelf()` decides this per session, the same rule ZCode uses for `~/.agents/skills`.
3. **Chain-hint scope mirror must include `commandcode-*` + `omp-*`.** `hooks/scripts/enforcer.py:_visible_sidecar_names()` unions `zcode-*` scopes for chain hints; parity requires `SKILL_COMMANDCODE_ROOTS`/`SKILL_OMP_ROOTS` mirrors too — otherwise `commandcode-personal` skills never surface as hints.
4. **Session id must be threaded.** `adapters/commandcode/skill-concierge.mod.ts` captures `sessionIdOf(cmd, ctx)` (ModContext `ctx.session.leafId()` / `cmd.sessions.leafId()` / `COMMANDCODE_SESSION_ID` env) and threads `session_id` into ledger + enforcer payloads — restores `offer↔turn` join and chain-hint/ROUTE linkage that ZCode gets natively from hook payloads.
5. **Installer verify to ZCode standard.** `adapters/commandcode/install.sh` now mirrors `adapters/zcode/install.sh` §6: mod identical to this checkout's file rendered for this root, SessionStart hook presence, MCP launcher resolvable, plus `scripts/doctor.py` `Command Code integration` row.
8. **The installed mod carries its checkout path** (GitHub issue #1, [`docs/issues/issue-1.md`](issues/issue-1.md)). Command Code runs the copy in `~/.commandcode/mods/`, where `__dirname/../..` is `$HOME`, so the installer writes the checkout path into the copy's `INSTALLED_ROOT` line (`adapters/commandcode/mod_root.py`). The mod tries `SKILL_CONCIERGE_ROOT`, then that line, then its own location, and posts a `cmd.ui.notify` notice when none holds `hooks/scripts/enforcer.py`. Install verify fails, and doctor's row is FAIL, when the installed root cannot reach the hook scripts. Before this fix the mod fell back to the maintainer's checkout path, so it did nothing on every other machine, and byte-identity checks passed it.
6. **Command Code accepts exactly four hook events** — `PreToolUse`, `PostToolUse`, `Stop`, `SessionStart`. Any other key in `~/.commandcode/settings.json` (Claude's `UserPromptSubmit` or `PreCompact`, typically copied in by a cross-harness hook writer) is skipped as `unknown hook event` and shows up in the TUI as a config issue. `adapters/commandcode/install.sh` strips those two; `doctor.py` warns on any unknown event.
7. **A stray `SKILL.md` at the ROOT of a Command Code skills dir hides every skill in it.** A file at `~/.commandcode/skills/SKILL.md` (or `~/.agents/skills/SKILL.md`, the same shelf here) makes Command Code discard the whole root — observed: 0 skills listed, 647 after moving the file out. `doctor.py` warns and names the path.

## §24 — Account-synced skills are Claude-Code-only, default OFF, and `disabled_in` reflects Claude's settings even outside Claude

**Symptom (if `SKILL_SYNCED_ROOTS` is ever flipped on before every harness cache updates):** a
Codex/OMP/ZCode/Command Code/DSH/Cline session offers `anthropic-skills:<name>` as though it were
one of its own installed skills, even though only Claude Code ever loads that tree.

**Cause:** `~/.claude/skills/synced/<bucket>/<name>/SKILL.md` holds skills the user's claude.ai
account synced into Claude Code — no other harness reads that directory, ever
([ADR-0058](adr/0058-off-list-rule-exclusion-echo-row-provenance-synced-default-off.md)). A harness
cache built before this release has no concept of the `claude-synced` scope, so a stale cache
treats an indexed synced row as plain-installed instead of correctly dropping it as foreign. This
is a stale-cache problem, not a per-turn one: once every harness cache is at ≥`0.48.0`, the
`_foreign_scopes()` / `_plugin_gate_ok(name, scope)` machinery already keeps the scope Claude-only.

**Do:** leave `SKILL_SYNCED_ROOTS=0` (the ship default) until `doctor` reports every harness
integration row at ≥`0.48.0`. Flipping it on is a separate, reviewed step, not a config a session
should do on its own initiative. **To turn it back off after a flip-on**, set the flag to `0`, then
remove the points with a Qdrant filter delete on `scope=claude-synced` and drop the `claude-synced` key from `~/.claude/skill-concierge/next-skills.json` — a plain reindex with the flag at `0` only hides them from `search_skills` (the prune step skips scopes the session cannot see), while a stale harness enforcer querying Qdrant directly would still offer them.

**Second caveat, resolved by [ADR-0059](adr/0059-harness-complete-offer-isolation-echo-everywhere.md) §6:**
`disabled_in` on a search row always reflects Claude Code's merged `enabledPlugins` settings, whichever
harness asked, by design; the label always says `claude`.

## §25 — A project skill from another project never reaches the offer — and the hook cannot see `--add-dir`

**Symptom (pre-`0.49.0`):** from an unrelated cwd, a search offer listed skills that exist only in
one *other* project's `.claude/skills` — a project-scoped row's exact scope string
(`project:<dir>/.claude/skills`) was simply never a member of `FOREIGN_SCOPES`, so the foreign-scope
post-filter (§the cross-harness rule) let it through unconditionally.

**Cause:** `_foreign_scopes()` compares scope strings for an exact match against a fixed tuple —
fine for machine-wide scopes (`codex-plugin`, `omp-managed`, …), useless for a project scope that
carries a *path*. Project isolation (`ENFORCER_PROJECT_ISOLATION`, default ON,
[ADR-0059](adr/0059-harness-complete-offer-isolation-echo-everywhere.md) §1) closes this with a
second, path-aware test, `_project_row_verdict()`: a project-scoped row (`<family>:<skills dir>`)
is dropped when its project root (the recorded skills dir's grandparent, resolved only for the
comparison — never resolved first, so a symlinked `.claude/skills` still belongs to its project) is neither this session's
cwd nor an ancestor/descendant of it — nested layouts are kept, never guessed at, so the drop needs
positive knowledge the two projects are unrelated.

**The shared-kit twin rule (load-bearing):** the index keeps ONE point per skill name, and the last
project to reindex owns its scope — so a skill installed in two projects (live case: `graft`) can
get scoped to whichever project reindexed last, and a naive drop would hide it from the *other*
project's own session. The "other" verdict is therefore rescued when a same-named copy exists at
the same relative path in the session dir or any parent it walks up to: `(d / rel / bare /
"SKILL.md").exists()` for `d` in `(cwd, *cwd.parents)`. A same-project harness row takes the
verdict of *that harness's own* personal scope (OMP reads `<cwd>/.codex/skills`, Claude does not).

**The `.agents/skills` exception:** the `<project>/.agents/skills` convention root is indexed under
`zcode-project` but is actually read by ZCode, OMP, Codex, DSH and Cline — so it is foreign only
when the running harness is Claude Code, never for the harnesses that actually load it. Claude's own
`project:<cwd>` scope stays never-foreign, as before.

**Known gaps (recorded, not fixed):** `project:<cwd>` is still never-foreign under harnesses that
do not read `.claude/skills` at all — DSH, Cline, Codex. Skill dirs a Claude session adds with
`--add-dir` or `/cd` are invisible to the hook (it only ever resolves `Path.cwd()`), so their
project rows can be dropped as "other" even though the session can in fact see them. Whether
Command Code reads `<project>/.agents/skills` is unverified — the rule above keeps those rows
rather than guessing.

**Do:** leave `ENFORCER_PROJECT_ISOLATION=1` (the ship default). `=0` restores the pre-`0.49.0`
behavior byte-identically — a project row passes unless its exact scope string happens to be in
`FOREIGN_SCOPES`, which it never is. If a session using `--add-dir`/`/cd` is missing a project
skill it should see, that is the recorded gap above, not a misconfiguration to chase.

## §26 — Cline: a 3-second plugin hook limit and a hub host limit (ADR-0086, ADR-0087)

**3-second hook limit.** Cline's plugin sandbox gives each hook 3 seconds, with no environment override. The 3 seconds start when Cline sends the call, so the conversation's trip into and out of the sandbox counts too, and a hook that overruns fails the user's whole turn. The plugin therefore waits at most 2 s for the first model call. Command Code, the first rung of the Jev ladder, takes 2.0-2.5 s for the full route, past that wait, so under ADR-0086 most first calls carried the embedding preview while the ledger recorded the full menu. Since 0.64.0 ([ADR-0087](adr/0087-staged-jev-menu-and-honest-cline-offer-row.md)) each run starts two passes, both with `ENFORCER_LEDGER=defer`:

1. one full pass pinned to jevd's TypeSafe tier (`ENFORCER_JEV_TIER=typesafe`), TypeSafe's full route;
2. an embedding preview (`ENFORCER_JEV_ROUTER=0`, about 0.3 s).

The first model call carries the full menu when it is ready within the 2 s, else the preview; later calls in the run carry the full menu once it lands. The ledger's one offer row names the menu the model saw (`seen`: `full`, `preview`, or `late` when none was ready); a full row that lands after the preview was sent is `offer_late` and is not counted as an offer.

- **Live (fact):** three task turns carried the full TypeSafe menu on the first call with no Command Code call and no `offer_late`; a turn during an index-owner restart gets the embedding path by design. Numbers: [ADR-0087](adr/0087-staged-jev-menu-and-honest-cline-offer-row.md).
- **Billing consequence:** Cline's Jev calls (two per routed turn) go to TypeSafe only. Command Code, the owner's preferred provider, is never called for a Cline turn; it serves the other harnesses' full routes. The owner chose this on 2026-10-08 over keeping both providers (about 4 calls per turn) and over Command Code only. There is no Command Code fallback, so a TypeSafe outage sends the first call to the preview. With jevd down, `ENFORCER_JEV_TIER=typesafe` still finds the TypeSafe tier of `ENFORCER_JEV_BENCH` (`ts`); a route that fails after its wide pass keeps the wide menu, so the first call still carries a Jev menu, marked `stage: wide` in the telemetry (ADR-0087).
- **Retracted claim:** an early replay report said the Jev wide pass fits the 2 s wait on 96 % of turns; it timed the Jev request alone in one short window. Do not cite 96 %; the live Command Code figures are in ADR-0087.
- **Unmeasured:** TypeSafe's full-route latency across many Cline turns (3 measured); the replay behind the wide-menu order used Claude Code turns and shelf, not Cline's.
- **Epoch:** Cline offer rows before and after 0.64.0 mean different things. See `docs/epoch-watch.md`, v0.64.0.

**Hub host limit.** When the Cline CLI attaches to a running hub, here the VS Code extension's sidecar, the hub builds the session with `configExtensionCount: 0`, so no plugin runs. That sidecar also fails to start its plugin sandbox (`Cannot find module 'jiti'`). **Do:** run Cline with `CLINE_SESSION_BACKEND_MODE=local`, which makes the CLI run the session itself. Whether a standalone hub loads plugins is unverified.


## §27 — Codex skips a hook whose definition changed, silently, until you trust it again (ADR-0090)

**Symptom.** Codex turns carry no SKILL-FIRST menu and write no `offer` row, while `doctor` is green and the MCP tool
works. `ledger.py` still runs, so `turn` rows keep appearing and hide the problem. Codex has not run the enforcer since
0.59.0.

**Cause.** Codex runs a plugin hook only while its definition (command, matcher, timeout) matches the hash you trusted,
stored in `~/.codex/config.toml` under `[hooks.state]`. 0.59.0 raised the enforcer hook timeout from 5 s to 10 s
(commit `88a01c0`), which changed the hash. Codex skips the hook and says nothing. Evidence:
`plans/261010-1859-proof-of-life-and-release-hardening/_RESEARCH_ARTIFACTS/probe-codex.txt` (with a `python3` shim on
PATH Codex started `ledger.py` and never `enforcer.py`; with `--dangerously-bypass-hook-trust` the enforcer ran).

**Fix.** Open Codex and trust the skill-concierge hooks again. There is no command-line way to do it, and no installer
may do it for you.

**Guard.** `tests/test_hook_definitions_pinned.py` fails when any hook in `hooks/hooks.json` changes. Move its pin only
together with a `CHANGELOG.md` line telling Codex users to trust the hooks again. `scripts/smoke.py` fails the Codex row
when no `offer` row appears and prints this fix as its hint.

## §28 — OpenCode: a fresh server connects MCP late, and `opencode run --server` can stall (ADR-0090)

- **Fresh-server MCP race.** A freshly started `opencode serve` connects its MCP servers after the session's folder is
  first used. A model call made before skill-search reports connected has no `search_skills` tool, so the turn writes an
  `offer` row and no `search` row. `scripts/smoke.py` asks `GET /api/mcp` until skill-search is `connected`, then creates
  the session. Long-running OpenCode services are not affected the same way. After the wait, 1 smoke run in 14 still ended
  with the model reporting no `search_skills` tool; the cause is unproven. Re-run a red OpenCode row once before reading
  it as a regression.
- **`opencode run --server` stall.** It sometimes stalls before it creates a session (three stalls on 2026-10-09). The
  HTTP API (`POST /api/session`, then `POST /api/session/<id>/prompt`) did not. **Do:** drive the HTTP API in any
  script, as `_run_opencode` in `scripts/smoke.py` does. The smoke's server needs a free port: `SMOKE_OPENCODE_PORT`
  (default 4473).
- **`parent_lookup: "pending"`.** An OpenCode turn row with this field was governed before the plugin knew whether the
  session was a subagent's. When the lookup lands, the plugin logs a `parent_lookup` row with `child` true or false, and
  `scripts/analyze.py` prints `opencode M7`: the pending count and how many of those were child sessions governed as
  top level. A failed lookup settles as top level. The pending count alone is an upper bound. Waiting for the lookup inside the session hook deadlocks OpenCode (ADR-0089), so
  no wait was added.

## §29 — Command Code print mode (`cmd -p`) skips `transformInput`

`cmd -p` never calls a mod's `transformInput`, so a mod that governs only there runs no enforcer on headless turns and
logs no turn (found 2026-10-06, fixed in 0.66.0). A first fix ran the enforcer in both hooks; with IDE context or
another mod prepending text, a TUI prompt then got two turn rows and two menus. Now
`adapters/commandcode/skill-concierge.mod.ts` governs only in `transformContext`, which runs before every model call in
both modes, once per prompt (the menu is cached per message, so a tool loop runs the enforcer once). It leaves alone
Command Code's own messages (`isMeta`, `isAutomated`, `isSummary`, stop-hook, scheduled and mod sources) and image-only
prompts, and ranks on the raw typed text when IDE context is prepended. `transformInput` only logs a typed slash command
as a manual row and records the typed text. The session id is `ctx.sessionId`, then `state.sessionId`, then the
`run_start` event; `sessions.leafId()` is not a session id, it changes with every appended entry. **Do:** keep the
governing in `transformContext`. Checks: `tests/test_commandcode_mod.py`, and the smoke's Command Code row (`cmd -p`).

**Known limit.** A typed text is matched to the sent message by "ends with", newest first, and is used once. A
short typed text that never reached a model call (for example a submit that failed on credits) can be matched to a
later message that ends with the same words, and the turn is then ranked on that short text. Rare; accepted in
0.66.0 (code review NEW-6).

## §30 — The smoke must never touch live state (2026-10-10 incident)

**What happened.** On 2026-10-10 smoke runs emptied the live 🔥 badges (`proven.json`) and the external-take counts
(`external-takes.json`). Each run's empty log folder had no self-heal throttle stamps, so the session-start
`auto_promote.py` ran and rebuilt the live digests from an empty temp ledger. Recomputed from the live ledger, 28 skills
qualified for 🔥 and 2 external skills had takes; the live files said 0 and `{}`. They were restored the same evening
from the live ledger. The damaged files are backed up in `~/_ARCHIVE/skill-concierge-smoke-wipe-261010/`.
Review: `plans/reports/code-reviewer-261010-0660-review.md`.

**Fixes, at the cause.**
- `hooks/scripts/auto_promote.py` writes `proven.json` and `external-takes.json` beside the ledger it reads
  (`LOGDIR.parent`). For the default ledger that is the durable home, so nothing changes there; a run on any other
  ledger can never overwrite the live files.
- `scripts/smoke.py` seeds fresh throttle stamps (`SELF_HEAL_STAMPS`) in each run's log folder, so the session-start
  reindex, settings sync, flywheel and promotion stay idle during a smoke turn.

**Do:** a hook whose output follows `SKILL_CONCIERGE_LOG` must not write global files computed from that folder's
ledger. Any new session-start writer needs the same treatment before the smoke can run it.

**Memory hooks too.** The harnesses also run other tools' hooks. Smoke turns once landed in live mnemosyne as session
digests (`Session digest [sc-smoke-…]`). `scripts/smoke.py` gives each run its own mnemosyne store
(`MNEMOSYNE_DATA_DIR` and `MNEMOSYNE_HOME` point into the run's temp folder), but that only reaches hooks that read
the environment: Codex's memory hook pins its own database path (`hooks-dev/mnemosyne/codex-memory.py`), and Codex and
OpenCode smoke turns still landed in live memory in 0.66.0 and 0.66.1. Since 0.66.2 the smoke also sets
`MNEMOSYNE_NO_CAPTURE=1`, which the three mnemosyne capture hooks honor (`session-digest.py`, `opencode-digest.py`,
`codex-memory.py`); Codex, OpenCode and Cline smoke runs then added no row to the live store (36 before, 36 after).
The 36 smoke rows written earlier were removed on 2026-10-10 with Thinh's yes (backup:
`~/_ARCHIVE/skill-concierge-smoke-wipe-261010/mnemosyne-before-smoke-row-cleanup-261010.db`).

**Cline's folder.** Cline refuses a headless run in an untrusted folder, so its smoke folder sits under Cline's home
(`CLINE_DIR`, else `~/.cline`). A failed or interrupted run leaves `sc-smoke-cline-*` there, where no system temp
cleanup reaches it: remove it once read. A symlinked `~/.cline` would likely be refused, because the smoke resolves
the folder to its real path while Cline compares it with the unresolved home (read from Cline 3.0.77, never run);
on the M4x it is a real folder.

**Smoke prompt.** The smoke's prompt is neutral on purpose. An earlier prompt said "do not invoke any skill", which
took the enforcer's negation exit before retrieval, so a broken index still passed. PASS now needs an offer row whose
band is `offer`, `jev_skip`, `getaway` or `intent_skip`, the bands decided after the index lookup, with no outage fallback.

## §31 — A stale copy in an unsupported harness can downgrade the shared engine (2026-10-10 incident)

**What happened.** On 2026-10-10 at 22:47:46 the index owner logged `venv stamp downgraded ('0.66.1' -> '0.29.0') by
an older harness copy: keeping the running owner`, and doctor's "Owner log" row turned FAIL. The writer was a
skill-concierge v0.29.0 plugin installed on 2026-08-27 in the GitHub Copilot CLI
(`~/.copilot/installed-plugins/skill-concierge/skill-concierge`, enabled in `~/.copilot/settings.json`) and mirrored
by VS Code (`~/Library/Application Support/Code/agentPlugins/…skill-concierge-skill-concierge/`). Copilot is none of
the eight harnesses the installers and the smoke cover, so no release ever updated it. Its `bin/skill-search-mcp`
predates the launcher's downgrade check, and `setup.sh` stamps the venv without one, so either can stamp an old
version into the shared venv and reinstall the old engine. The owner's guard held: it kept serving, the stamp was back
at 0.66.1 eight seconds later, and doctor's "Engine freshness" row stayed OK. What started the old copy at 22:47 is
unproven.

**Fix.** With Thinh's yes, both copies were archived to `~/_ARCHIVE/stale-skill-concierge-0.29.0-copilot-261010/`
(with backups of Copilot's `config.json` and `settings.json`), the Copilot plugin was removed with
`copilot plugin uninstall skill-concierge`, and the owner log was backed up there and truncated.

**Do:** when doctor's "Owner log" row reports a downgrade, find the copy by its version:
`grep -l '"version": "<old>"' ~/.copilot/installed-plugins/*/*/.claude-plugin/plugin.json "$HOME/Library/Application Support/Code/agentPlugins"/*/*/.claude-plugin/plugin.json`,
then the other harness folders. Remove the copy through its harness's own command, then truncate the log.

## §32 — Quantization is not part of the embedder identity, so a precision change still drifts silently (ADR-0098)

Every point now carries a `provenance` stamp — backend, model, endpoint, dimension — and
`reindex()` re-embeds anything whose stamp disagrees with the running embedder. That closes
the *swap* case completely: change the host, the model id, the backend or the dimension and
the next ordinary reindex repairs the index with no operator action.

**It does not close the precision case, and that is the honest limit.** The 2026-11-07
drift that started all of this was the SAME model at the SAME dimension on two hosts —
`nvfp4` on this Mac, `Q8_0` on the GPU host. Vectors from those two are not interchangeable
(cosine ~0.985), yet nothing in the identity token can tell them apart, because the engine
cannot observe quantization through the interface it has: ollama reports
`quantization_level` in `/api/tags`, but a gateway can hide it, a non-ollama backend has no
equivalent, and a proxy can swap the model behind a stable URL.

**Do:** after changing the quantization, precision or format of an embedder *without*
changing its URL, model id or dimension, force the rebuild by hand —
`reindex(force=True)` (or `skill-search --rebuild`), from **every root that owns points in
the collection**. That last clause is load-bearing: a `force=True` rebuild deletes the
collection and then rewrites only what the current directory can see, so running it from one
root silently drops the points other roots contributed. Measured on this machine: rebuilding
from the plugin directory alone came up 703 points short, because the collection also carries
655 `VGP` project points and 48 `skills-dev` points.

**Verify with the stamp, not with health alone.** `health()` reports
`embedder_provenance.stale_points`, which is 0 after a successful migration — but it is also
0 when the precision changed behind an unchanged identity. To prove the stored vectors really
came from the embedder you think they did, re-embed a few points' exact text through the
running endpoint and compare: `cos = 1.000000` against the intended backend and ~0.985
against the other is the answer.

## §33 — A background reindex cannot see an env var only your shell exports (2026-11-07)

`.mcp.json` pins `SKILL_EMBED_BACKEND` and `SKILL_EMBED_MODEL`, and it cannot pin
`SKILL_OLLAMA_URL` or `SKILL_EMBED_TOKEN` — ADR-0097 requires the token to be read from the
environment, never the descriptor. Those two keys lived only in `~/.config/harness-env.sh`,
which a **SessionStart hook never sources**. `selfheal.mcp_env` is exactly `os.environ` +
`.mcp.json`, so inside `auto_reindex.py` the endpoint resolved to its `localhost:11434`
default and the token to empty.

Consequence, measured: every automatic reindex silently rebuilt catalog points against this
Mac's embedder while the query server embedded on the GPU host. 19,873
`catalog:antigravity` points carried the wrong stamp beside 26,687 correct ones, and it kept
recurring — repairing the index by hand while an auto-reindex was still running made the
distribution WORSE, not better (28,800 wrong / 17,764 right after a 19,881-point repair).

**Do:** machine-local engine settings live in `~/.claude/skill-concierge/engine-env.json`
(chmod 600, same shape as the `.mcp.json` env block). `scripts/engine_env.py` reads it, and
it outranks the descriptor: local is deployment truth, the descriptor is a shipped default.
The process environment still outranks both. `SKILL_CONCIERGE_ENGINE_ENV` relocates the
file for tests.

**Watch:** the fix must reach the INSTALLED plugin, not just the working tree. Hooks import
`engine_env` from the plugin cache, so commit, push, and re-run the adapters before believing
a repair. Editing the source and repairing the index in the same session guarantees the
repair is overwritten.

## §34 — Restarting a session is not enough to move it onto the configured embedder (ADR-0099)

Restarting Claude brings a new MCP server, but the new server inherits the PARENT process's
environment. `.mcp.json` cannot carry `SKILL_OLLAMA_URL` or `SKILL_EMBED_TOKEN` (ADR-0097
keeps the token out of the descriptor), so a session launched from a context that never
exported them starts on the engine's `http://localhost:11434` default with an empty token.

Measured 2026-11-07 across three freshly restarted sessions: two had neither variable, one
had both. All three looked healthy — retrieval worked, because the local Ollama was running
and the index is uniform on one embedder — so nothing distinguished them.

**Do:** `bin/skill-search-mcp` now loads `~/.claude/skill-concierge/engine-env.json` before
exec'ing the engine, with an explicitly exported variable still winning. To check a session
without trusting its shell, drive the launcher in an EMPTY environment and read the `health`
tool's own report:

```
env -i HOME=$HOME PATH=/usr/bin:/bin /bin/bash bin/skill-search-mcp   # then call health over stdio
```

`embedder_provenance.current` there must equal the identity the configured embedder produces.

**Watch:** the launcher only fills missing values. A stale explicit export outranks the file
by design, so a shell that already sourced an old setting can still pin the wrong endpoint.

## §35 — Hermes Agent: a connected MCP server is not a visible tool, and its shelf has no symlink

Three landmines, all measured on 2026-11-08 (ADR-0100).

1. **Registering `mcp_servers.skill-search` does not put the tools in front of the model.** On a
   profile that enumerates a surface's tools (`platform_toolsets.<surface>`), a newly registered
   server's tools stay invisible until `mcp-skill-search` is added to that list. `hermes mcp test
   skill-search` reports a clean connection with all five tools discovered **while** a real
   `hermes chat` turn answers "`mcp_skill_search_search_skills` … is not available" and burns ~44 s
   flailing. Trust the turn, not the connection test. `adapters/hermes/install.sh` extends every
   surface that already carries an `mcp-<server>` entry, and doctor's Hermes row fails when no
   surface carries it.
2. **`~/.hermes/skills` is not a symlink to `~/.claude/skills` on this machine.** `readlink` on it
   prints nothing; `~/.hermes/skills/claude-code-skills` is the symlink. So Hermes's shelf is its
   own tree with its own category directories, `personal` is foreign to Hermes, and `hermes-personal`
   carries 83 skills no other harness scope held. Re-check with `readlink ~/.hermes/skills` before
   assuming a shared shelf.
3. **Hermes discards a `post_tool_call` return, and fails `pre_tool_call` CLOSED.** The exclusion
   echo therefore rides `transform_tool_result` (which replaces the model-bound result), while the
   blocklist guard must never raise or overrun: Hermes abandons a slow `pre_tool_call` and treats
   abandonment as a BLOCK, so the guard's subprocess is bounded at 2 s and every exception returns
   "no directive".

## §36 — A harness can be installed, current, and still switched off in its own lock

Measured 2026-11-08 while adding Hermes (ADR-0100): OMP's live smoke reported "no offer row" with
the plugin installed and enabled everywhere the eye checks — `omp plugin list` showed
`skill-concierge@skill-concierge (0.77.0) (user)`, `installed_plugins.json` held the 0.77.0 cache
entry, doctor's OMP row reported only a stale catalog. The switch was
`~/.omp/plugins/omp-plugins.lock.json`:

```json
"skill-concierge": {"version": "0.76.4", "enabledFeatures": null, "enabled": false}
```

`enabled: false` there means the extension never loads, whatever the registry says. `omp plugin
enable skill-concierge` flips it (the row's `⦸` marker becomes `●`), and the next headless turn
wrote `offer`, `turn`, `get_skill` and `search` rows stamped `omp`.

The lesson generalizes: **an "installed" harness is not a "running" one.** Before reading a
harness's silent turn as a code defect, check its OWN activation lock — OMP's
`omp-plugins.lock.json`, Codex's `[hooks.state]` trusted hashes in `config.toml` (a version bump
makes them stale, and only a human approval or `--dangerously-bypass-hook-trust` gets past it),
and Hermes's `plugins.enabled`. All three are per-harness files that a fresh install rewrites.

## §37 — A running session keeps the old plugin, so a fixed self-heal needs a new stamp name (2026-11-27)

**What happens.** Updating the plugin does not move sessions that are already running: they load the new copy only
after a restart or `/reload-plugins`. Their SessionStart hooks, which also fire on compaction, resume and clear, keep
running the old scripts. Up to 0.77.0, `apply-overrides.py` deleted every `skillOverrides` entry it did not manage, so
one old session could switch the owner's disabled `anthropic-skills:*` skills back on long after the fix shipped.

**Fix, at the cause.** `hooks/scripts/auto_overrides.py` throttles on `.auto-overrides-stamp-v2`. The old name stays
available as a switch that reaches only old copies: set `~/.claude/skill-concierge/logs/.auto-overrides-stamp` to a
far-future mtime and their throttle never expires.

**Do:** keep that file in place. Delete it only once no copy older than 0.78.0 is on disk (every harness plugin cache
included) or in a running session. When a self-heal that writes shared state turns out to be destructive, rename its
stamp in the fixing release rather than relying on every session being restarted.

## §38 — A reindex deletes points only on proof that their owner is gone (2026-12-08)

**What happens.** Every session shares one index, and a reindex also prunes scopes that no session can own again: a
removed catalog and a deleted project. "I cannot find it" is not "it is gone". An ejected drive takes a project folder
with it, and often its own mount point too, which from outside looks exactly like a deleted project. A missing
`catalog-roots.json` looks exactly like a config with no catalogs. Pruning on either costs a live session its points
and, for a catalog, a re-embed of tens of thousands of points.

**The rule** (`skills_discovery.orphaned_scopes()`):

- **A project scope** (`project:<root>`, `codex-project:<root>`, …) is pruned only when `<root>` is missing **and** its
  own volume is mounted where it was. Each reindex records, for every project root it indexes, the mount point of its
  volume and that volume's identity, in `~/.cache/skill-search/project-volumes.json` (beside the manifests, so
  `SKILL_META_PATH` moves both). A missing root counts as deleted only while a volume with the recorded identity is
  mounted at the recorded mount point, checked before and after the look. A volume that is away, a mount point left
  behind as an empty folder, another disk mounted in its place, a permission error, an I/O error and a root with no
  record all keep the points.
- **A volume's identity** (`skills_discovery.volume_identity()`) is the creation time of the volume's root folder plus
  the volume's size where the OS reports a creation time (macOS, BSD, Windows), and otherwise the filesystem UUID that
  udev links under `/dev/disk/by-uuid` to the device (Linux). Both stay the same when the disk is remounted and differ
  between disks. The device number (`st_dev`) is not used: it goes to whichever disk is mounted next. Measured
  2026-12-08: two disk images mounted in turn at one mount point on macOS both got `st_dev` 16777241 and kept their own
  creation times; two Linux servers both report `st_dev` 2049 for `/` with different UUIDs.
- **A catalog scope** (`catalog:<alias>`) is pruned only when `catalog-roots.json` can be read and no longer names the
  alias. An absent, unreadable or malformed file removes nothing. This narrows one line of
  [ADR-0031](adr/0031-external-catalog-roots.md): removing a root still prunes it, removing the whole file does not.

**Limits, stated plainly.** A reindex never prunes a project in three cases, and each one errs towards keeping points.
The points were indexed before the record existed, or the record was lost with the cache, or it is an older record
that names a mount point with no identity. The volume has no identity: FAT and exFAT report no creation time on macOS
(measured: `st_birthtime` 0.0), and a Linux container has no UUID links. The volume's identity changed: its filesystem
was re-created or resized. In the other direction one case is left: two different disks whose root folders report the
same creation time and the same size are taken for one disk. A byte-for-byte clone is the usual way to get that, and a
clone still holds the project folder.

**Do:** to drop every catalog, leave `{}` in `catalog-roots.json` (`catalogs.py remove` does this for the last alias);
do not delete the file. To drop the points of a project that predates the record, run a full rebuild (`--rebuild`,
which recreates the collection and re-embeds everything); a plain reindex will not guess.
