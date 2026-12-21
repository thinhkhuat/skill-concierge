# Pi extension adapter (`skill-concierge@9561e19`)

Fail-open extension ([`skill-concierge.ext.ts`](skill-concierge.ext.ts)) connecting Pi agents (such as `BUTLER`) to skill-concierge hints and follow-through telemetry.

## Install

Symlink the extension from your local checkout into Pi's extensions directory, then start a fresh Pi session:

```bash
ln -sfn /abs/path/to/skill-concierge/adapters/pi/skill-concierge.ext.ts \
  ~/.pi/agent/extensions/skill-concierge.ext.ts
```

Start a fresh session (for `BUTLER` and any running Pi agent) so Pi loads the extension.

## Behavior

- **`before_agent_start`**: for `user` messages only, spawns `hooks/scripts/agy_preinvocation.py --harness pi` asynchronously (`timeoutMs: 1500`, `killGraceMs: 250`, `dedup: false`), passes `coreSkills` parsed from `~/.pi/agent/settings.json`, and returns matching off-core hints as a hidden message (`customType: "skill-concierge"`, `display: false`). Ledger `offer` rows record `q_len` and a 12-char `q_hash` only (zero raw prompt).
- **`tool_result`**: matches successful `mcp__skill_search__*` calls (including codemode-nested `skill-search` names) for `search_skills`, `consult_candidates`, `get_skill`, and `materialize_skill`. Appends `harness="pi"` rows (`ev="search"|"consult"|"get_skill"|"materialize"`) to `skill-invocation-ledger.log` with zero raw prompt, query, body, or result content.

## Environment overrides

| Variable | Default | Purpose |
|---|---|---|
| `SKILL_CONCIERGE_ROOT` | resolved from symlink target | repo checkout containing `hooks/scripts/agy_preinvocation.py` |
| `SKILL_CONCIERGE_PYTHON` | `python3` | Python interpreter used to spawn `agy_preinvocation.py` |
| `PI_AGENT_SETTINGS` | `~/.pi/agent/settings.json` | settings file providing `skills` entries treated as `coreSkills` |
| `SKILL_CONCIERGE_LOG` | `~/.claude/skill-concierge/logs` | ledger directory |
| `ENFORCER_LEDGER` | unset (enabled) | set to `0` to suppress ledger appends |

## Uninstall

Remove `~/.pi/agent/extensions/skill-concierge.ext.ts` and start a fresh Pi session.
