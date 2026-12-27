#!/usr/bin/env python3
"""
skill-search MCP server
------------------------
Replaces Claude Code's native ~1% skill-listing tax with on-demand
semantic retrieval over the FULL skill descriptions/bodies.

Exposes four tools to Claude Code:
  - search_skills(query)   -> ranked relevant skills (the main path)
  - get_skill(name)        -> full SKILL.md for a named skill (explicit pull)
  - reindex(force=False)   -> INCREMENTAL update (only new/changed skills re-embed)
  - health()               -> diagnose drift/outages (skills are name-only, so a
                              broken index hides skills silently — this surfaces it)

Design contract:
  * The vector store (Qdrant) holds full descriptions, NOT the 1% budget.
  * Claude receives only the top-k relevant {name, description, score}.
  * Claude then invokes those skills BY NAME (so they must stay at least
    "name-only" in skillOverrides — see generate_overrides.py).

Scaling notes:
  * reindex is incremental: each point stores a content hash, so a reindex only
    re-embeds skills whose text changed and deletes points whose skill is gone.
    Full rebuild stays available via force=True / `--rebuild`.
  * The store is reached over HTTP at SKILL_QDRANT_URL (default
    http://localhost:6333): the local index owner, or a Qdrant server, both
    speaking the same Qdrant REST subset. A small stdlib client (_Store) talks to
    it — no qdrant-client dependency and no embedded on-disk mode.
    Embeddings default to fastembed local ONNX (SKILL_EMBED_BACKEND=ollama opts
    into Ollama).

Deps:
  pip install "mcp[cli]" fastembed requests
  #   Ollama tier instead: set SKILL_EMBED_BACKEND=ollama (uses a running Ollama)
"""

import os
import re
import sys
import json
import time
import threading
import uuid
import logging
import hashlib
import statistics
import subprocess
from pathlib import Path

# Library-style logger: no handler/basicConfig here (that's the host app's call).
# Enable with logging.getLogger("skill_search").setLevel(logging.DEBUG).
log = logging.getLogger("skill_search")

from mcp.server.fastmcp import FastMCP
import urllib.error
import urllib.request
import requests

# Skill discovery is shared with generate_overrides.py so both halves operate
# on the exact same set of skills/names — see skills_discovery.py.
from skill_search import skills_discovery as sd
from skill_search.skills_discovery import discover_skills
from skill_search import ports
from skill_search import orca_bots
from skill_search import pstack_orca


def _load_local_engine_env() -> None:
    """Fill unset engine settings from ~/.claude/skill-concierge/engine-env.json (ADR-0099).

    Allows direct CLI runs (`skill-search --health` outside the MCP launcher) to resolve
    the configured backend/URL/token instead of defaulting to fastembed. Explicit process env
    still wins via os.environ.setdefault. Fail-open on any error.
    """
    path = Path(os.path.expandvars(os.environ.get(
        "SKILL_CONCIERGE_ENGINE_ENV",
        str(Path.home() / ".claude" / "skill-concierge" / "engine-env.json"))))
    try:
        conf = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(conf, dict):
        return
    for k, v in conf.items():
        if isinstance(k, str) and (k.startswith("SKILL_") or k == "TRIGGERS_MAX"):
            if isinstance(v, str) and v != "":
                os.environ.setdefault(k, v)


_load_local_engine_env()

# ---------------------------------------------------------------------------
# Configuration (override via env vars so the same code runs on any machine)
# ---------------------------------------------------------------------------
# Vector store: the index owner (or a Qdrant server) at SKILL_QDRANT_URL. The
# embedded on-disk mode is gone — it locked the store to one process. ports.qdrant_url
# is the one place in the repo that reads this var and applies the shared port grammar.
QDRANT_URL      = ports.qdrant_url(default_port=6333)
COLLECTION      = os.environ.get("SKILL_COLLECTION", "claude_skills")

# Embedding backend. Default "fastembed" = local ONNX, NO service and no manual
# model pull (downloaded once, then offline). Set "ollama" to use a running
# Ollama. EMBED_MODEL default tracks the chosen backend.
EMBED_BACKEND   = os.environ.get("SKILL_EMBED_BACKEND", "fastembed").lower()
_DEFAULT_MODEL  = {"ollama": "embeddinggemma", "fastembed": "BAAI/bge-small-en-v1.5"}
EMBED_MODEL     = os.environ.get("SKILL_EMBED_MODEL") or _DEFAULT_MODEL.get(EMBED_BACKEND, "embeddinggemma")
OLLAMA_URL      = os.environ.get("SKILL_OLLAMA_URL", "http://localhost:11434")
# Bearer token for a protected OLLAMA_URL. Empty (the default) sends no Authorization
# header at all, so a plain local Ollama behaves exactly as before. Set it when the
# embedder sits behind an authenticating proxy (e.g. a Caddy gate in front of the GPU
# host): a proxy answers 401 to an unauthenticated /api/embed and the reindex fails.
EMBED_TOKEN     = os.environ.get("SKILL_EMBED_TOKEN", "")
EMBED_BATCH     = int(os.environ.get("SKILL_EMBED_BATCH", "64"))

# --- Embedder provenance (ADR-0098) ---------------------------------------
# A vector is only comparable against vectors from the SAME embedder, but the only
# guard this engine had was `_collection_dim() != vector_size()` — a dimension check.
# Two embedders that both emit 768 floats (the same model on two hosts, one nvfp4 and
# one Q8_0) pass it, so a backend swap silently left every stored vector built by the
# old embedder while queries embedded on the new one. Retrieval kept working and health
# stayed green because it probes the QUERY backend; the only symptom was a quiet loss of
# ranking precision (cosine ~0.985 instead of 1.0 between the two).
#
# The fix is a stamp, not a migration: every point records WHICH embedder produced its
# vector, and `_point_changed` re-embeds a point whose stamp disagrees with the current
# one. A swap therefore becomes an ordinary content change that the ORDINARY incremental
# reindex already repairs — no new verb, no migration state to get wrong, and no second
# code path running only on the day someone remembers it (ADR-0098 records the rejected
# manifest-token design).
#
# The token covers everything that changes the NUMBERS in a vector and that this engine
# can actually observe: backend, model, endpoint, dimension. It deliberately does NOT try
# to capture quantization — ollama reports it in /api/tags, but a gateway can hide it, a
# non-ollama backend has no equivalent, and a proxy can swap the model behind a stable
# URL. Detecting only what is observable keeps the token honest; the quantization case is
# a documented manual caveat (docs/caveats.md), not a pretended detection.
EMBED_ENDPOINT  = OLLAMA_URL if EMBED_BACKEND == "ollama" else "local"


def embedder_identity(backend: str, model: str, endpoint: str, dim: int) -> str:
    """Stable short token identifying the embedder that produced (or will produce) a vector.

    Everything that changes the numbers, nothing that does not: which backend, which model
    id, which endpoint, which dimension. The endpoint is normalised so a trailing slash or a
    capitalisation difference cannot fake a swap — the same host written two ways is the
    same embedder.

    12 hex chars: long enough that an accidental collision is not a concern for the handful
    of embedders one machine ever uses, short enough to sit on 47k point payloads.
    """
    raw = "|".join((
        backend.strip().lower(),
        model.strip(),
        endpoint.strip().rstrip("/").lower(),
        str(dim),
    ))
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


_embed_identity = None


def current_embed_identity() -> str:
    """The token for the embedder THIS process is using, computed once.

    Lazily, because `vector_size()` probes the live backend with a real embed call —
    computing it at import would spend an embed on every `import skill_search`, including
    the dozens of short-lived hook processes that merely want `search_skills`.
    """
    global _embed_identity
    if _embed_identity is None:
        _embed_identity = embedder_identity(
            EMBED_BACKEND, EMBED_MODEL, EMBED_ENDPOINT, vector_size())
    return _embed_identity

TOP_K           = int(os.environ.get("SKILL_TOP_K", "6"))
# Installed/external complement rule (SKILL_SEARCH_COMPLEMENT): search_skills can merge installed and external-catalog rows conditionally, not by
# tier alone — an installed row is placed ahead of an external row only when its score is
# within EXTERNAL_MARGIN of that external's; a clearly better external (by more than the
# margin) keeps its place. consult_candidates is untouched (it deliberately sieves both
# tiers wide). Query-time, never index-shaping — read LIVE per call
# (_search_complement_on, like _row_origin_on/_blocked), since this server is long-lived
# and a query-time flag must apply without a restart.
#
# Default OFF (release-evidence finding, v0.55.0): the release-shape evidence run showed the
# rule, even at this margin, is the dominant cause (98.5% of measured cases) of the one
# precision bar this feature set did not clear. It ships off pending a combined judgment
# with the keyword-trigger channel, not as an experimental or half-finished feature — the
# code, its tests, and the 0.08 margin are unchanged and stay ready for that judgment.
# SKILL_SEARCH_COMPLEMENT=1 turns it back on for local evaluation without a code change.
#
# EXTERNAL_MARGIN is fixed at 0.08 (the same value the enforcer's own foreign-scope annex
# uses, ENFORCER_ANNEX_MARGIN — ADR-0036/0047) and pre-registered as a plain constant, not
# an environment knob: it was measured and fixed BEFORE the release evidence ran, precisely
# so it can never be swept to make a bar pass after the fact.
EXTERNAL_MARGIN = 0.08


def _search_complement_on() -> bool:
    return os.environ.get("SKILL_SEARCH_COMPLEMENT", "0") != "0"


# Consult sieve flags (plans/261003-1907-consult-sieve-recall-fixes, phase 2). Both are
# query-time, read per call like _search_complement_on, default OFF, and deliberately NOT in
# scripts/engine_env.py's ENGINE_ENV_KEYS (they never shape a point).
#   SKILL_CONSULT_SLOTS: installed skills get reserved sieve slots; externals follow in
#     their own block, so the external catalogue cannot crowd installed skills out.
#   SKILL_CONSULT_RRF: the sieve orders by reciprocal-rank fusion instead of best raw score.
# CONSULT_INSTALLED_SHARE and CONSULT_RRF_K are pre-registered plain constants, fixed before
# the held-out gate runs so they can never be swept to make a bar pass.
CONSULT_INSTALLED_SHARE = 0.7
CONSULT_RRF_K = 60


def _consult_slots_on() -> bool:
    return os.environ.get("SKILL_CONSULT_SLOTS", "0") != "0"


def _consult_rrf_on() -> bool:
    return os.environ.get("SKILL_CONSULT_RRF", "0") != "0"


# Multi-vector trigger layer: index each skill's intent phrases as separate points and
# MAX-pool them at query time (group_by name). Default ON; set SKILL_MULTIVECTOR=0 + reindex
# to revert to one bare vector per skill. (Validated: 2.2x rank-1/separation, flat false-fire.)
MULTIVECTOR     = os.environ.get("SKILL_MULTIVECTOR", "1") != "0"
# Body-derived trigger points (Option 4): also mine each skill's BODY labeled
# decision-sections ("## When to Use", "Triggers:", ...) for extra trigger phrases,
# not just the description (skills_discovery.parse_skill's `body_triggers`).
# Default ON; set SKILL_BODY_TRIGGERS=0 + reindex to revert to description-only
# triggers (today's behavior, byte-identical). No effect when MULTIVECTOR is off.
SKILL_BODY_TRIGGERS = os.environ.get("SKILL_BODY_TRIGGERS", "1") != "0"
# LLM-utterance trigger points (v0.16.0, ADR-0026): layer the offline-generated per-skill
# utterance triggers (eval/triggers.json `llm_triggers` block, produced by
# scripts/llm_triggers.py) into the SAME MAX-pool trigger layer, FIRST (highest
# quality phrases win the capped slots), ahead of description/body phrases.
# Default OFF = byte-identical to today; set SKILL_LLM_TRIGGERS=1 + reindex to enable.
SKILL_LLM_TRIGGERS = os.environ.get("SKILL_LLM_TRIGGERS", "0") != "0"
# ADR-0074: drop exclusion sentences from _split_phrases' output, and promote a
# genuinely LIST-shaped when_to_use (skills_discovery.parse_skill's
# when_to_use_items) into its own declared trigger phrases. One flag covers both
# mechanical description-phrase fixes.
#
# Default OFF (release-evidence finding, v0.55.0): the release-shape evidence found the
# gain from these two fixes too small (name-word top-3 35->36) to clear the precision bar
# on its own — the dominant cause of name-word misses is dense-only retrieval, which the
# keyword-trigger channel addresses. It ships off, keeping the index byte-identical and
# opening no new epoch, pending a combined gate with that channel in v0.56.0. Code, tests,
# and every constant here are unchanged; SKILL_DECLARED_TRIGGERS=1 + reindex turns it back
# on for local evaluation. When off, restores the byte-identical pre-fix phrase list
# (exclusion sentences kept as positive triggers, when_to_use list items glued into one
# diluted phrase).
SKILL_DECLARED_TRIGGERS = os.environ.get("SKILL_DECLARED_TRIGGERS", "0") != "0"
# ADR-0074 findability sweep hook (build_index, see _launch_findability_sweep): fires a
# detached `python -m skill_search.findability --sweep` whenever a reindex actually
# changed the index. SKILL_FINDABILITY=0 disables it.
SKILL_FINDABILITY = os.environ.get("SKILL_FINDABILITY", "1") != "0"
# 0.37.0: durable-home default (operator-owned corpus; the vendored-tree eval/ path was
# never populated in deployed copies and fell back to "no utterances" without env).
_LLM_TRIG_PATH = os.path.expandvars(os.environ.get(
    "SKILL_TRIGGERS", str(Path.home() / ".claude" / "skill-concierge" / "triggers.json")))
