# 0101 — SessionStart injects a short trigger; the full order is read on demand

- Status: accepted
- Date: 2026-11-27
- Deciders: Thinh
- Supersedes: none (changes what ADR-0020's hook injects, not when it injects)

## Context

The SessionStart hook injected the whole standing order from `hooks/doctrine/skill-first.md`: 4,839
characters in a Claude Code session, every session. A fleet audit of startup context
(2026-11-27) ranked it with the other SessionStart injections, and Thinh approved cutting each to a
trigger of about ten lines. The earlier design injected the full ruleset on purpose, because a
two-sentence summary drifts out of attention over a long conversation.

## Decision

`doctrine.py` injects `hooks/doctrine/skill-first-trigger.md`: the three line-1 rulings, the search
call, the three lawful skip sources with the skip-bar, and one pointer with the absolute path of the full order and the
cases that need it. `skill-first.md` is unchanged and stays the single source of the rules. The
per-turn enforcer, the blocklist guard and the exclusion echo are unchanged.

`SKILL_DOCTRINE_SHORT=0` injects the full order as before, byte for byte. A missing or empty trigger
file also falls back to the full order.

## Consequences

- Injected text drops from 4,839 to about 1,250 characters.
- The rules for off-offer picks, continuing a skill, re-ruling, and the red-flag table are no longer
  in context unless the agent reads the file. Whether agents follow them less often is UNMEASURED.
- This starts a new telemetry epoch. Watch false skips and off-offer picks in the SKILL-FIRST trail;
  if they rise after this change and nothing else moved, set `SKILL_DOCTRINE_SHORT=0`.
