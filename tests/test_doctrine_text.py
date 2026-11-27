"""Pins on the SKILL-FIRST doctrine body and the enforcer's injected strings.

The doctrine body is injected into every agent session; the audit script counts a
`SKILL-CHECK:` line as a lawful skip by five locked signature phrases that live ONLY in the
enforcer's leg messages. A copy of a signature inside the doctrine would miscount real dodges
as authorized, so the body must never carry one. The body must also point only at things that
exist (no phantom skill names) and cache nothing the environment can answer (no catalogue count).
"""
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCTRINE = ROOT / "hooks" / "doctrine" / "skill-first.md"
ENFORCER = ROOT / "hooks" / "scripts" / "enforcer.py"
AUDIT = ROOT / "skills" / "skill-usage-audit" / "scripts" / "audit_skill_usage.py"


def _body() -> str:
    text = DOCTRINE.read_text(encoding="utf-8")
    return text.split("<!-- DOCTRINE-START -->", 1)[1].split("<!-- DOCTRINE-END -->", 1)[0]


def _signatures() -> tuple[str, ...]:
    src = AUDIT.read_text(encoding="utf-8")
    m = re.search(r"_AUTHORIZED_SIGNATURES\s*=\s*\((.*?)\)", src, re.S)
    assert m, "audit script no longer declares _AUTHORIZED_SIGNATURES"
    return tuple(re.findall(r'"([^"]+)"', m.group(1)))


def test_locked_signatures_live_in_enforcer_not_doctrine():
    sigs = _signatures()
    assert len(sigs) == 5, sigs
    enforcer = ENFORCER.read_text(encoding="utf-8")
    body = _body()
    for s in sigs:
        assert s in enforcer, f"positive control: {s!r} missing from enforcer.py"
        assert s not in body, f"locked signature leaked into the doctrine body: {s!r}"
    assert "SKILL-CHECK:" in body, "doctrine must still explain the SKILL-CHECK: marker"


def test_doctrine_body_points_only_at_real_things():
    body = _body()
    assert "find-skills" not in body, "phantom skill name: find-skills is not an installed skill"
    assert "search_skills" in body and "get_skill" in body
    assert not re.search(r"~\d{3}", body), "catalogue count is an environment fact, not a cache"
    assert not re.search(r"ADR-\d{4}", body), "ADR labels are repo artifacts, not agent guidance"
    assert not re.search(r"\bv0\.\d+\.\d+", body), "version notes belong in the header, not the body"


def test_enforcer_strings_carry_no_phantom_pointer_or_stale_count():
    quoted = [ln for ln in ENFORCER.read_text(encoding="utf-8").splitlines()
              if ln.lstrip().startswith('"')]
    assert not [ln for ln in quoted if "find-skills" in ln]
    assert not [ln for ln in quoted if "~500" in ln]


def _section(body: str, start: str, end: str) -> str:
    i = body.index(start)
    return body[i:body.index(end, i)]


def test_doctrine_orders_off_list_read_before_using():
    """A skill picked outside the hits is reached through line-1 SEARCH, read, and quoted
    before `USING:`; ANY loaded body that excludes the task forces a visible re-rule; rule 5
    keeps switched-off skills off. Pinned to the rule each sentence must live in."""
    body = _body()
    rule3 = _section(body, "3. **Rule on the hits", "4. **A lawful skip")
    off_list = _section(rule3, "**Picking outside the hits.**", "\n\n")
    route = [off_list.index(x) for x in
             ("line 1 `SEARCH:`", "load its body", "quote the line", "`USING: <name>`")]
    assert route == sorted(route), "off-list route must run SEARCH -> load -> quote -> USING"
    assert "excludes the task" not in off_list, "the re-rule duty must cover hits too"
    rerule = _section(rule3, "**A loaded body that excludes the task**", "\n\n")
    for phrase in ("a hit's or not", "`(re-rule: <old>)`", "excluding line", "tell the user"):
        assert phrase in rerule, phrase
    # Continuing a skill already invoked this session: the re-read replaces the search (ADR-0063).
    cont = _section(rule3, "**Continuing a skill.**", "\n\n")
    for phrase in ("invoked earlier this session", "the new work is the same task",
                   "`USING: <name> (continuing)`", "re-read its body", "with `get_skill` (rule 5)",
                   "skill tool only when that call is unavailable or cannot find the skill",
                   "stands in for the search", "re-ruled"):
        assert phrase in cont, phrase
    rule5 = _section(body, "5. **", "6. **")
    assert "disabled_in" in rule5 and "switched off" in rule5
    flags = _section(body, "6. **", "Worked example")
    assert "The name matches" in flags
    assert "I'm still in <skill> — continuing." in flags and "new work: SEARCH" in flags   # ADR-0065
    # One consumption literal: harness adapters rewrite the search-tool literals, and a second
    # get_skill copy would drift from them silently.
    assert body.count('get_skill("<name>")') == 1
    assert "RETRACT" not in body
    assert len(body) <= 4217 + 900, f"doctrine body grew to {len(body)} chars"


