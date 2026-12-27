#!/usr/bin/env python3
"""
pstack_orca
-----------
The curated, live, read-only pstack-orca source (ADR-0102).

pstack-orca is an Orca-managed plugin snapshot: its folder is named by a content hash that
changes on every update, and nothing from it may be copied elsewhere. So nothing is. Every read
asks the resolver script where the snapshot is right now, and the allowlisted files are indexed
and served from there as the external catalogue `pstack-orca`, under `pstack-orca:<name>`.

A missing or failing resolver yields an empty source and one log line, never an error: the rest
of the catalogue must keep working on a machine without Orca.

No third-party deps and no network, like skills_discovery, which calls this.
"""
import logging
import os
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

log = logging.getLogger("skill_search")

ALIAS = "pstack-orca"
SCOPE = f"catalog:{ALIAS}"

# `=0` removes the source; the next reindex prunes its points.
ENABLED = os.environ.get("SKILL_PSTACK_ORCA", "1") != "0"
# The script that prints the live snapshot's folder.
ROOT_CMD = os.environ.get("SKILL_PSTACK_ORCA_ROOT_CMD", "") or str(
    Path.home() / ".local" / "bin" / "pstack-orca-root")
ROOT_TIMEOUT_S = 5
# A playbook has no frontmatter, so its description is its own opening prose, up to this length.
PLAYBOOK_DESC_CHARS = 600

# The allowlist. Only these are indexed; anything else upstream stays out until added here.
PRINCIPLES = (
    "principle-attack-the-premise",
    "principle-boundary-discipline",
    "principle-build-the-lever",
    "principle-encode-lessons-in-structure",
    "principle-exhaust-the-design-space",
    "principle-experience-first",
    "principle-explain-the-number",
    "principle-fix-root-causes",
    "principle-foundational-thinking",
    "principle-guard-the-context-window",
    "principle-laziness-protocol",
    "principle-make-operations-idempotent",
    "principle-migrate-callers-then-delete-legacy-apis",
    "principle-minimize-reader-load",
    "principle-model-the-domain",
    "principle-never-block-on-the-human",
    "principle-outcome-oriented-execution",
    "principle-prove-it-works",
    "principle-redesign-from-first-principles",
    "principle-separate-before-serializing-shared-state",
    "principle-sequence-verifiable-units",
    "principle-subtract-before-you-add",
    "principle-test-behavior-not-implementation",
    "principle-type-system-discipline",
)
PLAYBOOKS = (
    "hillclimb",
    "eval",
    "perf-issue",
    "runtime-forensics",
    "trace-forensics",
    "refactoring",
    "visual-parity",
    "prototype",
    "investigation",
    "multi-phase-plan",
)
WORKFLOWS = (
    "arena",
    "interrogate",
    "blast-radius",
    "statechart",
    "create-formal-verification-skill",
    "create-verification-skill",
    "benchmark-checklist",
    "correct",
    "how",
    "why",
    "teach",
    "reframe",
    "sharpen",
    "in-your-own-words",
    "unslop",
    "no-comments",
    "figure-it-out",
)

NAMES = frozenset(PRINCIPLES + PLAYBOOKS + WORKFLOWS)
NO_COPY = ("pstack-orca is a live read-only source: nothing from it is copied or linked. "
           "Read it with get_skill(name).")

# Prepended to every body served from this source.
BANNER = (
    "> **Fleet rules for this pstack-orca text:** spawn Orca workers only with `orca-spawn-worker` "
    "(never raw `worker-start`); follow `~/.config/pstack-orca/models.json` within the fleet tier "
    "locks (no `Fable`, `Carbon` or `Luna`).\n"
    "> Send non-trivial blind reviews to `bot:Validator` Home Chat; open a PR only on Thinh's "
    "explicit order. These two lines override the text below."
)

# A playbook's relative paths (`playbooks/…`, `scripts/…`) mean the poteto-mode skill's folder.
_PLAYBOOK_HOME = Path("skills") / "poteto-mode"

_reported: set[str] = set()      # one log line per distinct problem per process


def _warn_once(message: str) -> None:
    if message not in _reported:
        _reported.add(message)
        log.warning(message)


