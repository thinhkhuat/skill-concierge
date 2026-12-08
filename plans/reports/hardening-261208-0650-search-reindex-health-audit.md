# Hardening audit: search, incremental reindex, dark-skill detection, health check

Date: 2026-12-08 (Asia/Saigon). Worker task `task_562fab694509`, item 227.
Branch `thinhkhuat/bristlemouth`, based on `origin/main` at `968bf48` (as expected).
Nothing is pushed. The work has not been independently reviewed; the blind validator does that.

## Outcome

Nine real defects were reproduced with a failing test and fixed at the cause. Two more areas
(symlinked skill folders, oversized queries) were audited and found correct; the symlink
behaviour is now pinned by a test. Both test suites are fully green on the final commit.

| Suite | At `968bf48` | At `18de7d5` |
|---|---|---|
| Root `tests/` | 1,808 passed, 2 failed (1,810) | 1,814 passed, 0 failed |
| Vendored `vendor/skill-search/tests/` | 326 passed, 14 failed (340) | 361 passed, 0 failed |

No existing test was weakened, skipped or edited. Three existing test files gained tests; the two
`conftest.py` files gained pins.

## Commits (local, unpushed, in order)

| SHA | Subject |
|---|---|
| `70f5f77` | fix(wiki): repair the ADR-0100 link that blocked every guarded commit |
| `5801e91` | test(engine): pin the Hermes seams so the suite never reads the machine |
| `bd310ce` | fix(engine): report an unreachable embedder in health instead of crashing |
| `f41b1f0` | fix(doctor): show the exception, not the traceback header, when health crashes |
| `fe8c597` | fix(engine): rewrite a point when any payload field drifts, not only its text |
| `64f2bea` | fix(engine): prune the points of a removed catalog and a deleted project |
| `aa01cf4` | test: keep the machine-local engine file out of the root suite |
| `51c3bc4` | fix(engine): delete removed skills before embedding, not after |
| `d34dbe4` | fix(engine): refuse a blank search query instead of ranking noise |
| `f427619` | fix(engine): carry the store's own reason on a refused request |
| `18de7d5` | test(engine): pin how discovery treats symlinked and dangling skill folders |

A later commit adds this report and one saved learning. Author on every commit is Thinh Khuat;
no commit carries any AI attribution.

Each bug is one commit holding the test and the fix together, so every commit is green. The
failing-before output for each test is quoted below.

Files changed (`968bf48..18de7d5`, 16 files, +708 −33): `CHANGELOG.md`,
`openwiki/quickstart.md`, `scripts/doctor.py`, `tests/conftest.py`,
`tests/test_doctor_health_crash.py` (new), `tests/test_engine_env.py`,
`tests/test_openwiki_links.py` (new), `vendor/skill-search/VENDORED.md`,
`vendor/skill-search/skill_search/server.py`, `vendor/skill-search/skill_search/skills_discovery.py`,
`vendor/skill-search/tests/conftest.py`, `vendor/skill-search/tests/test_discovery.py`,
`vendor/skill-search/tests/test_incremental_reindex.py` (new),
`vendor/skill-search/tests/test_provenance.py`,
`vendor/skill-search/tests/test_search_inputs.py` (new),
`vendor/skill-search/tests/test_store_errors.py` (new).

## The bugs

### 1. `skill-search --health` crashed when the embedder was unreachable (`bd310ce`, `f41b1f0`)

- **Symptom.** With the embedder down, `skill-search --health` printed a Python traceback and no
  report. Doctor then showed "Traceback (most recent call last): File …" as the reason, because
  it cut the engine's stderr to its first 200 characters.
- **Cause.** The provenance block of `_health()` called `current_embed_identity()` in its `try`
  and again in its `except`. Without a cached vector size (every command-line `--health`, which is
  how doctor asks) that call needs a live embed, so the error handler raised too.
- **Fix.** The identity is resolved once, inside the guard; when it cannot be resolved the block
  reports `current: null` plus the error and the report comes back `degraded`. Doctor now shows
  the last stderr line, where Python puts the cause.
- **Proof.** `test_provenance.py::test_health_reports_an_unreachable_embedder_instead_of_raising`
  (store up and store down) and `tests/test_doctor_health_crash.py`.

