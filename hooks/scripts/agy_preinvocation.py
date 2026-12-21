#!/usr/bin/env python3
"""Antigravity (agy) PreInvocation hook — lightweight off-core skill hints.

Fires once per new user turn (`invocationNum == 0`, locked dedup state mirroring
`agyseen.go`). Skips continuations, slash commands, synthetic events, subagents,
and trivial turns with zero network I/O. Queries Option B embedder (768-dim) and
Qdrant directly within 1000 ms (skipping `_staleness_warning()`), emitting
`injectSteps` protojson for off-core hits >= 0.50 (up to 4). Fails open silently.
"""
from __future__ import annotations

from contextlib import suppress
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit
import errno, fcntl, hashlib, http.client, json, os, re, socket, sys, tempfile, time

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR), str(_SCRIPT_DIR.parents[1] / "vendor" / "skill-search")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
try:
    from skill_search import ports
except Exception:  # noqa: BLE001
    ports = None
try:
    import ledger as _ledger
except Exception:  # noqa: BLE001
    _ledger = None

MAX_STDIN_BYTES, MAX_SEEN_BYTES = 256 * 1024, 4096
SEEN_TTL_S, STALE_TMP_S, LOCK_WAIT_S, PRUNE_CAP = 7 * 24 * 3600, 3600, 0.050, 64
TOTAL_BUDGET_S, MIN_REMAINING_S = 1.000, 0.005
OPTION_B_DIM, MIN_SCORE, MAX_HINTS, QDRANT_LIMIT = 768, 0.50, 4, 24
MAX_EMBED_CHARS, MAX_TRIGGER_CHARS, HEAD_CHARS = 1500, 96, 512
SILENCE_OUT = "{}\n"
PULL_HINT = "call bot-mcps_skill-search get_skill/materialize_skill"
PI_PULL_HINT = "call mcp__skill_search__get_skill/materialize_skill"
_SYNTHETIC = (
    "<task-notification>", "<agent-message", "Another Claude session sent a message",
    "This session is being continued", "[SYSTEM NOTIFICATION", "<command-name>",
    "<command-message>", "<local-command-stdout>", "[Request interrupted by user",
)
_TRIVIAL = frozenset({
    "ok", "okay", "k", "kk", "yes", "yep", "yeah", "yup", "no", "nope", "nah",
    "thanks", "thank you", "thx", "ty", "cheers", "go", "go ahead", "continue",
    "proceed", "resume", "ship it", "looks good", "lgtm", "sounds good", "got it",
    "understood", "done", "nice", "great", "cool", "hi", "hello", "hey", "yo", "ping",
    "cảm ơn", "cam on", "được", "được rồi", "duoc roi", "tiếp tục", "tiep tuc",
    "đồng ý", "dong y", "ừ", "ờ", "okie",
})
_WS_RE = re.compile(r"\s+")
_TRIM_RE = re.compile(r"^[\s.,!?;:\"'`~()\[\]{}]+|[\s.,!?;:\"'`~()\[\]{}]+$")
_ALNUM_RE = re.compile(r"\w")

def _expand(raw: str) -> Path:
    return Path(os.path.expanduser(os.path.expandvars(raw)))

def _pick(data: dict, keys: tuple[str, ...], default: str | int):
    for k in keys:
        if type(v := data.get(k)) is type(default) and v != "":
            return v
    return default

def _parse_payload(raw: bytes) -> dict | None:
    if not raw or len(raw) > MAX_STDIN_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ws_raw = data.get("workspacePaths")
    ws = [p for p in ws_raw if isinstance(p, str) and p] if isinstance(ws_raw, list) else []
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else ""
    return {
        "conversation_id": _pick(data, ("conversationId", "conversation_id", "session_id"), ""),
        "invocation_num": _pick(data, ("invocationNum", "invocation_number"), 0),
        "initial_num_steps": _pick(data, ("initialNumSteps", "initial_num_steps"), 0),
        "prompt": _pick(data, ("lastUserInput", "prompt"), ""), "workspace_paths": ws,
        "cwd": cwd or (ws[0] if ws else ""),
        "transcript_path": _pick(data, ("transcriptPath", "transcript_path"), ""),
        "agent_id": _pick(data, ("agentId", "agent_id"), ""),
        "parent_session": _pick(data, ("parentSession", "parent_session"), ""),
        "core_skills": [s.strip() for s in cs if isinstance(s, str) and s.strip()]
        if isinstance(cs := data.get("coreSkills"), list) else [],
    }