def test_one_skip_token_everywhere_agents_are_told_it():
    """Agents are told `NO SKILL: <why>` (ADR-0062) — by the standing order and by every enforcer
    message; the old `SKIPPING` token survives only in the readers that parse old transcripts."""
    body = _body()
    assert "NO SKILL: <why>" in body and "SKIPPING" not in body
    # Every string literal in the enforcer, however it is laid out (implicit concatenation folds
    # into one constant; docstrings included — none may teach the old token either).
    strings = [n.value for n in ast.walk(ast.parse(ENFORCER.read_text(encoding="utf-8")))
               if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not [s for s in strings if "SKIPPING" in s]
    assert any("NO SKILL: <why>" in s for s in strings)


TRIGGER = DOCTRINE.with_name("skill-first-trigger.md")


def _inject(**env) -> str:
    base = {k: v for k, v in os.environ.items() if k not in ("SKILL_DOCTRINE_SHORT", "JEVD_URL")}
    base.update({"SKILL_CONCIERGE_HARNESS": "claude", "SKILL_JEVD_ENV_CHECK": "0"}, **env)
    r = subprocess.run([sys.executable, str(ROOT / "hooks" / "scripts" / "doctrine.py")],
                       input="{}", env=base, capture_output=True, text=True, check=True)
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_session_start_injects_the_short_trigger_pointing_at_the_full_order():
    text = _inject()
    assert len(text) <= 1800 and len(text.splitlines()) <= 12, (len(text), text)
    assert str(DOCTRINE) in text and "{full_order}" not in text
    for needed in ("USING:", "SEARCH:", "NO SKILL:", "SKILL-CHECK:", "whole-shelf", "get_skill",
                   "mcp__plugin_skill-concierge_skill-search__search_skills", "did not run is a false report",
                   "state the query, the top hit"):
        assert needed in text, needed
    for s in _signatures():
        assert s not in TRIGGER.read_text(encoding="utf-8"), f"locked signature in trigger: {s!r}"


def test_short_trigger_flag_off_injects_the_full_order():
    assert _inject(SKILL_DOCTRINE_SHORT="0") == _body().strip()


# The harnesses `doctrine._harness_adapt` renders; claude and zcode keep the claude tool id.
HARNESSES = ("claude", "zcode", "codex", "commandcode", "omp", "opencode", "hermes", "dsh", "cline")


@pytest.mark.parametrize("harness", HARNESSES)
def test_short_trigger_renders_for_every_harness(harness):
    text = _inject(SKILL_CONCIERGE_HARNESS=harness)
    assert len(text) <= 1800 and len(text.splitlines()) <= 12, (len(text), text)
    assert str(DOCTRINE) in text and "{full_order}" not in text
    for needed in ("USING:", "SEARCH:", "NO SKILL:", "SKILL-CHECK:", "search_skills", "get_skill"):
        assert needed in text, needed
    claude_form = "mcp__plugin_skill-concierge_skill-search__search_skills" in text
    assert claude_form == (harness in ("claude", "zcode")), text
    searches = [l.strip().split(":", 1)[1].strip() for l in text.splitlines()
                if l.strip().startswith(("- tool:", "- or:"))]
    assert searches and len(searches) == len(set(searches)), searches


@pytest.mark.parametrize("content", (None, "", "a trigger that lost its pointer"))
def test_doctor_warns_when_the_short_trigger_cannot_be_injected(content, tmp_path, monkeypatch):
    """A missing trigger file makes doctrine.py inject the full order with no sign (ADR-0101)."""
    monkeypatch.delenv("SKILL_DOCTRINE_SHORT", raising=False)
    sys.path.insert(0, str(ROOT / "scripts"))
    import doctor
    assert doctor.check_session_trigger()["status"] == doctor.OK  # the shipped file
    assert doctor.check_session_trigger in doctor.CHECKS
    broken = tmp_path / "hooks" / "doctrine"
    broken.mkdir(parents=True)
    if content is not None:
        (broken / TRIGGER.name).write_text(content, encoding="utf-8")
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    assert doctor.check_session_trigger()["status"] == doctor.WARN