Before, from a real command-line run with store and embedder pointed at a dead port:

```
RuntimeError: vector store at http://127.0.0.1:1 is not answering
exit=1
```

After, same command:

```
fastembed degraded ["embedding backend 'fastembed' (BAAI/bge-small-en-v1.5) unavailable", "qdrant/collection unavailable at http://127.0.0.1:1 ('claude_skills') — run reindex()"]
ollama degraded ["embedding backend 'ollama' (embeddinggemma) unavailable", "qdrant/collection unavailable at http://127.0.0.1:1 ('claude_skills') — run reindex()"]
```

### 2. An incremental reindex never repaired a stale path or description (`fe8c597`)

- **Symptom.** After a plugin update, the index kept each skill's old version folder as its
  `path`, so `get_skill` fell back to walking the whole disk and the consult tool handed out dead
  paths. After a description edit, search and the per-turn menu could still show the old
  description.
- **Cause.** A point was rewritten only when its embedded text, scope or embedder changed. A base
  point's `path` is not part of the hashed text. A trigger point's hash covers only its own
  phrase, yet the point carries the skill's `description`, and search returns the description of
  whichever point ranks best.
- **Fix.** `_existing_points()` keeps a digest of each stored payload and `_point_changed`
  compares it with the desired payload. No migration: a point is rewritten only where its payload
  really differs.
- **Proof.** `test_incremental_reindex.py::test_a_moved_skill_gets_its_new_path_without_a_content_change`,
  `::test_an_edited_description_reaches_every_trigger_point`, `::test_an_unchanged_index_embeds_nothing`.

```
E  At index 0 diff: '/cache/plug/1.0.0/skills/mover/SKILL.md' != '/cache/plug/1.1.0/skills/mover/SKILL.md'
E  Extra items in the left set: 'Deploys the web app to production. Use when shipping a release'
```

Measured on the live index, read-only, before the fix: 63 plugin base points pointed at a
version folder that no longer exists (for example `pstack 0.9.132` while `0.9.178` is installed),
and 250 trigger points across 23 skills carried a description their own base point no longer had.

Cost, measured on the live index (45,546 points, two alternating runs each): reading the existing
points took 0.80 s and 1.11 s with the new code, against 0.59 s and 0.76 s before.

### 3. Points of a removed catalog and of a deleted project were never pruned (`64f2bea`)

- **Symptom.** `catalogs.py remove <alias>` prints that the alias's points "prune at the next
  reindex". They never did. Points of a project folder that was later deleted stayed too.
- **Cause.** The prune rule deletes a point only when its scope is visible to the session. That
  protects another session's project skills, but a removed alias and a deleted project are no
  longer visible to anyone, so the rule kept them forever. ADR-0031 assumed the opposite
  ("reindex prunes points whose scope is not visible").
- **Fix.** `skills_discovery.orphaned_scopes()` names the two cases any session may prune: a
  `catalog:<alias>` scope whose alias a readable config no longer names, and a `…project:<root>`
  scope whose root does not exist. `build_index` adds those scopes to the set it prunes.
- **Safety edges, each with its own test.** An alias the config still names keeps its points
  while its folder is missing. An unreadable config prunes nothing. A project root the process is
  only forbidden to read (a sandbox) is not treated as gone. Harness scopes are never orphaned.
- **Proof.** `test_incremental_reindex.py::test_points_of_a_removed_catalog_alias_are_pruned`,
  `::test_a_catalog_that_is_only_unreadable_keeps_its_points`,
  `::test_points_of_a_deleted_project_are_pruned_and_of_a_live_one_are_not`,
  `::test_a_project_root_this_process_may_not_read_is_not_called_orphaned`,
  `::test_machine_wide_scopes_are_never_orphaned`.
- **Corrected the same day, after a blind review.** "A root that does not exist" was too weak a
  test: a project on an ejected drive, and every catalog when `catalog-roots.json` is absent, also
  matched it and would have been pruned. The rule now needs proof. A project scope is pruned only
  when its root is missing from its own volume, mounted where it was; the mount point and an
  identity of the volume (root creation time plus size, or the filesystem UUID) are recorded at
  index time. An absent config removes no catalog. The rule is in `docs/caveats.md` §38.