def _should_skip(p: dict) -> bool:
    tp = p["transcript_path"].replace("\\", "/")
    base, s = os.path.basename(tp), p["prompt"].strip()
    if (p["invocation_num"] > 0 or p["agent_id"] or p["parent_session"]
            or "/subagents/" in tp or (base.startswith("agent-") and base.endswith(".jsonl"))
            or not s or s.startswith("/") or len(s) < 6
            or any(m in s[:HEAD_CHARS] for m in _SYNTHETIC)):
        return True
    norm = _WS_RE.sub(" ", _TRIM_RE.sub("", s)).lower()
    return not norm or not _ALNUM_RE.search(norm) or norm in _TRIVIAL

def _default_state_dir() -> Path:
    if ov := os.environ.get("SKILL_CONCIERGE_AGY_STATE_DIR", "").strip():
        return _expand(ov)
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    return (_expand(xdg) if xdg else Path.home() / ".local" / "state") / "skill-concierge" / "agy-seen"

def _same_inode(fd: int, path: str) -> os.stat_result | None:
    fs, ps = os.fstat(fd), os.stat(path)
    return fs if (fs.st_dev, fs.st_ino) == (ps.st_dev, ps.st_ino) else None

def _read_seen(f, size: int, now: float) -> dict | None:
    if not (0 < size <= MAX_SEEN_BYTES):
        return None
    try:
        f.seek(0)
        raw = f.read(MAX_SEEN_BYTES + 1)
        rec = json.loads(raw.decode("utf-8")) if 0 < len(raw) <= MAX_SEEN_BYTES else None
        if not isinstance(rec, dict) or (now - os.fstat(f.fileno()).st_mtime) > SEEN_TTL_S:
            return None
        ts = rec.get("ts")
        return None if isinstance(ts, (int, float)) and ts > 0 and (now - float(ts)) > SEEN_TTL_S else rec
    except (OSError, UnicodeDecodeError, ValueError):
        return None

def _prune_and_write(state_dir: Path, target: Path, data: bytes, now: float) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(state_dir))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.utime(tmp, (now, now))
        os.replace(tmp, str(target))
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise
    tmp_cutoff = min(now, time.time()) - STALE_TMP_S
    with suppress(OSError), os.scandir(str(state_dir)) as it:
        for entry in islice(it, PRUNE_CAP):
            with suppress(OSError):
                if entry.name == target.name or entry.is_dir(follow_symlinks=False):
                    continue
                st = entry.stat(follow_symlinks=False)
                if entry.name.startswith(".tmp-") and st.st_mtime < tmp_cutoff:
                    os.unlink(entry.path)
                elif entry.name.endswith(".json") and (now - st.st_mtime) > SEEN_TTL_S:
                    with os.fdopen(os.open(entry.path, os.O_RDONLY), "rb") as f:
                        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        if (fs := _same_inode(f.fileno(), entry.path)) and (now - fs.st_mtime) > SEEN_TTL_S:
                            os.unlink(entry.path)

def _check_and_update_turn(state_dir: Path, conv_id: str, steps: int, prompt: str, now: float) -> bool:
    """Return True if this non-slash PreInvocation(0) call starts a new user turn."""
    if not conv_id:
        return True
    steps = max(0, steps)
    phash = hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()
    target = state_dir / f"{hashlib.sha256(conv_id.encode('utf-8')).hexdigest()}.json"
    deadline = time.monotonic() + LOCK_WAIT_S
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        with suppress(OSError):
            os.chmod(str(state_dir), 0o700)
        while True:
            with os.fdopen(os.open(str(target), os.O_RDWR | os.O_CREAT, 0o600), "r+b") as f:
                while True:
                    try:
                        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError as exc:
                        if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                            raise
                        if time.monotonic() >= deadline:
                            return False
                        time.sleep(0.002)
                if (fs := _same_inode(f.fileno(), str(target))) is not None:
                    rec = _read_seen(f, fs.st_size, now) or {}
                    fire = not (type(rec.get("lastStepCount")) is int and rec["lastStepCount"] == steps
                                and rec.get("lastPromptHash") == phash)
                    data = json.dumps({"lastStepCount": steps, "lastPromptHash": phash, "ts": int(now)}).encode()
                    _prune_and_write(state_dir, target, data, now)
                    break
                if time.monotonic() >= deadline:
                    return False
        return fire
    except OSError:
        return True

def _load_blocklist() -> frozenset[str]:
    if os.environ.get("SKILL_BLOCKLIST", "1") == "0":
        return frozenset()
    raw = (os.environ.get("SKILL_CONCIERGE_BLOCKLIST", "").strip()
           or os.environ.get("SKILL_BLOCKLIST_PATH", "").strip()
           or str(Path.home() / ".claude" / "skill-concierge" / "blocklist.json"))
    try:
        lst = json.loads(_expand(raw).read_text(encoding="utf-8")).get("blocked", [])
        return frozenset(s for i in lst if isinstance(i, str) and (s := i.strip())) if isinstance(lst, list) else frozenset()
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        return frozenset()