# Index manifest: lets us detect drift between disk and the index cheaply. Keyed per
# project root — the signature it stores is CWD-scoped, so one shared file would make
# every session with a different project report a false 'disk changed since last index'.
META_PATH       = Path(os.path.expandvars(os.environ.get(
    "SKILL_META_PATH",
    str(Path.home() / ".cache" / "skill-search" / f"index_meta-{sd.manifest_key()}.json"))))
# {project scope: {"mount", "id"}}: where the volume under each project root was mounted
# when last indexed, and which volume it was. A later reindex needs both to tell a deleted
# project from one whose drive is away or replaced by another disk (`sd.orphaned_scopes()`).
# Machine-wide, beside the manifests: every session reads one record.
PROJECT_VOLUMES_PATH = META_PATH.parent / "project-volumes.json"
# One file per live MCP server, `<pid>.json`, recording the engine build that process
# actually runs. NOT keyed per project root — a reader (doctor) asks "which builds are
# live on this machine", a question no single project's manifest can answer.
SERVER_RECORDS  = Path(os.path.expandvars(os.environ.get(
    "SKILL_SERVER_RECORDS", str(Path.home() / ".cache" / "skill-search" / "servers"))))
# ADR-0029 chain-hint sidecar: {scope: {name: [successors]}} for EVERY indexed skill
# (empty list when unauthored — the enforcer's hint filter uses key presence as
# catalogue membership). Lives under ~/.claude/skill-concierge/ next to the ledger the
# reading hook already owns, not in the engine cache. Written UNCONDITIONALLY at index
# time: its content is flag-independent; ENFORCER_CHAIN_HINT gates only the reader.
NEXT_SKILLS_PATH = Path(os.path.expandvars(os.environ.get(
    "SKILL_CONCIERGE_NEXT_SKILLS",
    str(Path.home() / ".claude" / "skill-concierge" / "next-skills.json"))))
# ADR-0046 blocklist (user-ordered disable tier): blocked skills are filtered from
# search_skills results and refused by get_skill. Read LIVE at call time — this server
# is long-lived (the hook processes are per-turn), so blocklist.py edits apply with no
# restart and no reindex. Absent file = empty = no-op. SKILL_BLOCKLIST=0 is the shared
# kill-switch (guard + enforcer + engine); SKILL_CONCIERGE_BLOCKLIST is the exact-file
# test seam. Matching mirrors the guard/enforcer: exact, or a BARE entry catching every
# qualified twin (`origin:name`).
_BLOCKLIST_PATH = Path(os.path.expandvars(os.environ.get(
    "SKILL_CONCIERGE_BLOCKLIST",
    str(Path.home() / ".claude" / "skill-concierge" / "blocklist.json"))))
# ADR-0049 consult layer: capsule dossiers (scripts/llm_capsules.py output). Read LIVE
# at call time like the blocklist — consult_candidates is the only consumer, capsules
# are payload enrichment (never index points in v1), and a corpus edit applies with no
# restart. Absent file = empty = rows carry no capsule (graceful degrade to
# description-only). SKILL_CAPSULES is the corpus PATH (shared with the generator);
# SKILL_CONSULT=0 is the feature kill-switch for the tool itself.
_CAPSULES_PATH = Path(os.path.expandvars(os.environ.get(
    "SKILL_CAPSULES",
    str(Path.home() / ".claude" / "skill-concierge" / "capsules.json"))))


def _capsules() -> dict:
    """{name: capsule dict} from the corpus, fail-open to {} — a missing or malformed
    corpus must never break the sieve; rows simply degrade to description-only."""
    try:
        data = json.loads(_CAPSULES_PATH.read_text(encoding="utf-8"))
        return ({k: v for k, v in data.items() if isinstance(v, dict)}
                if isinstance(data, dict) else {})
    except (OSError, ValueError):
        return {}


def _blocked(name: str) -> bool:
    if os.environ.get("SKILL_BLOCKLIST", "1") == "0":
        return False
    try:
        data = json.loads(_BLOCKLIST_PATH.read_text(encoding="utf-8"))
        lst = data.get("blocked", []) if isinstance(data, dict) else []
        if not isinstance(lst, list):
            return False  # wrong-typed value = total fail-open
        entries = frozenset(n for n in lst if isinstance(n, str))
    except (OSError, ValueError, TypeError, AttributeError):
        return False  # fail-open: the disable list must never break retrieval
    return name in entries or (":" in name and name.rsplit(":", 1)[1] in entries)

mcp = FastMCP("skill-search")

