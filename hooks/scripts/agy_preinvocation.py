#!/usr/bin/env python3
"""Antigravity (agy) PreInvocation hook — lightweight off-core skill hints.

Fires strictly at the start of each new user prompt turn (`invocationNum == 0`,
deduplicated per conversation turn via atomic locked state mirroring context-gate's
`agyseen.go`). Skips intermediate tool-loop calls, slash commands, synthetic machine
events, subagents, and trivial conversational turns with zero network I/O.

Queries the local Option B embedder (`embeddinggemma-2:270m`, 768-dim) and Qdrant
directly within a hard 400 ms total wall-clock budget, completely bypassing
`skill_search.server._staleness_warning()`. Emits the exact `agy` protojson wire
envelope (`{"injectSteps":[{"systemMessage":{"systemMessage":"..."}}]}`) only when
off-core, non-blocklisted candidates score >= 0.50 (up to 4 compact single-line
hints). Fails open silently (`{}\\n`, exit 0, zero stderr noise) on every error.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import http.client
import json
import os
import re
import socket
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Set, Tuple
from urllib.parse import urlsplit

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parents[1]
_VENDOR_SRC = _REPO_ROOT / "vendor" / "skill-search"

if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
if str(_VENDOR_SRC) not in sys.path:
    sys.path.insert(0, str(_VENDOR_SRC))

try:
    from skill_search import ports
except Exception:  # noqa: BLE001 - fail-open: use default loopback ports
    ports = None  # type: ignore[assignment]

try:
    import ledger as _ledger
except Exception:  # noqa: BLE001 - fail-open: telemetry must never break a turn
    _ledger = None  # type: ignore[assignment]

MAX_STDIN_BYTES = 256 * 1024
AGY_SEEN_TTL_S = 7 * 24 * 3600
STALE_TMP_AGE_S = 3600
MAX_SEEN_RECORD_BYTES = 4096
MAX_PRUNE_DIR_READ = 512
MAX_PRUNE_INSPECT = 64
MAX_PRUNE_JSON_INSPECT = 16
LOCK_WAIT_S = 0.050

TOTAL_BUDGET_S = 0.400
MIN_BUDGET_REMAINING_S = 0.005
OPTION_B_DIM = 768
MIN_SCORE = 0.50
MAX_HINTS = 4
QDRANT_LIMIT = 24
MAX_PROMPT_EMBED_CHARS = 1500
MAX_TRIGGER_CHARS = 96
MAX_LEDGER_Q_CHARS = 120
SYNTHETIC_HEAD_CHARS = 512

SILENCE_OUT = "{}\n"
PULL_HINT = "call bot-mcps_skill-search get_skill/materialize_skill"

_SYNTHETIC_MARKERS = (
    "<task-notification>",
    "<agent-message",
    "Another Claude session sent a message",
    "This session is being continued",
    "[SYSTEM NOTIFICATION",
    "<command-name>",
    "<command-message>",
    "<local-command-stdout>",
    "[Request interrupted by user",
)

_TRIVIAL_PROMPTS = frozenset({
    "ok", "okay", "k", "kk", "yes", "yep", "yeah", "yup", "no", "nope", "nah",
    "thanks", "thank you", "thx", "ty", "cheers",
    "go", "go ahead", "continue", "proceed", "resume", "ship it",
    "looks good", "lgtm", "sounds good", "got it", "understood", "done", "nice", "great", "cool",
    "hi", "hello", "hey", "yo", "ping",
    "cảm ơn", "cam on", "được", "được rồi", "duoc roi", "tiếp tục", "tiep tuc",
    "đồng ý", "dong y", "ừ", "ờ", "okie",
})

_WS_RE = re.compile(r"\s+")
_TRIM_PUNCT_RE = re.compile(r"^[\s.,!?;:\"'`~()\[\]{}]+|[\s.,!?;:\"'`~()\[\]{}]+$")
_ALNUM_RE = re.compile(r"\w")


def _first_non_empty(data: Dict[str, Any], *keys: str) -> str:
    for k in keys:
        val = data.get(k)
        if isinstance(val, str) and val:
            return val
    return ""


def _first_int(data: Dict[str, Any], *keys: str) -> int:
    for k in keys:
        val = data.get(k)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return 0


def _parse_payload(raw: bytes) -> Optional[Dict[str, Any]]:
    if not raw or len(raw) > MAX_STDIN_BYTES:
        return None
    try:
        text = raw.decode("utf-8")
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ws_raw = data.get("workspacePaths")
    workspace_paths = [p for p in ws_raw if isinstance(p, str) and p] if isinstance(ws_raw, list) else []
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else ""
    if not cwd and workspace_paths:
        cwd = workspace_paths[0]
    return {
        "conversation_id": _first_non_empty(data, "conversationId", "conversation_id", "session_id"),
        "invocation_num": _first_int(data, "invocationNum", "invocation_number"),
        "initial_num_steps": _first_int(data, "initialNumSteps", "initial_num_steps"),
        "prompt": _first_non_empty(data, "lastUserInput", "prompt"),
        "workspace_paths": workspace_paths,
        "cwd": cwd,
        "transcript_path": _first_non_empty(data, "transcriptPath", "transcript_path"),
        "agent_id": _first_non_empty(data, "agentId", "agent_id"),
        "parent_session": _first_non_empty(data, "parentSession", "parent_session"),
    }


def _is_subagent(payload: Dict[str, Any]) -> bool:
    if payload["agent_id"] or payload["parent_session"]:
        return True
    tp = payload["transcript_path"].replace("\\", "/")
    if not tp:
        return False
    base = os.path.basename(tp)
    return "/subagents/" in tp or (base.startswith("agent-") and base.endswith(".jsonl"))


def _is_trivial_prompt(stripped: str) -> bool:
    if len(stripped) < 6:
        return True
    normalized = _WS_RE.sub(" ", _TRIM_PUNCT_RE.sub("", stripped)).lower()
    if not normalized or not _ALNUM_RE.search(normalized):
        return True
    return normalized in _TRIVIAL_PROMPTS


def _skip_reason(payload: Dict[str, Any]) -> Optional[str]:
    if payload["invocation_num"] > 0:
        return "agy-continuation"
    if _is_subagent(payload):
        return "subagent"
    stripped = payload["prompt"].strip()
    if not stripped:
        return "empty"
    if stripped.startswith("/"):
        return "slash-command"
    head = stripped[:SYNTHETIC_HEAD_CHARS]
    for marker in _SYNTHETIC_MARKERS:
        if marker in head:
            return "machine-event"
    if _is_trivial_prompt(stripped):
        return "trivial"
    return None


def _default_state_dir() -> Path:
    override = os.environ.get("SKILL_CONCIERGE_AGY_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(os.path.expandvars(override)))
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(os.path.expanduser(os.path.expandvars(xdg))) if xdg else (Path.home() / ".local" / "state")
    return base / "skill-concierge" / "agy-seen"


def _read_seen_record(fd: int, size: int, now: float) -> Optional[Dict[str, Any]]:
    if size <= 0 or size > MAX_SEEN_RECORD_BYTES:
        return None
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        raw = os.read(fd, MAX_SEEN_RECORD_BYTES + 1)
        if not raw or len(raw) > MAX_SEEN_RECORD_BYTES:
            return None
        rec = json.loads(raw.decode("utf-8"))
        if not isinstance(rec, dict):
            return None
        ts = rec.get("ts")
        if isinstance(ts, (int, float)) and ts > 0 and (now - float(ts)) > AGY_SEEN_TTL_S:
            return None
        st = os.fstat(fd)
        if (now - st.st_mtime) > AGY_SEEN_TTL_S:
            return None
        return rec
    except (OSError, UnicodeDecodeError, ValueError):
        return None


def _write_atomic(state_dir: Path, target: Path, data: bytes, now: float) -> None:
    tmp_path = ""
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", dir=str(state_dir))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp_path, 0o600)
            os.utime(tmp_path, (now, now))
            os.replace(tmp_path, str(target))
            tmp_path = ""
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
    except OSError:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _open_locked_record(target: Path, deadline: float) -> Optional[Tuple[int, os.stat_result]]:
    while True:
        fd = -1
        try:
            fd = os.open(str(target), os.O_RDWR | os.O_CREAT, 0o600)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                        raise
                    if time.monotonic() >= deadline:
                        os.close(fd)
                        return None
                    time.sleep(0.002)
            f_stat = os.fstat(fd)
            p_stat = os.stat(str(target))
            if f_stat.st_dev == p_stat.st_dev and f_stat.st_ino == p_stat.st_ino:
                return fd, f_stat
            os.close(fd)
            fd = -1
            if time.monotonic() >= deadline:
                return None
        except OSError:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise


def _prune_expired(state_dir: Path, self_name: str, now: float) -> None:
    try:
        entries: List[os.DirEntry] = []
        with os.scandir(str(state_dir)) as it:
            for entry in it:
                entries.append(entry)
                if len(entries) >= MAX_PRUNE_DIR_READ:
                    break
    except OSError:
        return
    if not entries:
        return
    start = int(time.time_ns()) % len(entries) if len(entries) > MAX_PRUNE_INSPECT else 0
    limit = min(len(entries), MAX_PRUNE_INSPECT)
    tmp_cutoff = min(now, time.time()) - STALE_TMP_AGE_S
    json_inspected = 0
    for i in range(limit):
        entry = entries[(start + i) % len(entries)]
        name = entry.name
        if name == self_name:
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                continue
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if name.startswith(".tmp-"):
            if st.st_mtime < tmp_cutoff:
                try:
                    os.unlink(entry.path)
                except OSError:
                    pass
            continue
        if not name.endswith(".json"):
            continue
        expired = (now - st.st_mtime) > AGY_SEEN_TTL_S
        if not expired and json_inspected < MAX_PRUNE_JSON_INSPECT:
            json_inspected += 1
            try:
                fd = os.open(entry.path, os.O_RDONLY)
                try:
                    rec = _read_seen_record(fd, st.st_size, now)
                    if rec is None:
                        expired = (now - st.st_mtime) > AGY_SEEN_TTL_S
                finally:
                    os.close(fd)
            except OSError:
                continue
        if expired:
            _prune_file_if_expired(Path(entry.path), now)


def _prune_file_if_expired(path: Path, now: float) -> None:
    fd = -1
    try:
        fd = os.open(str(path), os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        f_stat = os.fstat(fd)
        p_stat = os.stat(str(path))
        if f_stat.st_dev != p_stat.st_dev or f_stat.st_ino != p_stat.st_ino:
            return
        rec = _read_seen_record(fd, f_stat.st_size, now)
        if rec is None or (now - f_stat.st_mtime) > AGY_SEEN_TTL_S:
            os.unlink(str(path))
    except OSError:
        return
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _check_and_update_turn(
    state_dir: Path,
    conversation_id: str,
    initial_num_steps: int,
    prompt: str,
    now: float,
) -> bool:
    """Return True if this non-slash PreInvocation(0) call starts a new user turn."""
    if not conversation_id:
        return True
    steps = max(0, initial_num_steps)
    prompt_hash = hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()
    target = state_dir / (hashlib.sha256(conversation_id.encode("utf-8")).hexdigest() + ".json")
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(str(state_dir), 0o700)
        except OSError:
            pass
        locked = _open_locked_record(target, time.monotonic() + LOCK_WAIT_S)
        if locked is None:
            # Another invocation holds the lock for this conversation right now.
            return False
        fd, f_stat = locked
        try:
            rec = _read_seen_record(fd, f_stat.st_size, now)
            if rec is None:
                should_fire = True
            else:
                last_steps = rec.get("lastStepCount")
                last_steps_int = last_steps if isinstance(last_steps, int) and not isinstance(last_steps, bool) else -1
                last_hash = rec.get("lastPromptHash") if isinstance(rec.get("lastPromptHash"), str) else ""
                should_fire = not (last_steps_int == steps and last_hash == prompt_hash)
            next_rec = {
                "lastStepCount": steps,
                "lastPromptHash": prompt_hash,
                "ts": int(now),
            }
            _write_atomic(state_dir, target, json.dumps(next_rec).encode("utf-8"), now)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        _prune_expired(state_dir, target.name, now)
        return should_fire
    except OSError:
        # Fail-open on corrupt/unwritable state directory, mirroring agyseen.go.
        return True


def _load_blocklist() -> FrozenSet[str]:
    if os.environ.get("SKILL_BLOCKLIST", "1") == "0":
        return frozenset()
    raw_path = (
        os.environ.get("SKILL_CONCIERGE_BLOCKLIST", "").strip()
        or os.environ.get("SKILL_BLOCKLIST_PATH", "").strip()
        or str(Path.home() / ".claude" / "skill-concierge" / "blocklist.json")
    )
    path = Path(os.path.expanduser(os.path.expandvars(raw_path)))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        lst = data.get("blocked", []) if isinstance(data, dict) else []
        if not isinstance(lst, list):
            return frozenset()
        return frozenset(item.strip() for item in lst if isinstance(item, str) and item.strip())
    except (OSError, UnicodeError, ValueError, TypeError):
        return frozenset()


def _bare_name(name: str) -> str:
    return name.rsplit(":", 1)[1] if ":" in name else name


def _is_blocked(name: str, blocked: FrozenSet[str]) -> bool:
    if not blocked:
        return False
    return name in blocked or (":" in name and _bare_name(name) in blocked)


def _scan_skills_dir(skills_dir: Path, out: Set[str]) -> None:
    if not skills_dir.is_dir():
        return
    try:
        for entry in skills_dir.iterdir():
            if entry.name.startswith("."):
                continue
            try:
                if (entry / "SKILL.md").is_file():
                    out.add(entry.name)
            except OSError:
                continue
    except OSError:
        return


def _load_core_skills(workspace_paths: List[str], cwd: str) -> Set[str]:
    core: Set[str] = set()
    try:
        home_resolved = Path.home().resolve()
    except OSError:
        home_resolved = None
    roots: List[Path] = []
    for raw in list(workspace_paths) + ([cwd] if cwd else []):
        if not raw:
            continue
        p = Path(os.path.expanduser(os.path.expandvars(raw)))
        try:
            resolved = p.resolve()
        except OSError:
            resolved = p
        if home_resolved is not None and resolved == home_resolved:
            # Never treat ~/.agents/skills (the global pool) as one bot's trimmed core.
            continue
        if resolved not in roots:
            roots.append(resolved)
    bot_slug = os.environ.get("SKILL_CONCIERGE_BOT", "").strip()
    if bot_slug:
        bots_raw = os.environ.get("SKILL_ORCA_BOTS_DIR", "").strip()
        bots_dir = Path(os.path.expanduser(os.path.expandvars(bots_raw))) if bots_raw else (Path.home() / ".orca" / "bots")
        bot_dir = bots_dir / bot_slug
        if bot_dir not in roots:
            roots.append(bot_dir)
    for root in roots:
        _scan_skills_dir(root / ".agents" / "skills", core)
    return core


def _endpoints() -> Tuple[str, str]:
    embed_host = os.environ.get("EMBED_SHIM_HOST", "127.0.0.1")
    if ports is not None:
        embed_port = ports.embed_port(default=6363)
        qdrant_url = ports.qdrant_url(default_port=6333).rstrip("/")
    else:
        embed_port = 6363
        qdrant_url = "http://localhost:6333"
    collection = os.environ.get("SKILL_COLLECTION", "claude_skills")
    return f"http://{embed_host}:{embed_port}/embed", f"{qdrant_url}/collections/{collection}/points/query/groups"


def _post_json(url: str, payload: Dict[str, Any], deadline: float) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    remaining = deadline - time.monotonic()
    if remaining <= MIN_BUDGET_REMAINING_S:
        return None, "timeout"
    parsed = urlsplit(url)
    host = parsed.hostname
    if not host:
        return None, "down"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    body = json.dumps(payload).encode("utf-8")
    conn = None
    try:
        conn = conn_cls(host, port, timeout=remaining)
        conn.request("POST", path, body=body, headers={"Content-Type": "application/json"})
        raw_status = conn.getresponse()
        if raw_status.status != 200:
            return None, "down"
        left = deadline - time.monotonic()
        if left <= MIN_BUDGET_REMAINING_S:
            return None, "timeout"
        # HTTPConnection moves its socket onto HTTPResponse.fp for close-delimited
        # / HTTP/1.0 responses, leaving conn.sock as None; update both handles.
        sock = conn.sock
        fp = getattr(raw_status, "fp", None)
        if fp is not None:
            raw_fp = getattr(fp, "raw", fp)
            sock = getattr(raw_fp, "_sock", sock)
        if sock is not None:
            sock.settimeout(left)
        raw = raw_status.read()
        if time.monotonic() > deadline:
            return None, "timeout"
        data = json.loads(raw.decode("utf-8"))
        return (data if isinstance(data, dict) else None), (None if isinstance(data, dict) else "down")
    except (socket.timeout, TimeoutError):
        return None, "timeout"
    except OSError as exc:
        if "timed out" in str(exc).lower():
            return None, "timeout"
        return None, "down"
    except (ValueError, http.client.HTTPException):
        return None, "down"
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass


def _retrieve_candidates(
    prompt: str,
    deadline: float,
    embed_url: str,
    qdrant_url: str,
) -> Tuple[List[Dict[str, Any]], Optional[str], Optional[int], Optional[int]]:
    t0 = time.monotonic()
    emb_data, emb_err = _post_json(embed_url, {"text": prompt[:MAX_PROMPT_EMBED_CHARS]}, deadline)
    embed_ms = int((time.monotonic() - t0) * 1000)
    if emb_err == "timeout":
        return [], "embed_timeout", embed_ms, None
    if emb_err is not None or not emb_data:
        return [], "embed_down", embed_ms, None
    vec = emb_data.get("vector")
    if not isinstance(vec, list) or len(vec) != OPTION_B_DIM:
        return [], "embed_down", embed_ms, None

    t1 = time.monotonic()
    q_body = {
        "query": vec,
        "group_by": "name",
        "group_size": 1,
        "limit": QDRANT_LIMIT,
        "score_threshold": MIN_SCORE,
        "with_payload": ["name", "description", "scope", "tier"],
    }
    q_data, q_err = _post_json(qdrant_url, q_body, deadline)
    qdrant_ms = int((time.monotonic() - t1) * 1000)
    if q_err is not None or not q_data:
        return [], "qdrant_down", embed_ms, qdrant_ms

    groups = ((q_data.get("result") or {}).get("groups")) or []
    if not isinstance(groups, list):
        return [], "qdrant_down", embed_ms, qdrant_ms
    candidates: List[Dict[str, Any]] = []
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        hits = grp.get("hits") or []
        if not hits or not isinstance(hits[0], dict):
            continue
        top = hits[0]
        pl = top.get("payload") or {}
        if not isinstance(pl, dict):
            pl = {}
        name = str(pl.get("name") or grp.get("id") or "").strip()
        if not name:
            continue
        raw_score = top.get("score")
        if not isinstance(raw_score, (int, float)) or isinstance(raw_score, bool):
            continue
        candidates.append({
            "name": name,
            "score": float(raw_score),
            "description": str(pl.get("description") or ""),
            "scope": str(pl.get("scope") or ""),
            "tier": str(pl.get("tier") or ""),
        })
    return candidates, None, embed_ms, qdrant_ms


def _filter_and_rank(
    candidates: List[Dict[str, Any]],
    core_skills: Set[str],
    blocked: FrozenSet[str],
) -> List[Dict[str, Any]]:
    ranked = sorted(candidates, key=lambda c: (-float(c["score"]), str(c["name"])))
    chosen: List[Dict[str, Any]] = []
    seen_bare: Set[str] = set()
    for item in ranked:
        score = float(item["score"])
        if score < MIN_SCORE:
            continue
        name = str(item["name"])
        bare = _bare_name(name)
        if name in core_skills or bare in core_skills:
            continue
        if _is_blocked(name, blocked):
            continue
        if bare in seen_bare:
            continue
        seen_bare.add(bare)
        chosen.append(item)
        if len(chosen) >= MAX_HINTS:
            break
    return chosen


def _compact_trigger(desc: str) -> str:
    flat = _WS_RE.sub(" ", desc or "").strip()
    if not flat:
        return "match candidate"
    for sep in (". ", "! ", "? "):
        idx = flat.find(sep)
        if 12 <= idx < MAX_TRIGGER_CHARS:
            flat = flat[:idx].strip()
            break
    if len(flat) <= MAX_TRIGGER_CHARS:
        return flat.rstrip(".")
    cut = flat[:MAX_TRIGGER_CHARS].rsplit(" ", 1)[0].strip()
    return (cut if len(cut) >= 24 else flat[:MAX_TRIGGER_CHARS]).rstrip(".,;:")


def _format_agy_output(chosen: List[Dict[str, Any]]) -> str:
    if not chosen:
        return SILENCE_OUT
    lines = ["<skill-concierge-hints>", "Off-core skills matching this turn (fetch before improvising):"]
    for item in chosen:
        trigger = _compact_trigger(str(item.get("description") or ""))
        lines.append(f"- {item['name']} ({item['score']:.2f}) · {trigger} · {PULL_HINT}")
    lines.append("</skill-concierge-hints>")
    text = "\n".join(lines) + "\n"
    envelope = {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
    return json.dumps(envelope, ensure_ascii=False) + "\n"


def _append_ledger(
    conversation_id: str,
    chosen: List[Dict[str, Any]],
    fallback: Optional[str],
    prompt: str,
    embed_ms: Optional[int],
    qdrant_ms: Optional[int],
) -> None:
    if os.environ.get("ENFORCER_LEDGER", "1") == "0":
        return
    try:
        ev: Dict[str, Any] = {
            "t": round(time.time(), 3),
            "sid": conversation_id,
            "ev": "offer",
            "band": "offer" if chosen else "getaway",
            "offered": [[c["name"], round(float(c["score"]), 4)] for c in chosen],
            "fallback": fallback,
            "q": prompt.strip()[:MAX_LEDGER_Q_CHARS],
            "harness": "agy",
        }
        if embed_ms is not None:
            ev["embed_ms"] = embed_ms
        if qdrant_ms is not None:
            ev["qdrant_ms"] = qdrant_ms
        env_log = os.environ.get("SKILL_CONCIERGE_LOG", "").strip()
        if _ledger is not None and (not env_log or Path(env_log) == _ledger.LOG_DIR):
            _ledger._append(ev)
        else:
            log_dir = Path(env_log) if env_log else (Path.home() / ".claude" / "skill-concierge" / "logs")
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / "skill-invocation-ledger.log").open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - fail-silent telemetry boundary
        return


def run_hook(
    raw: bytes,
    *,
    state_dir: Optional[Path] = None,
    embed_url: Optional[str] = None,
    qdrant_url: Optional[str] = None,
    budget_s: float = TOTAL_BUDGET_S,
    now_fn: Callable[[], float] = time.time,
) -> str:
    payload = _parse_payload(raw)
    if payload is None:
        return SILENCE_OUT
    if _skip_reason(payload) is not None:
        return SILENCE_OUT
    now = now_fn()
    sdir = state_dir if state_dir is not None else _default_state_dir()
    if not _check_and_update_turn(
        sdir,
        payload["conversation_id"],
        payload["initial_num_steps"],
        payload["prompt"],
        now,
    ):
        return SILENCE_OUT

    deadline = time.monotonic() + max(0.0, float(budget_s))
    default_embed, default_qdrant = _endpoints()
    candidates, fallback, embed_ms, qdrant_ms = _retrieve_candidates(
        payload["prompt"].strip(),
        deadline,
        embed_url or default_embed,
        qdrant_url or default_qdrant,
    )
    core_skills = _load_core_skills(payload["workspace_paths"], payload["cwd"])
    blocked = _load_blocklist()
    chosen = _filter_and_rank(candidates, core_skills, blocked) if fallback is None else []
    _append_ledger(payload["conversation_id"], chosen, fallback, payload["prompt"], embed_ms, qdrant_ms)
    return _format_agy_output(chosen)


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
        out = run_hook(raw)
    except Exception:  # noqa: BLE001 - fail-open: never disrupt agy turn
        out = SILENCE_OUT
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