def _load_core_skills(workspaces: list[str], cwd: str) -> set[str]:
    home = None
    with suppress(OSError):
        home = Path.home().resolve()
    roots: list[Path] = []
    for raw in (*workspaces, cwd):
        if raw:
            p = _expand(raw)
            with suppress(OSError):
                p = p.resolve()
            # Never treat ~/.agents/skills (the global pool) as one bot's trimmed core.
            if (home is None or p != home) and p not in roots:
                roots.append(p)
    if bot := os.environ.get("SKILL_CONCIERGE_BOT", "").strip():
        roots.append(_expand(os.environ.get("SKILL_ORCA_BOTS_DIR", "").strip() or "~/.orca/bots") / bot)
    core: set[str] = set()
    for root in set(roots):
        with suppress(OSError):
            core |= {m.parent.name for m in (root / ".agents" / "skills").glob("*/SKILL.md")
                     if not m.parent.name.startswith(".") and m.is_file()}
    return core

def _post_json(url: str, payload: dict, deadline: float) -> tuple[dict | None, str | None]:
    remaining, parsed = deadline - time.monotonic(), urlsplit(url)
    if remaining <= MIN_REMAINING_S:
        return None, "timeout"
    if not parsed.hostname:
        return None, "down"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = f"{parsed.path or '/'}?{parsed.query}" if parsed.query else (parsed.path or "/")
    cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = None
    try:
        conn = cls(parsed.hostname, port, timeout=remaining)
        conn.request("POST", path, body=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        left = deadline - time.monotonic()
        if resp.status != 200 or left <= MIN_REMAINING_S:
            return None, ("down" if resp.status != 200 else "timeout")
        # HTTPConnection moves its socket to resp.fp.raw._sock for close-delimited/HTTP 1.0 replies.
        fp = getattr(resp, "fp", None)
        sock = getattr(getattr(fp, "raw", fp), "_sock", conn.sock) if fp is not None else conn.sock
        if sock is not None:
            sock.settimeout(left)
        raw = resp.read()
        if time.monotonic() > deadline:
            return None, "timeout"
        data = json.loads(raw.decode("utf-8"))
        return (data, None) if isinstance(data, dict) else (None, "down")
    except (socket.timeout, TimeoutError):
        return None, "timeout"
    except OSError as exc:
        return None, ("timeout" if "timed out" in str(exc).lower() else "down")
    except (ValueError, http.client.HTTPException):
        return None, "down"
    finally:
        if conn is not None:
            with suppress(OSError):
                conn.close()

def _retrieve(prompt: str, deadline: float, embed_url: str, qdrant_url: str):
    t0 = time.monotonic()
    emb, err = _post_json(embed_url, {"text": prompt[:MAX_EMBED_CHARS]}, deadline)
    e_ms = int((time.monotonic() - t0) * 1000)
    if err == "timeout":
        return [], "embed_timeout", e_ms, None
    vec = emb.get("vector") if err is None and emb else None
    if not isinstance(vec, list) or len(vec) != OPTION_B_DIM:
        return [], "embed_down", e_ms, None
    t1 = time.monotonic()
    qd, qerr = _post_json(qdrant_url, {
        "query": vec, "group_by": "name", "group_size": 1, "limit": QDRANT_LIMIT,
        "score_threshold": MIN_SCORE, "with_payload": ["name", "description", "scope", "tier"],
    }, deadline)
    q_ms = int((time.monotonic() - t1) * 1000)
    groups = ((qd.get("result") or {}).get("groups") or []) if qerr is None and qd else None
    if not isinstance(groups, list):
        return [], "qdrant_down", e_ms, q_ms
    out = []
    for g in groups:
        top = g["hits"][0] if isinstance(g, dict) and isinstance(g.get("hits"), list) and g["hits"] else None
        if isinstance(top, dict) and isinstance(sc := top.get("score"), (int, float)) and not isinstance(sc, bool):
            pl = top.get("payload") if isinstance(top.get("payload"), dict) else {}
            if name := str(pl.get("name") or g.get("id") or "").strip():
                out.append({"name": name, "score": float(sc), "description": str(pl.get("description") or ""),
                            "scope": str(pl.get("scope") or ""), "tier": str(pl.get("tier") or "")})
    return out, None, e_ms, q_ms

def _filter_and_rank(candidates: list[dict], core: set[str], blocked: frozenset[str]) -> list[dict]:
    chosen, seen = [], set()
    for item in sorted(candidates, key=lambda c: (-float(c["score"]), str(c["name"]))):
        name = str(item["name"])
        bare = name.rsplit(":", 1)[-1]
        if float(item["score"]) < MIN_SCORE or name in core or bare in core or bare in seen:
            continue
        if blocked and (name in blocked or (":" in name and bare in blocked)):
            continue
        seen.add(bare)
        chosen.append(item)
        if len(chosen) >= MAX_HINTS:
            break
    return chosen

def _compact_trigger(desc: str) -> str:
    flat = _WS_RE.sub(" ", desc or "").strip()
    if not flat:
        return "match candidate"
    for sep in (". ", "! ", "? "):
        if 12 <= (idx := flat.find(sep)) < MAX_TRIGGER_CHARS:
            flat = flat[:idx].strip()
            break
    if len(flat) <= MAX_TRIGGER_CHARS:
        return flat.rstrip(".")
    cut = flat[:MAX_TRIGGER_CHARS].rsplit(" ", 1)[0].strip()
    return (cut if len(cut) >= 24 else flat[:MAX_TRIGGER_CHARS]).rstrip(".,;:")

def _append_ledger(sid: str, chosen: list[dict], fb: str | None, prompt: str,
                   e_ms: int | None, q_ms: int | None, *, harness: str = "agy") -> None:
    if os.environ.get("ENFORCER_LEDGER", "1") == "0":
        return
    with suppress(Exception):
        stripped = prompt.strip()
        ev = {
            "t": round(time.time(), 3), "sid": sid, "ev": "offer",
            "band": "offer" if chosen else "getaway",
            "offered": [[c["name"], round(float(c["score"]), 4)] for c in chosen],
            "fallback": fb, "q_len": len(stripped),
            "q_hash": hashlib.sha256(stripped.encode("utf-8")).hexdigest()[:12],
            "harness": harness,
            **({"embed_ms": e_ms} if e_ms is not None else {}),
            **({"qdrant_ms": q_ms} if q_ms is not None else {}),
        }
        env_log = os.environ.get("SKILL_CONCIERGE_LOG", "").strip()
        if _ledger is not None and (not env_log or Path(env_log) == _ledger.LOG_DIR):
            _ledger._append(ev)
        else:
            ldir = Path(env_log) if env_log else Path.home() / ".claude" / "skill-concierge" / "logs"
            ldir.mkdir(parents=True, exist_ok=True)
            with (ldir / "skill-invocation-ledger.log").open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

def run_hook(raw: bytes, *, state_dir: Path | None = None, embed_url: str | None = None,
             qdrant_url: str | None = None, budget_s: float = TOTAL_BUDGET_S, now_fn=time.time,
             harness: str = "agy", pull_hint: str = PULL_HINT, dedup: bool = True) -> str:
    p = _parse_payload(raw)
    if p is None or _should_skip(p):
        return SILENCE_OUT
    if dedup and not _check_and_update_turn(state_dir or _default_state_dir(), p["conversation_id"],
                                            p["initial_num_steps"], p["prompt"], now_fn()):
        return SILENCE_OUT
    deadline = time.monotonic() + max(0.0, float(budget_s))
    eport = ports.embed_port(default=6363) if ports is not None else 6363
    qbase = (ports.qdrant_url(default_port=6333) if ports is not None else "http://localhost:6333").rstrip("/")
    def_e = f"http://{os.environ.get('EMBED_SHIM_HOST', '127.0.0.1')}:{eport}/embed"
    def_q = f"{qbase}/collections/{os.environ.get('SKILL_COLLECTION', 'claude_skills')}/points/query/groups"
    cands, fb, e_ms, q_ms = _retrieve(p["prompt"].strip(), deadline, embed_url or def_e, qdrant_url or def_q)
    chosen = []
    if fb is None:
        core = _load_core_skills(p["workspace_paths"], p["cwd"])
        if harness != "agy" and p["core_skills"]:
            core |= set(p["core_skills"])
        chosen = _filter_and_rank(cands, core, _load_blocklist())
    _append_ledger(p["conversation_id"], chosen, fb, p["prompt"], e_ms, q_ms, harness=harness)
    if not chosen:
        return SILENCE_OUT
    body = [f"- {c['name']} ({c['score']:.2f}) · {_compact_trigger(c['description'])} · {pull_hint}" for c in chosen]
    text = "\n".join(["<skill-concierge-hints>", "Off-core skills matching this turn (fetch before improvising):",
                      *body, "</skill-concierge-hints>"]) + "\n"
    env = {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
    return json.dumps(env, ensure_ascii=False) + "\n"

def main() -> int:
    try:
        is_pi = sys.argv[1:] == ["--harness", "pi"]
        out = run_hook(sys.stdin.buffer.read(MAX_STDIN_BYTES + 1),
                       harness="pi" if is_pi else "agy",
                       pull_hint=PI_PULL_HINT if is_pi else PULL_HINT,
                       dedup=not is_pi)
    except Exception:  # noqa: BLE001
        out = SILENCE_OUT
    sys.stdout.write(out)
    return 0

if __name__ == "__main__":
    sys.exit(main())