```
E  AssertionError: assert {'gone:demo', 'stays'} == {'stays'}
E  AssertionError: assert {'proj-skill', 'stays'} == {'stays'}
```

### 4. A deleted skill stayed searchable whenever the embedder failed (`51c3bc4`)

- **Symptom.** A skill removed from disk stayed in search results until some later reindex ran to
  the end.
- **Cause.** `build_index` deleted points only after it had embedded every changed point, so one
  failed embed call ended the run before the delete. The embedder here is a remote host, and the
  live `auto-reindex.log` ends in a failed embed (the host name did not resolve) on 2026-12-08.
- **Fix.** The delete runs first; it needs no embedder.
- **Proof.** `test_incremental_reindex.py::test_a_deleted_skill_is_pruned_even_when_embedding_the_rest_fails`.

```
E  AssertionError: assert {'goner', 'keeper'} == {'keeper'}
```

### 5. A blank search query returned ranked noise (`d34dbe4`)

- **Symptom.** `search_skills("")` or a whitespace-only query returned six skills with scores.
- **Cause.** Blank strings were filtered out of `extra_queries` but the primary query was
  embedded whatever it held.
- **Fix.** Blank phrasings are dropped from the whole list; a call with none left returns an
  error and makes no embed call, as `consult_candidates` already did.
- **Proof.** `test_search_inputs.py` (5 tests).

```
E  assert ('error' in {'query': '', 'results': [{'name': 'noise', 'description': 'd', 'score': 0.41, 'origin': 'claude'}], ...
```

### 6. A refused store request hid its reason (`f427619`)

- **Symptom.** A search made after an embedder change and before the rebuild failed with
  "HTTP Error 400: Bad Request".
- **Cause.** The store client raised the HTTP status line and dropped the response body, where
  the index owner states the reason.
- **Fix.** `_Store._req` appends the body's reason to the message and re-raises the same
  exception, so code that checks the status code is unchanged.
- **Proof.** `test_store_errors.py`.

```
E  AssertionError: assert 'expected dim: 4, got 3' in 'HTTP Error 400: Bad Request'
```

### 7. The vendored suite read the operator's real Hermes plugins (`5801e91`)

- **Symptom.** 14 of 340 vendored tests failed at `968bf48` on this machine.
- **Cause.** The shared test fixture pinned every harness root except Hermes's plugin shelf and
  `config.yaml`, which discovery reads outside `SKILL_DIRS`. The existing guard only fails on a
  machine that has skills in the unpinned place.
- **Fix.** The fixture pins the six Hermes seams. A new guard records every glob pattern a
  discovery pass issues and fails on any outside the test's temp folder, on every machine.
- **Proof.** `test_discovery.py::test_discovery_globs_nothing_outside_the_tmp_root`.

```
E  Left contains one more item: '/Users/thinhkhuat/.hermes/plugins/*/skills/*/SKILL.md'
14 failed, 326 passed in 39.34s      (before)
341 passed in 30.85s                 (after this commit)
```

### 8. The root suite read the operator's real engine settings file (`aa01cf4`)

- **Symptom.** 2 of 1,810 root tests failed at `968bf48` on this machine
  (`test_engine_env.py::test_every_builder_forwards_every_engine_key` and
  `::test_unreadable_mcp_json_fails_open`).
- **Cause.** `scripts/engine_env.py` merges `~/.claude/skill-concierge/engine-env.json`. The root
  `conftest.py` never pinned that seam, so the live file's keys replaced the test's sentinels.
- **Fix.** `conftest.py` points `SKILL_CONCIERGE_ENGINE_ENV` at a path that does not exist, and a
  new test fails on any machine if the seam resolves under the home folder again.
- **Proof.** `test_engine_env.py::test_the_machine_local_engine_file_is_never_the_operators_own_under_tests`.

```
3 failed, 4 passed in 1.01s          (new guard added, before the pin)
7 passed in 0.08s                    (after)
```

### 9. A broken wiki link made the commit guard refuse every commit (`70f5f77`)