def root() -> Path | None:
    """The live snapshot's folder, asked of the resolver on every call; None when the source is
    off or the resolver cannot name one."""
    if not ENABLED:
        return None
    if not os.path.isfile(ROOT_CMD):
        _warn_once(f"{ALIAS} source skipped: no resolver at {ROOT_CMD}")
        return None
    try:
        # stdin=DEVNULL: the MCP server's own stdin is the protocol pipe.
        done = subprocess.run([ROOT_CMD], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=ROOT_TIMEOUT_S)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        _warn_once(f"{ALIAS} source skipped: resolver {ROOT_CMD} did not run "
                   f"({type(exc).__name__})")
        return None
    folder = done.stdout.strip()
    if done.returncode or not folder or not os.path.isdir(folder):
        said = done.stderr.strip().splitlines()
        why = said[-1][:200] if said else f"exit {done.returncode}, no folder"
        _warn_once(f"{ALIAS} source skipped: resolver {ROOT_CMD} failed: {why}")
        return None
    # Recovered: the next outage is news again.
    _reported.difference_update({m for m in _reported if m.startswith(f"{ALIAS} source skipped")})
    return Path(folder)


_left_out: ContextVar[bool] = ContextVar("pstack_orca_left_out", default=False)


@contextmanager
def left_out():
    """Discovery inside this block skips the source without running the resolver. The staleness
    signature uses it: that check runs on search calls, where a slow resolver would stall the call
    and a down one would read as a disk change."""
    token = _left_out.set(True)
    try:
        yield
    finally:
        _left_out.reset(token)


def _allowlisted(snapshot: Path):
    """(name, file, folder) of every allowlisted item, whether or not the file is there."""
    for name in PRINCIPLES + WORKFLOWS:
        folder = snapshot / "skills" / name
        yield name, folder / "SKILL.md", folder
    home = snapshot / _PLAYBOOK_HOME
    for name in PLAYBOOKS:
        yield name, home / "playbooks" / f"{name}.md", home


def _readable(file: Path, snapshot: Path) -> bool:
    """A real file that resolves inside the snapshot (a link pointing out of it is not served)."""
    return file.is_file() and os.path.realpath(file).startswith(
        os.path.realpath(snapshot) + os.sep)


def _parse_playbook(file: Path) -> dict | None:
    """The skill dict of a playbook: heading plus the prose before its first list."""
    try:
        text = file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    lines = text.splitlines()
    if not lines:
        return None
    title = lines[0].lstrip("# ").strip() if lines[0].startswith("#") else file.stem
    prose = []
    for line in (ln.strip() for ln in lines[1:]):
        if line.startswith(("-", "*", "#")) and not line.startswith("**"):
            break
        if line[:1].isdigit():
            break
        if line:
            prose.append(line.replace("**", ""))
    description = f"{title} playbook. {' '.join(prose)}".strip()[:PLAYBOOK_DESC_CHARS]
    return {"description": description, "body": text[:4000], "when_to_use": "",
            "when_to_use_items": [], "body_triggers": [], "next_skills": [], "path": str(file)}


def skills(parse_skill) -> list[dict]:
    """Every allowlisted item of the live snapshot as a catalogue skill. `parse_skill` is
    discovery's SKILL.md parser."""
    snapshot = None if _left_out.get() else root()
    if snapshot is None:
        return []
    out, absent = [], []
    for name, file, _ in _allowlisted(snapshot):
        skill = None
        if _readable(file, snapshot):
            skill = _parse_playbook(file) if name in PLAYBOOKS else parse_skill(file)
        if not skill:
            absent.append(name)
            continue
        skill.update(name=f"{ALIAS}:{name}", scope=SCOPE)
        out.append(skill)
    _report_drift(snapshot, absent)
    return out


def _report_drift(snapshot: Path, absent: list[str]) -> None:
    """Say where the allowlist and the live snapshot no longer agree."""
    if absent:
        _warn_once(f"{ALIAS}: allowlisted but not readable in the live snapshot: "
                   f"{', '.join(absent)}")
    extra = sorted(p.parent.name for p in snapshot.glob("skills/principle-*/SKILL.md")
                   if p.parent.name not in PRINCIPLES)
    if extra:
        _warn_once(f"{ALIAS}: upstream principles outside the allowlist (not indexed): "
                   f"{', '.join(extra)}")


def lookup(name: str) -> tuple[Path, Path] | None:
    """(file, folder) of `pstack-orca:<name>` in the live snapshot; None when the name is not
    allowlisted or the source is unavailable."""
    snapshot = root()
    if snapshot is None:
        return None
    alias, _, bare = name.partition(":")
    for item, file, folder in _allowlisted(snapshot):
        if alias == ALIAS and item == bare and _readable(file, snapshot):
            return file, folder
    return None