class _Store:
    """Stdlib HTTP client for the Qdrant REST subset the index owner serves.
    Returns plain dicts (JSON as sent by the store). Writes carry `wait=true`, so a
    write returns only once readers can see it (read-your-write), and a longer
    timeout than reads; an HTTP error or unreachable store raises."""

    READ_TIMEOUT = 10.0
    WRITE_TIMEOUT = 60.0     # >= 5 s: full-rebuild upserts and collection drops

    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def _req(self, method: str, path: str, body=None, timeout: float = READ_TIMEOUT):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method)
        if method != "GET":   # the index owner refuses writes without it (415), body or not
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return (json.loads(r.read() or b"{}") or {}).get("result")
        except urllib.error.HTTPError as e:
            # The store says WHY in its body ({"status": {"error": ...}}); the bare status
            # ("HTTP Error 400: Bad Request") does not. Same exception, same code, so a
            # caller that branches on the status is unaffected.
            try:
                reason = json.loads(e.read() or b"{}")["status"]["error"]
            except Exception:
                reason = None
            if reason:
                e.msg = f"{e.msg}: {reason}"
            raise

    def _write(self, method: str, path: str, body=None):
        return self._req(method, path, body, timeout=self.WRITE_TIMEOUT)

    def collection_info(self, c: str) -> dict | None:
        """The collection's info dict, or None when it does not exist."""
        try:
            return self._req("GET", f"/collections/{c}")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def count(self, c: str, filter=None) -> int:
        """Point count, optionally filtered. One pass over the owner's numpy mask, so
        counting mismatched provenance across ~47k points is O(1) at the call site."""
        body = {} if filter is None else {"filter": filter}
        return int((self._req("POST", f"/collections/{c}/points/count", body) or {}).get("count", 0))

    def create_collection(self, c: str, size: int) -> None:
        self._write("PUT", f"/collections/{c}", {"vectors": {"size": size, "distance": "Cosine"}})

    def delete_collection(self, c: str) -> None:
        self._write("DELETE", f"/collections/{c}")

    def scroll(self, c: str, limit: int, with_payload=True, offset=None, filter=None):
        """One scroll page: (points, next_page_offset)."""
        body = {"limit": limit, "with_payload": with_payload, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        if filter is not None:
            body["filter"] = filter
        res = self._req("POST", f"/collections/{c}/points/scroll", body)
        return res.get("points", []), res.get("next_page_offset")

    def upsert(self, c: str, points: list) -> None:
        self._write("PUT", f"/collections/{c}/points?wait=true", {"points": points})

    def delete_points(self, c: str, ids: list) -> None:
        self._write("POST", f"/collections/{c}/points/delete?wait=true", {"points": ids})

    def query_groups(self, c: str, vector, group_by: str, limit: int, group_size: int = 1,
                     filter=None) -> list:
        """Best `group_size` points per `group_by` value: [{id, hits:[{id, score, payload}]}]."""
        body = {"query": list(vector), "group_by": group_by, "limit": limit,
                "group_size": group_size, "with_payload": True}
        if filter is not None:
            body["filter"] = filter
        return self._req("POST", f"/collections/{c}/points/query/groups", body).get("groups", [])

    def retrieve(self, c: str, ids: list) -> list:
        return self._req("POST", f"/collections/{c}/points",
                         {"ids": ids, "with_payload": True, "with_vector": False})


_qdrant = _Store(QDRANT_URL)
_STORE = QDRANT_URL


# ---------------------------------------------------------------------------
# Staleness tracking. The retriever is the SOLE discovery path once skills are
# name-only, so a stale/missing index silently hides skills. These helpers make
# that drift visible on search_skills()/health(). The signature fingerprints
# CONTENT (not mtime) so it agrees with reindex's skip logic; the per-prompt
# enforcer does NOT go through this path — only the infrequent search_skills()/
# health() do.
# ---------------------------------------------------------------------------
def _disk_signature() -> dict:
    """Content fingerprint of skills on disk: count + hash of (name, content-hash),
    keyed by deduped skill NAME using the SAME signal reindex skips on
    (`_content_hash(_skill_text(s))`). This is the fix for the chronic false
    'disk changed since last index': a mtime-only event (re-clone, `/plugin update`
    re-materializing cache dirs, `touch`, a formatting-only save) leaves the CONTENT
    unchanged, so the detector and the reindex skip logic now agree on what 'changed'
    means — the flag stops false-firing, and it naturally collapses the multi-cached-
    version path churn to the deduped set that is actually indexed."""
    # ponytail: full re-parse per call; if search latency ever measures as a problem,
    # cache the signature in-process and recompute only on a cheap count/mtime tripwire.
    by_name = {}
    # ADR-0102: the live pstack-orca source is left out of the comparison, both when the manifest
    # is written and when it is checked.
    with pstack_orca.left_out():
        for s in discover_skills():
            by_name[s["name"]] = _content_hash(_skill_text(s))
    h = hashlib.md5()
    for name in sorted(by_name):
        h.update(f"{name}:{by_name[name]}".encode())
    return {"count": len(by_name), "hash": h.hexdigest()}


def _engine_build() -> str:
    """Fingerprint of the engine code THIS process actually loaded.

    Computed at import ON PURPOSE. The venv's engine files can be replaced under a
    long-lived MCP server (a setup.sh re-copy, or a repo build overwriting the deployed
    one), and the server keeps executing the bytes it imported at start. From then on the
    server and every fresh CLI process parse the same SKILL.md files with different
    parsers, so they derive different `_disk_signature()` values from an unchanged disk.
    Whichever one writes the manifest last makes the other report a false 'disk changed
    since last index' — permanently, for the life of that server process. Recording the
    build alongside the signature lets a reader tell "the disk moved" (reindex) apart from
    "we are different builds" (restart), instead of blaming the disk for both.

    Only these three modules are hashed because only they can move the parsed text:
    `_disk_signature` depends on `discover_skills()` (skills_discovery) and on
    `_skill_text`/`_content_hash` (this module); pstack_orca is hashed too, because its allowlist
    and playbook parser decide what the index holds. If skill
    parsing ever moves to another module, add it here or the id silently stops discriminating
    and this bug returns with no test failure.
    """
    h = hashlib.md5()
    for mod in (__file__, sd.__file__, pstack_orca.__file__):
        try:
            h.update(Path(mod).read_bytes())
        except Exception:
            # Broad on purpose: this runs at import on the server's critical path
            # (`sd.__file__` can be None under exotic loaders, which raises TypeError,
            # not OSError). Losing a diagnostic is acceptable; failing to import is not.
            return "unknown"                    # fail open: no id rather than a wrong one
    return h.hexdigest()[:12]


_ENGINE_BUILD = _engine_build()


def _record_server_build():
    """Publish "pid P runs build B" so a reader can look it up instead of guessing it.

    Nothing outside this process can otherwise learn which engine a long-lived server
    imported. The obvious substitute — dating the process against the engine files'
    mtime/ctime — does not work: setup.sh re-copies the engine on EVERY run, so the
    timestamps advance even when the bytes are byte-identical, and every live server gets
    accused of running old code after a routine no-op re-run. A build id moves only when
    the code moves, which is the actual question.

    `started_at` is what makes the record safe to trust. Pids are recycled; a stale
    record left by a dead server would otherwise hand its build to whatever process
    inherits the number — reintroducing the same false accusation, one layer down.

    Called only from the MCP-server path. CLI invocations (`--health`, `--reindex`) are
    short-lived and would just litter the directory with records for dead pids.

    Returns the path written, or None if anything went wrong: this sits on the server's
    startup path, and losing a diagnostic is acceptable where failing to start is not.
    """
    try:
        SERVER_RECORDS.mkdir(parents=True, exist_ok=True)
        path = SERVER_RECORDS / f"{os.getpid()}.json"
        body = json.dumps({
            "pid": os.getpid(),
            "build": _ENGINE_BUILD,
            "started_at": time.time(),
        })
        # Write-then-rename, because this file is read by a CONCURRENT process by design.
        # A plain write truncates first, so a reader arriving mid-write sees an empty or
        # half-written file, fails to parse it, and reports the server's build as unknown.
        # os.replace is atomic within a directory, so a reader sees old or new, never torn.
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(body)
        os.replace(tmp, path)
        return path
    except Exception:
        return None


def _write_manifest(indexed: int) -> None:
    """Record what the index reflects, so later runs can detect drift."""
    sig = _disk_signature()
    META_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Write-then-rename: a live server reads this file while the SessionStart reindex writes
    # it. A truncating write lets that reader see an empty or half-written file, parse nothing,
    # and report "no index manifest — never indexed" on a perfectly good index.
    _tmp = META_PATH.with_suffix(f".{os.getpid()}.tmp")
    _tmp.write_text(json.dumps({
        "indexed": indexed,
        "indexed_at": time.time(),
        "backend": EMBED_BACKEND,
        "model": EMBED_MODEL,
        "endpoint": EMBED_ENDPOINT,
        "provenance": current_embed_identity(),
        "dim": vector_size(),
        "signature": sig,
        "engine": _ENGINE_BUILD,
    }, indent=2))
    os.replace(_tmp, META_PATH)          # atomic within the directory: old or new, never torn
    invalidate_staleness_cache()


def _read_project_volumes() -> dict[str, dict]:
    """The recorded {project scope: volume record}. Absent or unreadable reads as {}, and an
    entry that is not a record (the mount-point-only form of an earlier build) is left out:
    with no record nothing can be proven deleted, so nothing is pruned on it."""
    try:
        data = json.loads(PROJECT_VOLUMES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {s: v for s, v in data.items() if isinstance(s, str) and isinstance(v, dict)}


def _record_project_volumes(scopes) -> None:
    """Note which volume holds the root of every project scope among `scopes`, the scopes
    this build indexed: its mount point and its identity (`sd.volume_record()`). Merged
    into the shared record, write-then-`os.replace` like the
    manifest. Best-effort: a lost entry only means a later run cannot prove that root
    deleted and keeps its points, so a failure here must never fail an index build."""
    try:
        known = _read_project_volumes()
        merged = {**known, **{s: v for s in scopes if (v := sd.project_volume(s))}}
        if merged == known:
            return
        PROJECT_VOLUMES_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PROJECT_VOLUMES_PATH.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(merged, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, PROJECT_VOLUMES_PATH)
    except Exception as e:
        log.warning("project-volumes record not written: %s", e)


def _write_next_skills_sidecar(skills: list[dict]) -> None:
    """ADR-0029: write the chain-hint sidecar {scope: {name: [successors]}}.

    Per-scope MERGE, not replace: this session writes ONLY the scopes it owns
    (`skills_discovery.visible_scopes()` — the same ownership rule `_prunable`
    enforces for points) and leaves foreign project scopes intact, so two
    concurrent sessions with different CWDs cannot last-writer-wins each other
    (the exact incident ADR-0028 records for the index itself). Write-then-
    `os.replace` for the same torn-read reason as `_write_manifest`. Unconditional
    and best-effort: a sidecar failure must never fail an index build.
    """
    try:
        mine: dict[str, dict[str, list]] = {}
        for s in skills:
            scope = s.get("scope", "personal")
            # ADR-0031 (reinstated by ADR-0047, reverting ADR-0045): catalog skills stay
            # OUT of the sidecar. Sidecar key presence is the enforcer's
            # catalogue-membership signal for chain hints — a preview-layer mechanism —
            # and catalog skills live in the annex/search tiers by decision; admitting
            # 1.5k+ external names would let chains hint skills the Skill tool cannot
            # invoke here.
            if scope.startswith("catalog:"):
                continue
            mine.setdefault(scope, {})[s["name"]] = list(s.get("next_skills") or [])
        try:
            merged = json.loads(NEXT_SKILLS_PATH.read_text(encoding="utf-8"))
            if not isinstance(merged, dict):
                merged = {}
        except Exception:
            merged = {}
        merged.update(mine)
        NEXT_SKILLS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = NEXT_SKILLS_PATH.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, NEXT_SKILLS_PATH)
    except Exception as exc:
        log.warning("next-skills sidecar write failed: %s", exc)


def _read_manifest() -> dict | None:
    try:
        return json.loads(META_PATH.read_text())
    except Exception:
        return None


def _newest_foreign_manifest() -> tuple[dict, str] | None:
    """The freshest OTHER root's manifest, as (manifest, its root-key), else None.

    The manifest is keyed per project root because the disk SIGNATURE is cwd-scoped. But an
    MCP server whose cwd is not a project — Codex pins it to the plugin cache (ADR-0035) —
    derives a phantom key nothing ever writes, and reported "never indexed" forever against a
    demonstrably fresh shared collection, with a "run reindex()" whose obedience would have
    indexed under the phantom root. For a MACHINE-GLOBAL collection, "has anything on this
    machine indexed recently" is the honest freshness question when the per-root answer does
    not exist, and the SessionStart auto-reindex keeps some manifest fresh on every active
    machine. The borrowed manifest answers FRESHNESS only — its signature belongs to another
    cwd, so staleness comparison stays unavailable (callers must not compare it)."""
    try:
        best = None
        for f in META_PATH.parent.glob("index_meta-*.json"):
            if f == META_PATH:
                continue
            try:
                m = json.loads(f.read_text())
            except Exception:
                continue
            if isinstance(m, dict) and isinstance(m.get("indexed_at"), (int, float)):
                if best is None or m["indexed_at"] > best[0]["indexed_at"]:
                    best = (m, f.stem.replace("index_meta-", ""))
        return best
    except Exception:
        return None


def _engine_drift(manifest: dict) -> str | None:
    """The manifest writer's engine build, when it differs from ours — else None.

    A manifest written by a DIFFERENT build carries a signature computed by a different
    parser, so comparing it against ours says nothing about the disk. Pre-`engine`
    manifests (no key) are treated as ours: we cannot tell, and guessing drift would
    reintroduce the false alarm this exists to remove.
    """
    other = manifest.get("engine")
    if not other or other == "unknown" or _ENGINE_BUILD == "unknown":
        return None                 # a sentinel on EITHER side identifies no build, and
                                    # accusing it of drift would demand a restart that
                                    # fixes nothing — the same permanent false alarm this
                                    # exists to remove, relocated one field over.
    return other if other != _ENGINE_BUILD else None


_STALENESS_CACHE_TTL = 60.0
_STALENESS_LOCK = threading.Lock()
_STALENESS_CACHE: tuple[tuple, float, str | None] | None = None
_STALENESS_GEN = 0


def invalidate_staleness_cache() -> None:
    """Clear the cached `_staleness_warning()` verdict so the next call rescans disk."""
    global _STALENESS_CACHE, _STALENESS_GEN
    with _STALENESS_LOCK:
        _STALENESS_CACHE = None
        _STALENESS_GEN += 1


def _staleness_cache_key() -> tuple:
    return (str(META_PATH), _ENGINE_BUILD, tuple(str(p) for p in sd.SKILL_DIRS), sd.PLUGIN_GLOB)


def _compute_staleness_warning() -> str | None:
    manifest = _read_manifest()
    if manifest is None:
        borrowed = _newest_foreign_manifest()
        if borrowed is not None:
            # Another root on this machine indexed the shared collection; freshness is
            # answered, per-root staleness is simply not knowable from this cwd. Say
            # nothing rather than crying wolf — the old unconditional warning rode every
            # Codex search reply and its advice (reindex from here) was the harmful move.
            return None
        return "index manifest missing — run reindex() (results may be empty/stale)"
    if _engine_drift(manifest):
        # Two causes, opposite remedies, and this process can see neither: it knows its
        # own build and nothing about other processes. Leftover manifest from a previous
        # release -> a reindex re-stamps it. A server still live on the old build -> only
        # a restart helps. Naming one as fact is a coin flip every engine upgrade loses,
        # since changing the engine necessarily changes the build id.
        #
        # This string is read by the MODEL — it rides in every search_skills reply — so it
        # must not order a reindex either. `reindex()` is an MCP tool that runs INSIDE this
        # process, the one whose build is in question, and build ids are unordered hashes:
        # a server cannot tell whether its own build is the newer or the older one. If it
        # is the older one, reindexing here re-embeds with the stale parser and re-stamps
        # the manifest BACKWARD, fighting the session-start rebuild. Route to doctor, which
        # holds the live-server records and decides; the leftover case clears itself.
        return ("the index was built by a different engine build than this server runs, "
                "so disk-vs-index comparison is unavailable — do not reindex from here, "
                "this server's own build is what is in question. Run skill-concierge "
                "doctor for the decided fix; the common case clears itself at the next "
                "session start")
    if _disk_signature() != manifest.get("signature"):
        return ("skills changed on disk since last index — run reindex() "
                "or some skills will be missing/stale in results")
    return None


def _staleness_warning() -> str | None:
    """One-line warning if disk has drifted from the last index, else None.
    Cached for `_STALENESS_CACHE_TTL` seconds (default 60s) to avoid rescanning
    every SKILL.md on disk on each search call. Fails open: any error returns
    None without poisoning the cache."""
    global _STALENESS_CACHE
    try:
        key = _staleness_cache_key()
        now = time.monotonic()
        with _STALENESS_LOCK:
            cached = _STALENESS_CACHE
            if cached is not None and cached[0] == key and now < cached[1]:
                return cached[2]
            gen = _STALENESS_GEN
        result = _compute_staleness_warning()
        with _STALENESS_LOCK:
            if _STALENESS_GEN == gen:
                _STALENESS_CACHE = (key, now + _STALENESS_CACHE_TTL, result)
        return result
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Embedding layer. Backend-pluggable + batch-capable so reindex doesn't make
# N sequential round-trips. Swap a backend by editing only this section.
# ---------------------------------------------------------------------------
_fe_model = None


def _fastembed_model():
    """Lazily load the fastembed model (downloads once, then local/offline)."""
    global _fe_model
    if _fe_model is None:
        from fastembed import TextEmbedding            # optional dep
        _fe_model = TextEmbedding(model_name=EMBED_MODEL)
    return _fe_model


def _embed_headers() -> dict:
    """Auth for the embedder, or none. A bare local Ollama needs no header; a proxy in
    front of a remote host needs the bearer."""
    return {"Authorization": f"Bearer {EMBED_TOKEN}"} if EMBED_TOKEN else {}


def _ollama_embed_one(text: str) -> list[float]:
    resp = requests.post(f"{OLLAMA_URL}/api/embeddings",
                         json={"model": EMBED_MODEL, "prompt": text},
                         headers=_embed_headers(), timeout=30)
    resp.raise_for_status()
    return resp.json()["embedding"]


def _ollama_embed_batch(texts: list[str]) -> list[list[float]]:
    """Prefer Ollama's batch endpoint; fall back to the legacy single one so
    this works across Ollama versions (fail loud only if BOTH paths fail)."""
    try:
        resp = requests.post(f"{OLLAMA_URL}/api/embed",
                             json={"model": EMBED_MODEL, "input": texts},
                             headers=_embed_headers(), timeout=120)
        resp.raise_for_status()
        embs = resp.json().get("embeddings")
        if embs and len(embs) == len(texts):
            return embs
    except Exception as e:
        # Not fatal — fall back to the legacy per-item endpoint. But log WHY, so a
        # silent degradation to N sequential calls is visible when debugging.
        log.debug("ollama batch embed failed, falling back to per-item: %s", e)
    return [_ollama_embed_one(t) for t in texts]


def embed_batch(texts: list[str]) -> list[list[float]]:
    """Embed many strings at once. Raises on failure (fail loud, not silent)."""
    if not texts:
        return []
    if EMBED_BACKEND == "fastembed":
        return [list(map(float, v)) for v in _fastembed_model().embed(texts)]
    return _ollama_embed_batch(texts)


def embed(text: str) -> list[float]:
    """Embed one string (used for the search query)."""
    return embed_batch([text])[0]


# ---------------------------------------------------------------------------
# EmbeddingGemma-2 task-instruction prefixes. The model card (huggingface/google/
# embeddinggemma-2, "1. Task Instruction Prefixes") states EmbeddingGemma 2 "is
# trained with short task instruction prefixes prepended to text inputs. Using the
# right prefix improves quality; omitting it still works but reduces precision."
# Asymmetric retrieval pairs a QUERY prefix with a DOCUMENT prefix; a document with
# a real title is formatted `title: {title} | text: {content}`.
#
# This is a property of the model, not of the retriever, so it is gated on the
# configured EMBED_MODEL: any other embedder (mpnet included) gets the text
# unchanged. Index and query must use the same convention -- mixing prefixed
# queries with unprefixed documents degrades rankings SILENTLY, the same failure
# class as the fastembed pooling pin above. Measured on this catalogue (30 graded
# probes, installed pool): prefixes raise recall@1 0.267 -> 0.433 and NDCG@6
# 0.325 -> 0.466. Trial artifacts: ~/.cache/skill-search/trials/eg2-prefix-261024/.
# ---------------------------------------------------------------------------
_QUERY_PREFIX = "task: search result | query: {}"


def _eg2() -> bool:
    """True when the configured embedder is an EmbeddingGemma model."""
    return "embeddinggemma" in EMBED_MODEL.lower()


def _doc_embed_text(text: str) -> str:
    """Titled-document form. `_skill_text` is `name\\ndescription\\nbody`, so line 1
    is the title and everything after it is the content."""
    if not _eg2():
        return text
    nl = text.find("\n")
    title = text[:nl] if nl >= 0 else text
    rest = text[nl + 1:] if nl >= 0 else ""
    return f"title: {title} | text: {rest}"


def _trigger_embed_text(name: str, phrase: str) -> str:
    """A trigger phrase is a corpus item belonging to `name`, so it takes the same
    titled-document form as its base point. Putting it in query space instead was
    measured WORSE than no prefix at all (recall@1 0.233 vs 0.267)."""
    if not _eg2():
        return phrase
    return f"title: {name} | text: {phrase}"


def _query_embed_text(query: str) -> str:
    if not _eg2():
        return query
    return _QUERY_PREFIX.format(query)


# Query vectors come from the index owner's warm model when it serves THIS model, so the
# machine holds one model copy instead of one per MCP server; otherwise the in-process
# model, as before. Reindex keeps embedding in-process (tens of thousands of texts).
EMBED_BASE = (f"http://{os.environ.get('EMBED_SHIM_HOST', '127.0.0.1')}:"
              f"{ports.embed_port(default=6363)}")
_owner_ok = False            # set once the embed service has named this engine's model


def _owner_serves_model() -> bool:
    global _owner_ok
    if not _owner_ok:
        try:
            with urllib.request.urlopen(EMBED_BASE + "/health", timeout=1.0) as r:
                _owner_ok = json.loads(r.read()).get("model") == EMBED_MODEL
        except Exception:
            pass
    return _owner_ok


def _owner_embed(text: str) -> list[float]:
    req = urllib.request.Request(EMBED_BASE + "/embed", data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5.0) as r:
        return json.loads(r.read())["vector"]


def _store_answers() -> bool:
    try:
        with urllib.request.urlopen(QDRANT_URL.rstrip("/") + "/", timeout=1.0):
            return True
    except Exception:            # refused, or 503 while an index owner loads
        return False


def embed_queries(texts: list[str]) -> list[list[float]]:
    """Query vectors: the owner's /embed when it serves this model, else in-process.
    When the store is down as well there is nothing to search, so no model is loaded."""
    texts = [_query_embed_text(t) for t in texts]
    if EMBED_BACKEND == "fastembed":
        if _owner_serves_model():
            try:
                return [_owner_embed(t) for t in texts]
            except Exception:
                pass
        if not _store_answers():
            raise RuntimeError(f"vector store at {QDRANT_URL} is not answering")
    return embed_batch(texts)


_vsize = None


def vector_size() -> int:
    """Embedding dimension. Probed from the live backend unless pinned via
    SKILL_VECTOR_SIZE — so switching backends can't silently mismatch the
    collection's configured size."""
    global _vsize
    if _vsize is None:
        env = os.environ.get("SKILL_VECTOR_SIZE")
        _vsize = int(env) if env else len(embed_queries(["dimension probe"])[0])
    return _vsize


# ---------------------------------------------------------------------------
# Indexing helpers. Skill parsing/discovery lives in skills_discovery.py so the
# index and the budget-override generator can never drift to different sets.
# ---------------------------------------------------------------------------
def _point_id(name: str) -> str:
    """Stable Qdrant point id from skill name (so reindex upserts, not dupes).
    Qdrant requires a UUID or u64 — md5 of the name gives a deterministic UUID."""
    return str(uuid.UUID(hashlib.md5(name.encode()).hexdigest()))


def _content_hash(text: str) -> str:
    """Hash of the exact text we embed — lets reindex skip unchanged skills."""
    return hashlib.md5(text.encode()).hexdigest()


# Trigger-phrase derivation for the multi-vector layer. MIRRORS scripts/build_triggers.py
# split_phrases (kept in sync by hand so the vendored package stays self-contained — no
# cross-dependency on scripts/). Splits a skill description into intent-bearing phrases.
_SPLIT_RE = re.compile(r"(?:[.;!?]\s+|\s+[—–]\s+|\n+|^\s*[-*•]\s+)", re.MULTILINE)
_LABEL_RE = re.compile(r"^\s*(triggers?|examples?|use when|also use|use this skill)\b[:\-]?\s*", re.I)
_WS_RE = re.compile(r"\s+")
_TRIG_MAX = int(os.environ.get("TRIGGERS_MAX", "12"))
_TRIG_MIN_WORDS, _TRIG_MIN_CHARS = 3, 12
# ADR-0074: an exclusion sentence must never become a POSITIVE trigger point.
# Reuses skills_discovery._BODY_NEGATIVE_RE's exact pattern (never hand-copied, so the
# two can't drift) plus a "not for" arm the body-side rule never needed: a body
# decision-section's negative line is always verb-first ("do not use"), while a
# description's exclusion is often the noun-phrase form ("Not for casual browsing").
_TRIG_NEGATIVE_RE = re.compile(
    sd._BODY_NEGATIVE_RE.pattern + r"|^[ \t]{0,3}not\s+for\b", re.IGNORECASE)


def _split_phrases(description: str) -> list:
    """Description -> deduped intent-bearing phrases (order-preserving), capped at _TRIG_MAX.

    ADR-0074: under SKILL_DECLARED_TRIGGERS, a phrase matching
    _TRIG_NEGATIVE_RE (an exclusion sentence) is dropped rather than indexed as a
    positive trigger point. The flag OFF keeps the pre-fix behavior byte-identical
    (exclusion sentences included, as measured on 27-65 skills depending on pattern)."""
    if not description:
        return []
    out, seen = [], set()
    for p in _SPLIT_RE.split(description):
        p = _LABEL_RE.sub("", p or "")
        p = _WS_RE.sub(" ", p).strip().strip("\"'`()[]")
        if len(p) < _TRIG_MIN_CHARS or len(p.split()) < _TRIG_MIN_WORDS:
            continue
        if SKILL_DECLARED_TRIGGERS and _TRIG_NEGATIVE_RE.match(p):
            continue
        k = p.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out[:_TRIG_MAX]


_LLM_TRIG_CACHE = None


def _llm_utterance_phrases(name: str) -> list:
    """LLM-utterance trigger phrases for `name` from eval/triggers.json (cached).
    Reads the `llm_triggers.triggers` block (scripts/llm_triggers.py output); [] if
    the file is absent/unreadable or the skill has no llm layer."""
    global _LLM_TRIG_CACHE
    if _LLM_TRIG_CACHE is None:
        try:
            d = json.loads(Path(_LLM_TRIG_PATH).read_text(encoding="utf-8"))
            _LLM_TRIG_CACHE = {
                k: ((v.get("llm_triggers") or {}).get("triggers") or [])
                for k, v in d.items() if isinstance(v, dict)}
        except Exception:
            _LLM_TRIG_CACHE = {}
    return _LLM_TRIG_CACHE.get(name, [])


# Operator-curated trigger phrases: {"<skill>": ["phrase", ...]} in triggers-curated.json beside
# the utterance corpus (no env var of its own). They take the FIRST trigger slots, because each
# is replayed from a real routing miss, not generated. Keys starting "_" are documentation.
# Capped and filtered like any trigger; a malformed file writes one stderr line (it lands in the
# detached reindex log) and the layer is simply off — a broken file must never fail a reindex.
# Read once per build_index (reset at its top), so an edit applies on the next reindex.
_CURATED_TRIG_PATH = Path(_LLM_TRIG_PATH).parent / "triggers-curated.json"
_CURATED_TRIG_CACHE = None
_CURATED_MAX_CHARS = 200


def _load_curated() -> dict:
    out: dict = {}
    try:
        if not _CURATED_TRIG_PATH.exists():
            return out
        data = json.loads(_CURATED_TRIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("top level is not an object")
        for name, phrases in data.items():
            if str(name).startswith("_"):
                continue
            if not isinstance(phrases, list):
                raise ValueError(f"{name}: phrases are not a list")
            keep = []
            for p in phrases:
                if not isinstance(p, str):
                    continue
                p = _WS_RE.sub(" ", p).strip()
                if (_TRIG_MIN_CHARS <= len(p) <= _CURATED_MAX_CHARS
                        and len(p.split()) >= _TRIG_MIN_WORDS):
                    keep.append(p)
            out[str(name)] = keep[:_TRIG_MAX]
        return out
    except Exception as e:
        print(f"skill-search: triggers-curated.json unreadable ({type(e).__name__}) — "
              "curated layer off", file=sys.stderr)
        return {}


def _curated_phrases(name: str) -> list:
    global _CURATED_TRIG_CACHE
    if not isinstance(_CURATED_TRIG_CACHE, dict):
        _CURATED_TRIG_CACHE = _load_curated()
    return list(_CURATED_TRIG_CACHE.get(name, []))


# ADR-0074: a genuinely LIST-shaped when_to_use qualifies for its own declared
# trigger phrases only when it looks like a set of short trigger conditions, not a body
# outline in disguise — at least this many items, whose typical (median) length is at
# most this many words. DECLARED_TRIG_MAX is the layer's own budget (see _trigger_phrases).
DECLARED_TRIG_MAX = 8
_DECLARED_MIN_ITEMS = 3
_DECLARED_MEDIAN_MAX_WORDS = 5
_DECLARED_MIN_WORDS = 2


def _declared_trigger_phrases(s: dict) -> list:
    """ADR-0074: promote a genuinely LIST-shaped when_to_use into its own
    trigger phrases. `s["when_to_use_items"]` is set ONLY when skills_discovery.parse_skill
    parsed a real YAML block sequence (never prose, never a comma inside a sentence) —
    this function applies the count/length qualifying rule on top of that structural
    test: at least _DECLARED_MIN_ITEMS items, median length at most
    _DECLARED_MEDIAN_MAX_WORDS words (a short bullet list of long sentences is a body
    outline, not trigger phrases). Each qualifying item is whitespace-normalized, kept
    only at _DECLARED_MIN_WORDS words or more, order preserved, case-insensitively
    deduped, and capped at DECLARED_TRIG_MAX. [] when SKILL_DECLARED_TRIGGERS is off,
    the field is absent/empty, or the shape doesn't qualify."""
    if not SKILL_DECLARED_TRIGGERS:
        return []
    items = s.get("when_to_use_items") or []
    if len(items) < _DECLARED_MIN_ITEMS:
        return []
    if statistics.median([len(it.split()) for it in items]) > _DECLARED_MEDIAN_MAX_WORDS:
        return []
    out, seen = [], set()
    for it in items:
        p = _WS_RE.sub(" ", it).strip()
        if len(p.split()) < _DECLARED_MIN_WORDS:
            continue
        k = p.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out[:DECLARED_TRIG_MAX]


def _trigger_phrases(s: dict) -> list:
    """Trigger-point phrases for one skill, deduped (case-insensitive) and capped
    COMBINED at _TRIG_MAX. Sources in QUALITY order: operator-curated phrases FIRST
    (triggers-curated.json, replayed routing misses), then (if SKILL_LLM_TRIGGERS) the
    offline-generated utterance triggers, then description-derived, then (if
    SKILL_BODY_TRIGGERS) body-derived. Utterances-first means the best phrases win
    the capped slots; the cap keeps per-skill growth bounded (raise TRIGGERS_MAX to
    add slots rather than evict). TOTAL point count still rises because most skills
    left description slots empty. Flags default OFF/prior — byte-identical to before
    when unset.

    ADR-0074: declared list-form when_to_use phrases (_declared_trigger_phrases)
    get their OWN budget, DECLARED_TRIG_MAX, added AFTER the base layer above is already
    capped at _TRIG_MAX — so they can only ADD new trigger points, never evict a
    curated/LLM/description/body slot that already claimed a place."""
    phrases, seen = [], set()

    def _add(src):
        for p in src:
            k = p.lower()
            if k not in seen:
                seen.add(k)
                phrases.append(p)

    _add(_curated_phrases(s["name"]))
    if SKILL_LLM_TRIGGERS:
        _add(_llm_utterance_phrases(s["name"]))
    _add(_split_phrases(s["description"]))
    if SKILL_BODY_TRIGGERS:
        _add(_split_phrases("\n".join(s.get("body_triggers") or [])))
    phrases = phrases[:_TRIG_MAX]
    seen = {p.lower() for p in phrases}   # re-sync after the base layer's own cap
    _add(_declared_trigger_phrases(s))
    return phrases


def _skill_text(s: dict) -> str:
    """The text we embed: name + description + body (meaning, not just name)."""
    return f"{s['name']}\n{s['description']}\n{s['body']}"


def _collection_dim() -> int | None:
    """Vector size the existing collection was created with, or None if absent.
    Used to catch an embedder swap (different dim) before it corrupts the index."""
    try:
        vectors = _qdrant.collection_info(COLLECTION)["config"]["params"]["vectors"]
        if isinstance(vectors.get("size"), int):     # unnamed single vector
            return vectors["size"]
        if vectors:                                  # named vectors
            return next(iter(vectors.values())).get("size")
    except Exception:
        return None
    return None


def _ensure_collection() -> None:
    # No payload-index call: the index owner searches exactly without indexes, and an
    # existing Qdrant collection keeps the keyword indexes it already has.
    if _qdrant.collection_info(COLLECTION) is None:
        _qdrant.create_collection(COLLECTION, vector_size())


def _payload_digest(payload: dict) -> str:
    """Fingerprint of everything one point's payload says, key order aside."""
    return hashlib.md5(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _existing_points() -> dict[str, tuple]:
    """Map point-id -> (content_hash, scope, provenance, payload digest) for everything
    indexed. The hash decides what needs re-embedding; the scope decides what this process
    is allowed to delete; the provenance says WHICH embedder built that vector (ADR-0098);
    the digest catches a payload field that moved while those three stood still.
    Legacy points predating scope tagging carry scope=None, and every point written before
    ADR-0098 carries provenance=None.

    The whole payload is read and reduced to its digest here, page by page, so the full
    payloads of ~47k points are never held at once."""
    existing: dict[str, tuple] = {}
    if _qdrant.collection_info(COLLECTION) is None:
        return existing
    offset = None
    while True:
        points, offset = _qdrant.scroll(COLLECTION, limit=256, offset=offset)
        for p in points:
            pl = p.get("payload") or {}
            existing[str(p["id"])] = (pl.get("content_hash"), pl.get("scope"),
                                      pl.get("provenance"), _payload_digest(pl))
        if offset is None:
            break
    return existing


def _point_changed(stored: tuple | None, want_hash: str, want_scope: str,
                   want_provenance: str, want_payload: dict | None = None) -> bool:
    """Rewrite a point when the text changed, the owning scope changed, the stored vector
    was built by a different embedder, OR any other payload field no longer matches.

    The scope arm migrates legacy scope-less points onto the scoped payload; without it an
    unchanged description would keep its scope-less payload forever and be filtered out of
    every search. The provenance arm is the same idea for the embedder (ADR-0098): a point
    with no stamp predates the field and is re-embedded once, and a point stamped by another
    embedder is re-embedded because its vector is no longer comparable to this one. That is
    what makes an embedder swap an ordinary content change rather than a migration verb.

    The payload arm covers what `content_hash` does not hash. A base point's `path` moves
    when a plugin update puts a byte-identical SKILL.md in a new version folder; a trigger
    point's hash covers only its own phrase, yet the point carries the skill's
    `description`, which search returns from whichever point ranks best. Neither moved the
    three fields above, so those payloads stayed stale for good (measured on the live index
    2026-12-08: 63 plugin base points on a deleted version folder, 250 trigger points with a
    description their own base point no longer had)."""
    if stored is None:
        return True
    if stored[0] != want_hash or stored[1] != want_scope or stored[2] != want_provenance:
        return True
    return want_payload is not None and stored[3] != _payload_digest(want_payload)


def _prunable(existing: dict[str, tuple], desired: dict, visible: set[str]) -> list[str]:
    """Point-ids this process may delete: gone from disk AND owned by a scope we
    can see. A point in another session's project scope is invisible here — it is
    'not mine', not 'deleted'. Legacy scope-less points stay prunable so the
    migration can clear them."""
    return [pid for pid, stored in existing.items()
            if pid not in desired and (stored[1] is None or stored[1] in visible)]


def _scope_filter(project_names: list[str] | None = None):
    """Restrict a query to scopes this session owns (plus shared-kit project twins).
    `scope is null` keeps legacy points searchable in the window between deploying this code
    and reindexing."""
    vis = sd.visible_scopes()
    should = [
        *[{"key": "scope", "match": {"value": s}} for s in sorted(vis)],
        {"is_null": {"key": "scope"}},
    ]
    names = sd.local_project_skill_names() if project_names is None else project_names
    if names:
        should.append({
            "must": [
                {"key": "name", "match": {"any": list(names)}},
                {"must_not": [{"key": "tier", "match": {"value": "external"}}]},
            ]
        })
    return {"should": should}


def _installed_only_filter() -> dict:
    """Complement rule: _scope_filter plus `must_not tier=external`, the SAME clause the
    enforcer's `_retrieve` uses. A separate query filtered this way guarantees the true
    installed top always surfaces, instead of competing for the same TOP_K slots as
    every external row in one mixed-tier query (a handful of strong externals could
    otherwise fill all of search_skills' TOP_K slots and drop the one relevant
    installed row entirely)."""
    f = _scope_filter()
    f["must_not"] = [{"key": "tier", "match": {"value": "external"}}]
    return f


def _external_only_filter() -> dict:
    """Complement rule: _scope_filter plus `must tier=external`, mirroring the enforcer's
    `_retrieve_external`. A separate query, so external rows can never physically
    displace an installed row out of the installed-only query's own result window."""
    f = _scope_filter()
    f["must"] = [{"key": "tier", "match": {"value": "external"}}]
    return f


def _arrange_tiers(installed_rows: list, external_rows: list, top_k: int) -> list:
    """The conditional installed/external complement rule: a per-row merge, not a single installed-top
    threshold. An installed row is placed ahead of an external row only when
    `installed.score >= external.score - EXTERNAL_MARGIN`; otherwise the external keeps
    its place. Both tiers are expected to already be fused/ranked (score descending)
    before this function runs — it only arranges the two tiers, never re-fuses within one.

    Comparing only the current HEAD of each tier at every step is equivalent to checking
    every pair, given that ordering: if the best remaining installed row clears the margin
    against the best remaining external row (the hardest one to clear, since every other
    remaining external scores no higher), it clears the margin against every lower-scoring
    external row too; if it does not, no lower-scoring installed row can either, so the
    external row is emitted and the comparison retries against the next (lower-scoring,
    easier to clear) external row."""
    out, i, e = [], 0, 0
    while i < len(installed_rows) and e < len(external_rows) and len(out) < top_k:
        if installed_rows[i]["score"] >= external_rows[e]["score"] - EXTERNAL_MARGIN:
            out.append(installed_rows[i]); i += 1
        else:
            out.append(external_rows[e]); e += 1
    out += installed_rows[i:]
    out += external_rows[e:]
    return out[:top_k]


# ---------------------------------------------------------------------------
# Index build: INCREMENTAL by default. Only new/changed skills are embedded;
# points for deleted skills are removed. force=True does a clean full rebuild.
# ---------------------------------------------------------------------------
def build_index(force: bool = False) -> dict:
    global _CURATED_TRIG_CACHE, _LLM_TRIG_CACHE
    _CURATED_TRIG_CACHE = None          # re-read the operator's curated phrases every build
    _LLM_TRIG_CACHE = None              # ...and the utterance corpus: an in-process reindex must not embed a stale one
    skills = discover_skills()

    # Desired end state: point-id -> (text-to-embed, content_hash, payload).
    # Each skill gets ONE base point (name+desc+body); with MULTIVECTOR on it also gets one
    # TRIGGER point per intent phrase from its description and (SKILL_BODY_TRIGGERS) its
    # body's labeled decision-sections, MAX-pooled at query time via group_by name. Stable
    # per-(skill, slot) ids keep reindex incremental and reindex-safe (a plain reindex
    # maintains the trigger layer — no separate overlay/reapply needed).
    # `provenance` is stamped further down: it needs the embedder, and the delete must not.
    desired: dict[str, tuple] = {}
    for s in skills:
        text = _doc_embed_text(_skill_text(s))
        h = _content_hash(text)
        scope = s.get("scope", "personal")
        # ADR-0031: catalog points carry tier=external so the per-turn enforcer can
        # exclude them with ONE must_not condition (search-only tier) without
        # enumerating aliases. On every point (base + trigger) — the enforcer's
        # group_by query scores whichever point ranks best.
        tier = {"tier": "external"} if scope.startswith("catalog:") else {}
        # Account-synced skills carry their manifest provenance (anthropic vs user/org-authored).
        synced = dict(s.get("synced_meta") or {}) if scope == "claude-synced" else {}
        desired[_point_id(s["name"])] = (text, h, {
            "name": s["name"], "description": s["description"],
            "path": s["path"], "content_hash": h, "kind": "base", "scope": scope,
            **tier, **synced})
        if MULTIVECTOR:
            for i, ph in enumerate(_trigger_phrases(s)):
                ph = _trigger_embed_text(s["name"], ph)
                ph_h = _content_hash(ph)
                desired[_point_id(f"{s['name']}::trig::{i}")] = (ph, ph_h, {
                    "name": s["name"], "description": s["description"],
                    "content_hash": ph_h, "kind": "trigger", "scope": scope,
                    **tier})

    # --- Phase 1, no embedder: read what is stored and delete what is gone. -----------------
    # Delete FIRST. Nothing above or in this phase asks the embedder for anything, so a
    # skill deleted from disk leaves the index even when the embedder host is unreachable,
    # in a fresh process too (which is how `--reindex`, `doctor --fix` and the session-start
    # reindex run). The vector size and the embed identity are asked for only after it.
    if force:
        # A rebuild drops the collection, so here the embedder is asked BEFORE anything is
        # touched: with it down there would be nothing to put back.
        vector_size()
        if _qdrant.collection_info(COLLECTION) is not None:
            _qdrant.delete_collection(COLLECTION)
    existing = {} if force else _existing_points()
    # Delete what's gone (incl. orphaned trigger slots when a description shortens, and ALL
    # triggers if MULTIVECTOR is turned off) — but ONLY within the scopes this session owns:
    # every session shares this collection, and another session's project skills
    # are invisible here, not deleted.
    # ...plus the scopes nobody can own any more (a catalog alias the operator removed, a
    # project folder that was deleted): invisible to every session, so the visible-scope
    # rule above would keep their points forever.
    prune_scopes = sd.visible_scopes()
    prune_scopes |= sd.orphaned_scopes({stored[1] for stored in existing.values()} - prune_scopes,
                                       _read_project_volumes())
    # ADR-0102: a pstack-orca pass that yielded nothing is a resolver outage, not a removal (the
    # resolver can fail between two reads of one build), so its points stay.
    if (pstack_orca.ENABLED and pstack_orca.ALIAS not in sd.catalog_roots()
            and all(d[2]["scope"] != pstack_orca.SCOPE for d in desired.values())):
        prune_scopes.discard(pstack_orca.SCOPE)
    removed = _prunable(existing, desired, prune_scopes)
    _record_project_volumes({d[2]["scope"] for d in desired.values()})
    if removed:
        _qdrant.delete_points(COLLECTION, removed)

    # --- Phase 2, needs the embedder. ------------------------------------------------------
    # Guard the embedder-swap footgun: a collection built at one dimension can't
    # take vectors of another. Tell the user to rebuild instead of failing cryptically.
    cdim = _collection_dim()
    if cdim is not None and cdim != vector_size():
        raise RuntimeError(
            f"embedding dimension changed ({cdim} -> {vector_size()}); the index "
            f"was built with a different embedder. Rerun with force=True (--rebuild).")
    _ensure_collection()

    # One token per build, stamped on every point this build writes (ADR-0098).
    identity = current_embed_identity()
    for _text, _hash, payload in desired.values():
        payload["provenance"] = identity
    # Embed only what's new or whose text, scope, embedder or payload changed.
    changed = [(pid, d) for pid, d in desired.items()
               if _point_changed(existing.get(pid), d[1], d[2]["scope"], identity, d[2])]

    # Embed AND upsert per chunk — upserting all points in one call overflows Qdrant's
    # 33MB request limit once the multi-vector layer pushes the point count into the thousands.
    for i in range(0, len(changed), EMBED_BATCH):
        chunk = changed[i:i + EMBED_BATCH]
        vecs = embed_batch([d[0] for _, d in chunk])
        pts = [{"id": pid, "vector": list(vec), "payload": payload}
               for (pid, (_text, _h, payload)), vec in zip(chunk, vecs)]
        _qdrant.upsert(COLLECTION, pts)

    n_skills = len({d[2]["name"] for d in desired.values()})
    _write_next_skills_sidecar(skills)   # ADR-0029: unconditional, per-scope merge
    _write_manifest(n_skills)
    result = {"indexed": n_skills, "points": len(desired), "embedded": len(changed),
              "deleted": len(removed), "skipped": len(desired) - len(changed)}
    _launch_findability_sweep(result["embedded"], result["deleted"])
    return result


def _launch_findability_sweep(embedded: int, deleted: int) -> None:
    """ADR-0074 findability ratchet (design.md D): fire the sweep ONLY when this build
    actually changed the indexed set — an unchanged index has nothing new to probe.
    Detached (start_new_session=True) so it outlives the caller's own process, stdio
    silenced (the sweep script owns its own logging), and run from a FIXED cwd (the
    operator's home, never the caller's project dir) so the harness view it probes
    never depends on which project triggered this particular reindex. Every reindex
    path converges here through build_index. SKILL_FINDABILITY=0 disables it; any
    failure to launch is swallowed — a telemetry sweep must never fail a reindex."""
    if embedded <= 0 and deleted <= 0:
        return
    if not SKILL_FINDABILITY:
        return
    try:
        subprocess.Popen(
            [sys.executable, "-m", "skill_search.findability", "--sweep"],
            cwd=str(Path.home()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


def _indexed_names(project_names: list[str] | None = None) -> set[str]:
    """Names indexed AND visible to this session.

    Scope-filtered on purpose: the collection is shared across sessions, so an
    unfiltered count diffed against this session's CWD-scoped disk view reported
    another project's skills as 'dark' (and this project's as 'stale') — a false
    alarm that invited a destructive reindex."""
    names: set[str] = set()
    offset = None
    flt = _scope_filter(project_names=project_names)
    while True:
        points, offset = _qdrant.scroll(
            COLLECTION, limit=256, with_payload=["name"], offset=offset, filter=flt)
        names.update((p.get("payload") or {}).get("name") for p in points)
        if offset is None:
            break
    return names


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------
# Row provenance. The server cannot know which harness launched it (Claude Code, OMP and ZCode
# spawn it from one plugin .mcp.json whose env carries no harness key), so a row states only
# facts the server holds: `origin` = the harness family whose skill roots hold the indexed copy,
# and `disabled_in` = harnesses whose settings positively switch the skill's plugin off. It never
# carries a slash `command`: that would claim an invocability only the agent's own harness knows.
# SKILL_ROW_ORIGIN=0 (read per call) restores the pre-provenance row shape exactly.
_ORIGIN_HEADS = {"personal": "claude", "plugin": "claude", "project": "claude",
                 "codex": "codex", "commandcode": "commandcode", "omp": "omp", "zcode": "zcode",
                 "dsh": "dsh", "cline": "cline", "opencode": "opencode",
                 "hermes": "hermes", "orca": "orca", "pi": "pi"}
ROW_NOTE = ("origin = which harness's skill roots hold the indexed copy. Invoke a hit by name only "
            "if your harness lists it; otherwise load it with get_skill(name) and follow its "
            "SKILL.md inline — unless disabled_in names your harness or your harness has it "
            "switched off: then it is not a hit.")


def _row_origin_on() -> bool:
    return os.environ.get("SKILL_ROW_ORIGIN", "1") != "0"


def _origin_head(scope: str) -> str:
    return scope.split(":", 1)[0].split("-", 1)[0]


def _origin(scope: str) -> str:
    """Harness family for a point scope. Unknown or empty -> 'claude', the scope-less legacy
    default; the drift test keeps every visible scope mapped explicitly."""
    if scope == "claude-synced":
        return "claude-synced"
    return _ORIGIN_HEADS.get(_origin_head(scope), "claude")


def _claude_disabled_plugin_ids() -> set:
    """Plugin ids INSTALLED for Claude Code whose every installed `<id>@<marketplace>` key is
    switched off in the merged settings layers (user -> <cwd>/.claude/settings.json ->
    <cwd>/.claude/settings.local.json, later wins per key). The same rule the per-turn hook uses
    to decide invocability, so a row is never marked off for a plugin Claude can run: an id with
    any installed key still on is on; an id with no installed key gives no signal; an unreadable
    registry gives no signal. Never mark on missing knowledge."""
    installed = sd._read_json(sd.INSTALLED_PLUGINS_JSON)
    plugins = installed.get("plugins") if isinstance(installed, dict) else None
    if not isinstance(plugins, dict):
        return set()
    off_by_key: dict = {}
    try:
        layers = (sd.CLAUDE_SETTINGS_JSON, Path.cwd() / ".claude" / "settings.json",
                  Path.cwd() / ".claude" / "settings.local.json")
    except OSError:
        return set()
    for f in layers:
        data = sd._read_json(f)
        ep = data.get("enabledPlugins") if isinstance(data, dict) else None
        if isinstance(ep, dict):
            off_by_key.update({str(k): not bool(v) for k, v in ep.items()})
    on, off = set(), set()
    for key, entries in plugins.items():
        pid = str(key).split("@", 1)[0]
        all_entries_off = (isinstance(entries, list) and entries and all(
            isinstance(e, dict) and e.get("enabled") is False for e in entries))
        (off if off_by_key.get(str(key), False) or all_entries_off else on).add(pid)
    return off - on


# Account-synced skills load only in Claude Code; every other harness is named so rule 5 and
# the response note keep them out of harnesses that would read their bodies unsanitized.
_SYNCED_ONLY_IN = ["codex", "commandcode", "omp", "zcode", "dsh", "cline"]


def _fuse_ranked(group_lists: list, top_k: int, with_paths: bool = False) -> list:
    """MAX-pool skills across one or more query result sets: each skill keeps its
    single BEST score across all queries, then return the fused top-k by score.
    One query angle can bury the precise skill below the cut; fusing several
    angles lifts it. With a single query this is identical to the old top-k.

    ADR-0031: a hit from a `catalog:<alias>` scope is an EXTERNAL skill — merged
    into the same ranking (no artificial tier inside the list) but marked with
    provenance and the read-inline consumption note, because the Skill tool
    cannot invoke it; `get_skill(name)` returns its full body.

    ADR-0049: `with_paths=True` also carries the payload's body path on INSTALLED
    rows (the consult analyst deep-reads via Read). Default False keeps the
    search_skills row shape byte-identical."""
    best: dict = {}  # name -> (score, description, scope, path)
    for groups in group_lists:
        for g in groups:
            if not g.get("hits"):
                continue
            h = g["hits"][0]
            pl = h.get("payload") or {}
            name = pl.get("name", g.get("id"))
            if name not in best or h["score"] > best[name][0]:
                best[name] = (h["score"], pl.get("description", ""),
                              pl.get("scope") or "", pl.get("path") or "")
    ranked = sorted(best.items(), key=lambda kv: kv[1][0], reverse=True)[:top_k]
    provenance = _row_origin_on()
    disabled = _claude_disabled_plugin_ids() if provenance else set()
    out = []
    for n, (s, d, scope, path) in ranked:
        row = {"name": n, "command": f"/{n}", "description": d, "score": round(s, 4)}
        if scope.startswith("catalog:"):
            row.pop("command")           # not a slash command — it is not installed
            row["external"] = scope.split(":", 1)[1]
            row["note"] = ("external catalog skill — NOT installed; consume by "
                           f"get_skill(\"{n}\") and follow its SKILL.md inline")
        else:
            if provenance:
                row.pop("command")
                row["origin"] = _origin(scope)
                if scope == "claude-synced":
                    row["disabled_in"] = list(_SYNCED_ONLY_IN)
                elif ":" in n and n.split(":", 1)[0] in disabled:
                    row["disabled_in"] = ["claude"]
            if with_paths and path:
                row["path"] = path
        out.append(row)
    return out


def _rrf_order(group_lists: list, k: int) -> list:
    """Skill names in reciprocal-rank-fusion order (consult sieve only). A skill's rank in
    one list is its 1-based position among that list's groups that carry hits; its fused
    value is the sum of 1/(k+rank) over the lists it appears in. Ties break on the best raw
    score, then the name. `_fuse_ranked` (MAX pool) is untouched."""
    fused: dict = {}
    best: dict = {}
    for groups in group_lists:
        rank = 0
        seen: set = set()
        for g in groups:
            if not g.get("hits"):
                continue
            h = g["hits"][0]
            name = (h.get("payload") or {}).get("name", g.get("id"))
            if name in seen:
                continue
            seen.add(name)
            rank += 1
            fused[name] = fused.get(name, 0.0) + 1.0 / (k + rank)
            if name not in best or h["score"] > best[name]:
                best[name] = h["score"]
    return sorted(fused, key=lambda n: (-fused[n], -best[n], n))


def _consult_tier_rows(group_lists: list, n: int, rrf: bool) -> list:
    """Up to `n` sieve rows from one set of group lists, MAX-ordered (today's behaviour)
    or RRF-ordered. Each row's `score` stays its best raw score either way."""
    if not rrf:
        return _fuse_ranked(group_lists, n, with_paths=True)
    names = {(g["hits"][0].get("payload") or {}).get("name", g.get("id"))
             for groups in group_lists for g in groups if g.get("hits")}
    by_name = {r["name"]: r for r in _fuse_ranked(group_lists, max(1, len(names)), with_paths=True)}
    return [by_name[nm] for nm in _rrf_order(group_lists, CONSULT_RRF_K) if nm in by_name][:n]


@mcp.tool()
def search_skills(query: str, extra_queries: list[str] | None = None,
                  bot: str | None = None) -> str:
    """Find skills relevant to a task by SEMANTIC match over full descriptions.
    Returns ranked {name, description, score, origin, disabled_in?} plus one `note`:
    invoke a hit by the name your harness lists; a hit it does not list is loaded
    with get_skill(name) and followed inline, unless it is switched off for you.

    Query by INTENT + DOMAIN TERMS, not the raw user sentence. For best recall,
    pass 2-3 varied phrasings of the same need in `extra_queries` — the server
    embeds every phrasing and scores each skill by its single best-matching
    phrasing across all of them (MAX-pool over the query union), so a skill a
    single phrasing would bury still surfaces.

    Optional `bot` (e.g. `"r-d"`, `"builder"`, `"butler"`) enables Orca per-bot
    role-aware ranking using that bot's role profile and installed skills.

    Complement rule: an installed row is placed ahead of an external row only when its score
    is within EXTERNAL_MARGIN of that external's; a clearly better external (by more
    than the margin) keeps its place, still marked external."""
    # group_by name + group_size=1 keeps each skill's single BEST point (on the
    # multi-vector index, its best-matching phrase point — the recall lever).
    # A blank phrasing still embeds to some vector, and its nearest neighbours would come
    # back ranked and scored like an answer. Drop blanks; with nothing left, say so.
    queries = [q for q in [query, *(extra_queries or [])] if q and q.strip()]
    if not queries:
        return json.dumps({"error": "query must carry at least one non-empty phrasing "
                                    "(intent + domain terms)"})
    active_bot = orca_bots.infer_bot(bot)
    if active_bot and (
        os.environ.get("SKILL_ORCA_STRICT_OPTION_B", "0") == "1"
        or os.environ.get("SKILL_CONCIERGE_HARNESS", "").strip().lower() in ("orca", "agy", "antigravity", "pi")
    ):
        ok_m, msg_m = orca_bots.validate_option_b_model(EMBED_MODEL)
        if not ok_m:
            return json.dumps({"error": f"Orca Option B embedding policy violation: {msg_m}"})
    fetch_k = max(TOP_K * 3, 18) if active_bot else TOP_K
    vectors = embed_queries(queries)
    if _search_complement_on():
        # Complement rule: a SEPARATE installed-only query alongside the external-only one
        # (never one mixed-tier query filtered post-hoc) — otherwise all TOP_K slots of
        # a single query could fill with externals before the installed top is even
        # seen. Each tier is fused on its own via _fuse_ranked, then arranged.
        installed_lists = [_qdrant.query_groups(COLLECTION, qv, group_by="name",
                                                limit=fetch_k, filter=_installed_only_filter())
                           for qv in vectors]
        external_lists = [_qdrant.query_groups(COLLECTION, qv, group_by="name",
                                               limit=fetch_k, filter=_external_only_filter())
                          for qv in vectors]
        installed_rows = _fuse_ranked(installed_lists, fetch_k)
        external_rows = _fuse_ranked(external_lists, fetch_k)
        rows = _arrange_tiers(installed_rows, external_rows, fetch_k)
    else:
        scope_filter = _scope_filter()
        group_lists = [
            _qdrant.query_groups(COLLECTION, qv, group_by="name", limit=fetch_k, filter=scope_filter)
            for qv in vectors
        ]
        rows = _fuse_ranked(group_lists, fetch_k)
    rows = [r for r in rows if not _blocked(r.get("name", ""))]
    bot_ctx = None
    if active_bot:
        bot_ctx = orca_bots.load_bot_context(active_bot)
        rows = orca_bots.apply_bot_role_ranking(rows, active_bot)[:TOP_K]
    out = {"query": query, "results": rows}
    if rows and _row_origin_on():
        out["note"] = ROW_NOTE
    if len(queries) > 1:
        out["queries"] = queries
    if bot_ctx:
        out["bot"] = active_bot
        out["bot_profile"] = bot_ctx["profile"]
        out["bot_runtime"] = bot_ctx["runtime"]
        out["embed_model"] = EMBED_MODEL
        out["option_b_compliant"] = orca_bots.validate_option_b_model(EMBED_MODEL)[0]
    # Surface index drift in-band so dark/stale skills don't fail silently.
    warning = _staleness_warning()
    if warning:
        out["warning"] = warning
    return json.dumps(out, indent=2)


@mcp.tool()
def consult_candidates(queries: list[str], top_n: int = 20) -> str:
    """Sieve for the deliberated consult flow (ADR-0049): WIDE semantic recall over
    the whole index — installed AND external-catalog skills as first-class rows —
    with capsule dossiers attached when the corpus covers them.

    Use when composing a deliberated skill-chain recommendation for a task (the
    consult skill's funnel), not for the per-turn quick find (that is
    search_skills). Pass ONE query PER SUB-GOAL, up to 5 (e.g.
    ["author a SKILL.md workflow skill", "extend a python engine with LLM workers",
    "write an ADR"]) — the server MAX-pools every query, so a niche skill that
    serves only one sub-goal still surfaces. top_n widens the cut (default 20,
    clamped to 40).

    Order: best raw score by default, reciprocal rank when SKILL_CONSULT_RRF=1;
    `score` is always the best raw score. When SKILL_CONSULT_SLOTS=1, installed rows
    come first, then externals, counted in `blocks`.

    Returns rows {name, description, score, origin?, disabled_in?, capsule?, path?,
    external?} plus one response `note` on reading origin. Installed rows carry
    `path` (deep-read the body via Read at that path); external rows carry `external` (deep-read via get_skill(name) — the Skill tool cannot invoke
    it); `capsule` is the dossier dict (purpose/capabilities/inputs/outputs/
    avoid_when) when present — an absent capsule degrades to description-only.
    Blocklist-filtered; a staleness warning rides in-band like search_skills."""
    if os.environ.get("SKILL_CONSULT", "1") == "0":
        return json.dumps({"error": "consult layer disabled (SKILL_CONSULT=0)"})
    qs = [q for q in (queries or []) if q and q.strip()][:5]
    if not qs:
        return json.dumps({"error": "queries must carry at least one non-empty "
                                    "sub-goal phrasing"})
    top_n = max(1, min(int(top_n or 20), 40))
    slots, rrf = _consult_slots_on(), _consult_rrf_on()
    blocks = None
    if slots:
        # Installed-only and external-only queries per vector (vectors embedded once);
        # installed rows keep reserved slots, a short tier lends its unused ones.
        vectors = embed_queries(qs)
        inst_lists = [_qdrant.query_groups(COLLECTION, qv, group_by="name", limit=top_n,
                                           filter=_installed_only_filter()) for qv in vectors]
        ext_lists = [_qdrant.query_groups(COLLECTION, qv, group_by="name", limit=top_n,
                                          filter=_external_only_filter()) for qv in vectors]
        inst = _consult_tier_rows(inst_lists, top_n, rrf)
        ext = _consult_tier_rows(ext_lists, top_n, rrf)
        share = max(1, round(CONSULT_INSTALLED_SHARE * top_n))
        n_inst = min(len(inst), max(share, top_n - len(ext)))
        n_ext = min(len(ext), top_n - n_inst)
        inst = [r for r in inst[:n_inst] if not _blocked(r.get("name", ""))]
        ext = [r for r in ext[:n_ext] if not _blocked(r.get("name", ""))]
        rows = inst + ext
        blocks = {"installed": len(inst), "external": len(ext)}
    else:
        scope_filter = _scope_filter()
        group_lists = [
            _qdrant.query_groups(COLLECTION, qv, group_by="name", limit=top_n, filter=scope_filter)
            for qv in embed_queries(qs)
        ]
        rows = [r for r in _consult_tier_rows(group_lists, top_n, rrf)
                if not _blocked(r.get("name", ""))]
    # The winning group hit may be a trigger point whose payload omits `path`
    # (payloads vary per point); the deterministic per-skill id always carries it —
    # same fast path get_skill uses, batched once for all missing rows.
    missing = [r["name"] for r in rows if not r.get("external") and not r.get("path")]
    if missing:
        try:
            recs = _qdrant.retrieve(COLLECTION, [_point_id(n) for n in missing])
            by_name = {(p.get("payload") or {}).get("name"): (p.get("payload") or {}).get("path")
                       for p in recs}
            for r in rows:
                p = by_name.get(r["name"])
                if p:
                    r["path"] = p
        except Exception:
            pass  # analyst falls back to get_skill(name) per row
    caps = _capsules()
    have = 0
    for r in rows:
        c = caps.get(r.get("name", ""))
        if c:
            r["capsule"] = c
            have += 1
    out = {"queries": qs, "results": rows,
           "capsule_coverage": {"have": have, "total": len(rows)}}
    if blocks is not None:
        out["blocks"] = blocks
    if rows and _row_origin_on():
        out["note"] = ROW_NOTE
    warning = _staleness_warning()
    if warning:
        out["warning"] = warning
    return json.dumps(out, indent=2)


_FRONTMATTER_BLOCK = re.compile(r"---\r?\n.*?\r?\n---[ \t]*\r?\n", re.DOTALL)


def _text_with_folder(path: str, materialized_note: str | None = None,
                      folder: Path | None = None, text: str | None = None) -> str:
    """The SKILL.md text with one line, after its frontmatter, naming the skill's folder:
    a caller that reads the body instead of invoking the skill has no other way to resolve
    the files bundled beside it. `text` stands in for the file's own content."""
    text = Path(path).read_text(encoding="utf-8") if text is None else text
    note = (f"> Skill folder: `{folder or Path(path).parent}`. Relative paths in this skill (`scripts/…`, "
            "`references/…`), `${CLAUDE_SKILL_DIR}` and `$SKILL_DIR` mean this folder.\n")
    if materialized_note:
        note += f"> Materialized: {materialized_note}\n"
    head = _FRONTMATTER_BLOCK.match(text)
    cut = head.end() if head else 0
    return f"{text[:cut]}\n{note}\n{text[cut:]}"


def _builtin_pstack(name: str) -> bool:
    """True for a name the built-in pstack-orca source owns (a configured catalogue of that alias
    wins, ADR-0102)."""
    return (name.startswith(f"{pstack_orca.ALIAS}:")
            and pstack_orca.ALIAS not in sd.catalog_roots())


def _pstack_text(name: str, materialize: bool) -> str:
    """ADR-0102: a pstack-orca body, read from the live snapshot under the fleet banner. Never
    from the indexed path (an old snapshot folder can outlive an update), never copied or linked."""
    found = pstack_orca.lookup(name)
    if found is None:
        return json.dumps({"error": f"skill '{name}' is not in the curated pstack-orca set, or "
                                    "the pstack-orca source is unavailable"})
    file, folder = found
    body = pstack_orca.sanitize_body(name, file.read_text(encoding="utf-8"))
    if body is None:
        return json.dumps({"error": f"skill '{name}' is not served: its upstream text changed, "
                                    "so the fleet rewrites (no `Fable` default, no `/tmp`) no "
                                    "longer cover it; update _REWRITES in pstack_orca.py"})
    note = "no: a live read-only source is never copied or linked" if materialize else None
    served = _text_with_folder(str(file), materialized_note=note, folder=folder, text=body)
    return f"{pstack_orca.BANNER}\n\n{served}"


def _blocked_error(name: str) -> str:
    return json.dumps({"error": f"skill '{name}' is on the skill-concierge blocklist "
                                 "(user-disabled). Re-enable: "
                                 "python3 scripts/blocklist.py remove " + name})


def _maybe_materialize(name: str, materialize: bool, target_dir: str | None = None,
                       bot: str | None = None) -> str | None:
    if not materialize:
        return None
    res = sd.materialize_catalog_skill(name, target_dir=target_dir, bot=bot)
    if res.get("status") in ("materialized", "already_materialized"):
        return f"{res['status']} at `{res['target']}`"
    return None


@mcp.tool()
def get_skill(name: str, materialize: bool = False, target_dir: str | None = None,
              bot: str | None = None) -> str:
    """Return the full SKILL.md text for a named skill (explicit deep pull). The text
    names the skill's folder, where its bundled files live. A bare name also finds an
    external-catalogue skill (`demo` -> `<alias>:demo`) when no skill has that exact name.
    Pass `materialize=True` (with optional `bot` or `target_dir`) to symlink an external/
    offloaded skill on demand into ~/.claude/skills/ or an Orca bot."""
    name = name.lstrip("/")
    if _blocked(name):   # ADR-0046: a disabled skill serves no body — search-filter + this
        return _blocked_error(name)
    if _builtin_pstack(name):
        return _pstack_text(name, materialize)
    # Fast path: resolve the file path from the index payload — O(1) lookup,
    # no walking/parsing every SKILL.md on disk.
    try:
        recs = _qdrant.retrieve(COLLECTION, [_point_id(name)])
        if recs:
            pl = recs[0].get("payload") or {}
            path = pl.get("path")
            if path and Path(path).exists():
                mat_note = _maybe_materialize(pl.get("name") or name, materialize,
                                              target_dir=target_dir, bot=bot)
                return _text_with_folder(path, materialized_note=mat_note)
    except Exception:
        pass
    # Fallback: added since last reindex / index unavailable -> walk disk once.
    skills = discover_skills()
    for s in skills:
        if s["name"] == name:
            mat_note = _maybe_materialize(s["name"], materialize, target_dir=target_dir, bot=bot)
            return _text_with_folder(s["path"], materialized_note=mat_note)
    # A skill moved into a catalogue is now `<alias>:<name>`; callers still hold the bare name.
    moved = [] if ":" in name else [
        s for s in skills if str(s.get("scope", "")).startswith("catalog:")
        and (name == s["name"].split(":", 1)[1]
             or (not _builtin_pstack(s["name"]) and name == Path(s["path"]).parent.name))]
    if len(moved) > 1:   # the built-in source never blurs a bare name another catalogue answers
        moved = [s for s in moved if not _builtin_pstack(s["name"])] or moved
    if len(moved) > 1:
        return json.dumps({"error": f"skill '{name}' is in more than one catalogue; ask for one "
                                     "of: " + ", ".join(sorted(s["name"] for s in moved))})
    if moved:
        if _blocked(moved[0]["name"]):
            return _blocked_error(moved[0]["name"])
        if _builtin_pstack(moved[0]["name"]):
            return _pstack_text(moved[0]["name"], materialize)
        mat_note = _maybe_materialize(moved[0]["name"], materialize, target_dir=target_dir, bot=bot)
        return _text_with_folder(moved[0]["path"], materialized_note=mat_note)
    return json.dumps({"error": f"skill '{name}' not found"})


@mcp.tool()
def materialize_skill(name: str, target_dir: str | None = None, bot: str | None = None,
                      mode: str = "symlink") -> str:
    """Materialize an external-catalog / offloaded skill (e.g. `ondemand:foo` or bare `foo`)
    into ~/.claude/skills/, `target_dir`, or an Orca bot (`bot="r-d"`)."""
    name = name.lstrip("/")
    if _blocked(name):
        return _blocked_error(name)
    resolved = sd.resolve_catalog_skill(name)
    if resolved.get("status") == "ok" and _blocked(resolved["name"]):
        return _blocked_error(resolved["name"])
    res = sd.materialize_catalog_skill(name, target_dir=target_dir, bot=bot, mode=mode)
    return json.dumps(res, indent=2)


@mcp.tool()
def reindex(force: bool = False) -> str:
    """Update the semantic index. Incremental by default: only new/changed
    skills are re-embedded and deleted skills are dropped. Pass force=True for
    a full clean rebuild. Run after adding/removing/editing skills."""
    try:
        stats = build_index(force=force)
        return json.dumps({**stats, "collection": COLLECTION})
    finally:
        invalidate_staleness_cache()


def _health() -> dict:
    """Full diagnostic of the retrieval path. Because skills are name-only, a
    silent failure here = skills go dark, so report every degraded dependency
    and the exact dark/stale skills, not just an overall up/down."""
    report: dict = {"status": "ok", "issues": []}

    # Dependency: embedding backend — probe a real embed (the true signal, and
    # backend-agnostic: works for ollama and fastembed alike).
    try:
        dim = len(embed_queries(["health probe"])[0])
        report["embedder"] = {"backend": EMBED_BACKEND, "model": EMBED_MODEL,
                              "reachable": True, "dim": dim}
    except Exception as e:
        report["embedder"] = {"backend": EMBED_BACKEND, "model": EMBED_MODEL,
                              "reachable": False, "error": str(e)}
        report["issues"].append(
            f"embedding backend '{EMBED_BACKEND}' ({EMBED_MODEL}) unavailable")

    # Dependency: Qdrant + the collection, and disk-vs-index drift.
    skills = discover_skills()
    disk_names = {s["name"] for s in skills}
    proj_names = sorted({
        s["name"] for s in skills if sd._project_scope_root(s.get("scope")) is not None
    })
    try:
        indexed = _indexed_names(project_names=proj_names)
        report["qdrant"] = {"store": _STORE, "reachable": True, "indexed": len(indexed)}
        dark = sorted(disk_names - indexed)    # on disk, NOT searchable
        stale = sorted(indexed - disk_names)   # indexed, deleted from disk
        report["disk_skills"] = len(disk_names)
        report["dark_skills"] = dark
        report["stale_points"] = stale
        if dark:
            report["issues"].append(f"{len(dark)} skill(s) on disk but not indexed "
                                    f"(invisible to search) — run reindex()")
        if stale:
            report["issues"].append(f"{len(stale)} indexed skill(s) deleted from disk "
                                    f"(dead results) — run reindex()")
        # Embedder swap guard: collection dim vs what the live backend produces.
        cdim = _collection_dim()
        edim = report["embedder"].get("dim")
        report["qdrant"]["dim"] = cdim
        if cdim and edim and cdim != edim:
            report["issues"].append(
                f"collection built at dim {cdim} but backend '{EMBED_BACKEND}' now "
                f"produces {edim} — embedder changed; run reindex(force=True)/--rebuild")
    except Exception as e:
        report["qdrant"] = {"store": _STORE, "reachable": False, "error": str(e)}
        report["issues"].append(f"qdrant/collection unavailable at {_STORE} "
                                f"('{COLLECTION}') — run reindex()")

    # Embedder provenance (ADR-0098): does the STORED index match the embedder serving
    # queries right now? Asked of the STORE, not of the manifest, because the manifest is
    # per-root while the collection is shared — a manifest can only vouch for the points
    # one root wrote. Counting mismatched stamps covers every scope, including points this
    # process can neither see nor prune.
    #
    # This is the check whose absence let the 2026-11-07 cutover pass: `embedder.reachable`
    # above probes the QUERY backend, so an index built by the previous embedder read as
    # perfectly healthy. Provenance and reachability are different questions.
    #
    # The identity itself needs a live embed in a process that has not cached the vector
    # size (every CLI `--health`), so it is resolved INSIDE the guard: with the embedder
    # down it is unknowable, and reporting that (`current: None`) is the job — raising here
    # killed the whole report with a traceback during the outage it exists to describe.
    current = None
    try:
        current = current_embed_identity()
        total = _qdrant.count(COLLECTION)
        stale = _qdrant.count(COLLECTION, filter={
            "must_not": [{"key": "provenance", "match": {"value": current}}]})
        report["embedder_provenance"] = {
            "current": current, "stale_points": stale,
            "total_points": total, "ok": stale == 0,
        }
        if stale:
            report["issues"].append(
                f"{stale} of {total} indexed points were built by a different embedder than "
                f"the one serving queries — run reindex() (no --rebuild needed: provenance is "
                f"repaired incrementally)")
    except Exception as e:
        report["embedder_provenance"] = {"current": current, "error": str(e)}

    # Freshness: when was the index last built, and has disk changed since?
    # Which build we run is a FACT about this process, true with or without an index, so
    # it is published on every report rather than only when something is wrong. doctor
    # reads it as the yardstick for every live server; making it a drift-only flag would
    # mean the yardstick exists only once drift already does — and would push doctor into
    # re-deriving `_engine_build()`'s rule itself, a second copy free to stop agreeing.
    manifest = _read_manifest()
    report["engine_build"] = {"running": _ENGINE_BUILD, "index_written_by": None}
    if manifest:
        report["indexed_at"] = manifest.get("indexed_at")
        drift = _engine_drift(manifest)
        if drift:
            # Different builds parse skills differently, so the signature comparison is
            # meaningless here — reporting it would be the false 'disk changed' alarm.
            # None, not False: across builds the comparison is UNKNOWABLE, not negative.
            # False would tell every consumer the index matches disk. None reads as falsy
            # for the callers that only gate on it, and stays honest for the rest.
            report["stale"] = None
            report["engine_build"]["index_written_by"] = drift
            # State the OBSERVATION and offer both remedies as alternatives. Which one
            # applies turns on whether any OTHER process is still live on the old build —
            # invisible from here, and the reason `engine_build` is published as data:
            # doctor holds the live-server evidence and renders the decided remedy from it.
            # An earlier version asserted "a live MCP server is on a different build" and
            # "reindexing will not fix it". Both are false in the commoner case, a manifest
            # merely left over from the previous release — which EVERY engine upgrade
            # produces, because changing the engine necessarily changes the build id.
            # "this process", not "this server": _health() is also reached via the CLI
            # `--health` (that is how doctor calls it), where the older build, if any live
            # process really holds it, belongs to some OTHER long-lived server.
            report["issues"].append(
                f"index was built by engine {drift} but this process runs {_ENGINE_BUILD}, so "
                f"disk-vs-index comparison is unavailable — which fix applies turns on whether "
                f"any live server is still on {drift}, invisible from here. Run skill-concierge "
                f"doctor: it holds the live-server records and decides. Do not reindex from an "
                f"MCP server whose own build is what is in question")
        else:
            report["stale"] = _disk_signature() != manifest.get("signature")
            if report["stale"]:
                report["issues"].append("disk changed since last index — run reindex()")
    else:
        borrowed = _newest_foreign_manifest()
        if borrowed is not None:
            # Shared collection, foreign-root freshness: report it as data, not as an issue.
            # `stale` stays None (UNKNOWABLE from this cwd — the borrowed signature belongs
            # to another root), and status stays healthy: "this cwd never wrote a manifest"
            # is not degradation when the machine demonstrably keeps the index fresh.
            m, root_key = borrowed
            report["indexed_at"] = m.get("indexed_at")
            report["stale"] = None
            report["freshness_from"] = root_key
            report["engine_build"]["index_written_by"] = (
                m.get("engine") if m.get("engine") and m.get("engine") != _ENGINE_BUILD else None)
        else:
            report["indexed_at"] = None
            report["issues"].append("no index manifest — never indexed; run reindex()")

    if report["issues"]:
        report["status"] = "degraded"
    return report


@mcp.tool()
def health() -> str:
    """Report retrieval health: embedder/Qdrant reachability, how many skills are
    indexed vs on disk, which skills are DARK (on disk but unsearchable) or stale,
    and whether a reindex is needed. Run this when search results look wrong."""
    return json.dumps(_health(), indent=2)


def main() -> None:
    """Console entry point (`skill-search`). No args -> run the MCP server (stdio);
    `--reindex` incremental (add --force for full rebuild); `--rebuild` full;
    `--health` diagnose (exits non-zero when degraded, for cron/CI)."""
    if "--reindex" in sys.argv or "--rebuild" in sys.argv:
        # One INFO line per store request filled the background reindex logs; keep warnings.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        force = "--rebuild" in sys.argv or "--force" in sys.argv
        print(json.dumps({**build_index(force=force), "collection": COLLECTION}))
    elif "--health" in sys.argv:
        report = _health()
        print(json.dumps(report, indent=2))
        sys.exit(0 if report["status"] == "ok" else 1)
    else:
        _record_server_build()      # only the long-lived path: CLI pids die immediately
        mcp.run()


if __name__ == "__main__":
    main()