- **Symptom.** My first commit was denied: "WIKI INTEGRITY — broken links in openwiki/:
  openwiki/quickstart.md -> adr/0100-hermes-agent-nona-harness-parity.md".
- **Cause.** Commit `7973dc7` wrote the ADR-0100 link as `adr/0100-…` instead of
  `../docs/adr/0100-…`. Only the commit guard checked wiki links, and it only runs inside a
  harness that loads the hook.
- **Fix.** The link is corrected, and `tests/test_openwiki_links.py` runs the guard's own link
  check in the suite.

```
E  Left contains one more item: '  openwiki/quickstart.md -> adr/0100-hermes-agent-nona-harness-parity.md'
```

## Audited and found correct

- **Symlinked skill folders.** A link is a skill named after the link, owned by the root it sits
  in, wherever its target lives. Two links to one target are two skills. A dangling folder link,
  a dangling `SKILL.md` link, a self-linking folder and a link cycle are skipped without stopping
  the pass. Pinned by `test_discovery.py::test_symlinked_skill_folders_are_indexed_and_broken_ones_are_skipped`.
- **Oversized queries.** Queries of 2,000, 60,000 and 600,000 characters through the live search
  path returned six sensible results in 0.12 s, 0.40 s and 0.77 s. The embedder truncates.
- **Doctor with no venv and no index owner.** A read-only run in a throwaway home printed clear
  FAIL rows ("no skill-search bin at … — run ./setup.sh", "nothing answers … — the index owner is
  down") and exited 1.
- **Stale chunks when a skill shrinks.** Orphaned trigger slots were already pruned. The live
  index holds no trigger point without a base point.

## What the first reindex after deployment will do

I ran the new `build_index` against the live index with every store write and every embed
replaced by a recorder (a stray write raises). The embedder identity matched the live one
(`af259f8576f7`). The live point count was 45,546 before and after.

```
stats {'indexed': 885, 'points': 12839, 'embedded': 409, 'deleted': 119, 'skipped': 12430}
would rewrite: 409 | of which the OLD rule also rewrites: 33 | payload-only: 376
payload-only by (kind, scope head): {('trigger','personal'): 106, ('base','plugin'): 97, ('trigger','plugin'): 133, ('trigger','codex-plugin'): 21, ('base','codex-plugin'): 7, ('base','zcode-plugin'): 12}
would delete: 119 {'project:~/in-PROD/MY-WORKBENCH/Hotel-Management-System/cupid-zalo-oa-receiver/.claude/skills': 119}
```

So the first reindex re-embeds 376 extra points once and removes 119 points of one project that
no longer exists. There is no mass re-embed.

**Corrected the same day.** Under the proof rule above, those 119 points stay: they were indexed
before any volume was recorded, so a reindex cannot tell that project's deletion from an absent
drive. A second write-free dry run at 12:21, after the owner removed the `antigravity` alias from
`catalog-roots.json`, gave `deleted: 31838`, all of them `catalog:antigravity`, and `embedded: 382`;
the live count was 45,559 before and after.

## Installed copy against the repo

The installed plugin cache `~/.claude/plugins/cache/skill-concierge/skill-concierge/0.78.0` matches
`968bf48` for `hooks/`, `scripts/`, `vendor/skill-search/skill_search/`, `skills/`, `bin/`,
`adapters/`, `config/`, `.mcp.json`, `.claude-plugin/` and `setup.sh`. The engine copy in the
shared venv matches too (stamp `0.78.0`). I edited only the repo. None of these fixes is live
until a release.

## Raw test output

Before, vendored (operator shell, `968bf48`):

```
FAILED tests/test_discovery.py::test_synced_rejects_wrong_depth_unlisted_and_bad_manifest
FAILED tests/test_indexing.py::test_disk_signature_is_content_not_mtime - ass...
FAILED tests/test_indexing.py::test_end_to_end_build_search_incremental - ass...
14 failed, 326 passed in 39.34s
```

Before, root (in the repo checkout):

```
FAILED tests/test_engine_env.py::test_every_builder_forwards_every_engine_key
FAILED tests/test_engine_env.py::test_unreadable_mcp_json_fails_open - assert...
2 failed, 1808 passed in 433.72s (0:07:13)
```

After, vendored and root (`18de7d5`):

```
361 passed in 30.16s
1814 passed in 437.92s (0:07:17)
```

`python scripts/driftcheck.py driftcheck.json` ends "IN SYNC: every fact matches its source of truth."

## Honest status and limits

- **The root baseline is not perfectly clean.** I edited several files while that 7-minute run was
  in progress, which by the repo's own rule voids it. The same two tests had already failed in an
  earlier run I stopped at its first failure, before any edit, and the cause (the live
  `engine-env.json`) is established by the new guard test. A second baseline in a scratch
  checkout showed the same two failures plus 12 more that came only from a space in the scratch
  folder's path (bun resolves it as `%20`). I did not run a third.
- **`trail check` reports three conflicts with earlier learnings.** I read each. All three are
  word matches: one learning is about an offline attempt to match stored points by rebuilding
  their hashes outside the engine, and one notes that growing the stored-point tuple once broke
  test call sites. I kept the tuple readers index-based so no existing test needed an edit.
- **I did not use subagents**, as the task ordered. The bug-fix playbook I followed would have
  delegated investigation and asked for an independent correctness reviewer on the prune change;
  that review is the blind validator's.
- **Each bug is one commit (test plus fix), not a failing-test commit followed by a fix commit.**
  I chose that so every commit on `main` stays green.

## Not fixed, for Thinh to decide

1. **`catalog:antigravity` is 31,838 of the 45,546 live points (70%) and its folder is gone.**
   Source: `~/.claude/skill-concierge/catalog-roots.json` names
   `~/env-DEV/antigravity-awesome-skills/skills`, which does not exist; doctor already warns about
   it. Those points are not searchable but the index owner holds them in memory and scans them on
   every query. I kept them on purpose: the config still names the alias, so the operator's intent
   is unknown, and pruning them would mean re-embedding the whole catalogue if the folder returns.
   The choice: fix the path, or run `catalogs.py remove antigravity`. With `64f2bea` the second
   option now really prunes them at the next reindex. My pick: remove the alias if the clone is not
   coming back.
2. **Blocked skills take result slots in `search_skills`.** `server.py` cuts to the top 6 and then
   drops blocklisted rows, so a search can return fewer than 6 rows; this machine has 40 blocked
   entries. I left it because `test_consult_slots.py::test_blocks_count_rows_after_the_blocklist`
   pins the same order of operations for the consult tool, which makes it a design decision, not
   a defect I may reverse. The choice: keep it, or fetch more rows before filtering (the per-turn
   hook already does, `RETRIEVE_LIMIT = TOP_K * 5`). My pick: over-fetch in `search_skills` too.
3. **Comments say a harness flag turned off prunes that harness's points; it does not.** For
   example `skills_discovery.py:43` ("a reindex prunes the codex-* points"). A scope whose flag is
   off is invisible, so its points stay. I did not change the behaviour, because two sessions with
   different flags would delete and re-embed each other's points, and I did not edit comments I
   had no failing test for. The choice: correct the comments, or add a deliberate prune command.
   My pick: correct the comments.
4. **Two projects with a same-named project skill share one point.** A point's id is derived from
   the skill name only (`server.py` `_point_id`), so each session's reindex overwrites the other's
   point and the skill goes dark in the other project until it reindexes. I read this in the code
   and did not reproduce it with a test. Fixing it changes point ids for every project skill.
5. **The live index currently has 2 dark skills** (`memory-recall`, `pstack:no-prose`) and the
   last background reindex (06:48) failed because the embedder host name did not resolve. That is
   live state, not a code defect, and I changed nothing live.
6. **The health check's "disk changed" signal does not see a path-only change.** After `fe8c597`
   a reindex rewrites a moved skill, but `_disk_signature` (ADR-0024) hashes name and content only,
   so health reports "fresh" until the next reindex runs. It heals itself at the next session
   start, so I left ADR-0024's definition alone.

## Unresolved questions

- Should the report and the saved learning be part of what the blind validator approves, or kept
  out of `main`? I committed them locally as one separate commit so they can be dropped cleanly.
