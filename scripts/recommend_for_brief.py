#!/usr/bin/env python3
"""Deterministic CLI JSON helper for `owner-lens --mode compile-brief`.

Ranks skills for a delegated task goal using semantic search (Option B
`embeddinggemma-2:270m` 768-dim via local index owner) when online, or
deterministic lexical scoring over discovered skills when `--offline` or offline,
combined with per-bot role ranking (`orca_bots.apply_bot_role_ranking`).

By default, cross-harness foreign skill roots (`.hermes`, `.omp`, `.codex`,
`.opencode`, `.cline`, `.cursor`, `.zcode`, `.dsh`, `.ohdsh`, `.commandcode`)
are excluded so native Claude/Pi/Antigravity/Orca roots win cleanly; pass
`--include-foreign` to opt into cross-harness roots (native paths still win on
name collisions).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "vendor" / "skill-search"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from skill_search import orca_bots, ports, pstack_orca, skills_discovery  # noqa: E402

_WORD_RE = re.compile(r"[a-z0-9]+")

_FOREIGN_HARNESSES = frozenset(
    {
        "codex",
        "commandcode",
        "omp",
        "zcode",
        "dsh",
        "cline",
        "opencode",
        "hermes",
        "cursor",
    }
)
_FOREIGN_EXACT_SCOPES = frozenset(
    {
        "codex-personal",
        "codex-plugin",
        "commandcode-personal",
        "omp-personal",
        "omp-managed",
        "omp-plugin",
        "zcode-personal",
        "zcode-plugin",
        "dsh-personal",
        "cline-personal",
        "opencode-personal",
        "hermes-personal",
        "hermes-plugin",
        "cursor-personal",
        "cursor-plugin",
    }
)
_FOREIGN_PATH_SEGMENTS = frozenset(
    {
        ".hermes",
        ".omp",
        ".codex",
        ".opencode",
        ".cline",
        ".cursor",
        ".zcode",
        ".dsh",
        ".ohdsh",
        ".commandcode",
    }
)
_FOREIGN_PATH_PAIRS = ((".config", "opencode"),)


def _has_foreign_path(raw_path: str) -> bool:
    if not raw_path:
        return False
    parts = tuple(p.lower() for p in Path(os.path.expanduser(raw_path)).parts)
    if any(p in _FOREIGN_PATH_SEGMENTS for p in parts):
        return True
    for idx in range(len(parts) - 1):
        if parts[idx : idx + 2] in _FOREIGN_PATH_PAIRS:
            return True
    return False


def _is_orca_agents_scope(scope: str) -> bool:
    """True when `zcode-project:` indexes an Orca bot `.agents/skills` shelf.

    `skills_discovery._scope_for()` assigns `zcode-project:` to `<cwd>/.agents/skills`
    whenever `ZCODE_ROOTS=1`, so live Orca bot shelves appear under that prefix.
    """
    head, sep, root = scope.partition(":")
    if not (sep and head == "zcode-project" and root):
        return False
    parts = Path(os.path.expanduser(root)).parts
    if len(parts) < 4 or tuple(p.lower() for p in parts[-2:]) != (".agents", "skills"):
        return False
    if len(parts) >= 5 and tuple(p.lower() for p in parts[-5:-3]) == (".orca", "bots"):
        return True
    try:
        bots_root = os.path.realpath(orca_bots.default_bots_dir())
        root_real = os.path.realpath(os.path.expanduser(root))
        rel = Path(root_real).relative_to(bots_root)
        return len(rel.parts) == 3 and rel.parts[1:] == (".agents", "skills")
    except (OSError, ValueError):
        return False


def _is_foreign_root(scope: str, path: str = "") -> bool:
    sc = str(scope or "").strip()
    if _has_foreign_path(str(path or "")):
        return True
    if not sc:
        return False
    if sc in _FOREIGN_EXACT_SCOPES:
        return True
    head, sep, root = sc.partition(":")
    if sep and head != "catalog" and _has_foreign_path(root):
        return True
    if head == "zcode-project" and _is_orca_agents_scope(sc):
        return False
    prefix = head.split("-", 1)[0].lower()
    return prefix in _FOREIGN_HARNESSES and (head == prefix or "-" in head)


def _is_foreign_skill(row: dict) -> bool:
    return _is_foreign_root(str(row.get("scope") or ""), str(row.get("path") or ""))


def _dedupe_prefer_native(rows: list[dict]) -> list[dict]:
    """Keep one row per skill name, preferring native roots over foreign caches, then higher score."""
    best: dict[str, dict] = {}
    for row in rows:
        name = str(row.get("name") or "")
        if not name:
            continue
        cur = best.get(name)
        if cur is None:
            best[name] = row
            continue
        cur_foreign = _is_foreign_skill(cur)
        row_foreign = _is_foreign_skill(row)
        if cur_foreign and not row_foreign:
            best[name] = row
        elif cur_foreign == row_foreign and float(row.get("score", 0.0)) > float(cur.get("score", 0.0)):
            best[name] = row
    return list(best.values())


def _load_blocklist() -> set[str]:
    path = Path(
        os.environ.get(
            "SKILL_BLOCKLIST_PATH",
            str(Path.home() / ".claude" / "skill-concierge" / "blocklist.json"),
        )
    )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    blocked = data.get("blocked") if isinstance(data, dict) else data
    if not isinstance(blocked, list):
        return set()
    return {str(x).strip() for x in blocked if isinstance(x, str) and x.strip()}


def _is_blocked(name: str, blocked: set[str]) -> bool:
    if not blocked:
        return False
    bare = name.split(":", 1)[1] if ":" in name else name
    return name in blocked or bare in blocked


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) > 1}


def _public_path(scope: str, path: str) -> str:
    """The body path to hand out. None for the live pstack-orca source (ADR-0102): reading the
    upstream file directly would skip the fleet banner that get_skill prepends."""
    return "" if scope == pstack_orca.SCOPE else path


def _build_candidate(skill: dict, scope: str) -> dict:
    is_ext = bool(skill.get("external") or scope.startswith("catalog:"))
    return {
        "name": str(skill.get("name") or ""),
        "description": str(skill.get("description") or ""),
        "scope": scope,
        "tier": "external" if is_ext else "installed",
        "origin": "external" if is_ext else scope.split(":", 1)[0].split("-", 1)[0],
        "path": _public_path(scope, str(skill.get("path") or "")),
    }


def _discover_candidates(include_external: bool, include_foreign: bool = False) -> list[dict]:
    rows: list[dict] = []
    by_name: dict[str, int] = {}
    seen_real: set[str] = set()

    for p in skills_discovery.discover_skill_paths():
        scope = skills_discovery._scope_for(p)
        is_foreign = _is_foreign_root(scope, str(p))
        if is_foreign and not include_foreign:
            continue
        skill = skills_discovery.parse_skill(p)
        if not skill or not skill["name"]:
            continue
        if scope == "claude-synced":
            skill["name"] = f"{skills_discovery.SYNCED_NAMESPACE}:{skill['name']}"
        row = _build_candidate(skill, scope)
        name = row["name"]
        if not name:
            continue
        idx = by_name.get(name)
        if idx is None:
            by_name[name] = len(rows)
            rows.append(row)
        elif _is_foreign_skill(rows[idx]) and not is_foreign:
            rows[idx] = row
        else:
            continue
        if not is_foreign and skills_discovery._project_scope_root(scope) is None:
            try:
                seen_real.add(os.path.realpath(row["path"]))
            except OSError:
                pass

    if include_external:
        for skill in skills_discovery._catalog_skills():
            scope = str(skill.get("scope") or "")
            raw_path = str(skill.get("path") or "")
            is_foreign = _is_foreign_root(scope, raw_path)
            if is_foreign and not include_foreign:
                continue
            try:
                if os.path.realpath(raw_path) in seen_real:
                    continue
            except OSError:
                pass
            row = _build_candidate(skill, scope)
            name = row["name"]
            if not name:
                continue
            idx = by_name.get(name)
            if idx is None:
                by_name[name] = len(rows)
                rows.append(row)
            elif _is_foreign_skill(rows[idx]) and not is_foreign:
                rows[idx] = row
    return rows


def _semantic_candidates(
    goal: str,
    *,
    limit: int,
    include_external: bool,
    include_foreign: bool = False,
    qdrant_url: str | None = None,
    embed_port: int | None = None,
    timeout: float = 2.0,
) -> list[dict] | None:
    q_url = (qdrant_url or ports.qdrant_url()).rstrip("/")
    e_port = int(embed_port or ports.embed_port())
    collection = os.environ.get("SKILL_COLLECTION", "claude_skills")
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{e_port}/embed",
            data=json.dumps({"text": goal}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            emb = json.loads(resp.read().decode("utf-8"))
        vec = emb.get("vector") if isinstance(emb, dict) else None
        if not isinstance(vec, list) or len(vec) != orca_bots.OPTION_B_DIM:
            return None

        payload: dict = {
            "query": vec,
            "group_by": "name",
            "group_size": 1,
            "limit": limit,
            "with_payload": ["name", "description", "scope", "tier", "path"],
        }
        must_not: list[dict] = []
        if not include_external:
            must_not.append({"key": "tier", "match": {"value": "external"}})
        if not include_foreign:
            must_not.append({"key": "scope", "match": {"any": sorted(_FOREIGN_EXACT_SCOPES)}})
        if must_not:
            payload["filter"] = {"must_not": must_not}
        qreq = urllib.request.Request(
            f"{q_url}/collections/{collection}/points/query/groups",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(qreq, timeout=timeout) as qresp:
            qdata = json.loads(qresp.read().decode("utf-8"))
        groups = ((qdata.get("result") or {}).get("groups")) or []
        out: list[dict] = []
        for grp in groups:
            hits = grp.get("hits") or []
            if not hits:
                continue
            top = hits[0]
            pl = top.get("payload") or {}
            name = str(pl.get("name") or grp.get("id") or "")
            if not name:
                continue
            tier = str(pl.get("tier") or ("external" if str(pl.get("scope", "")).startswith("catalog:") else "installed"))
            out.append(
                {
                    "name": name,
                    "description": str(pl.get("description") or ""),
                    "scope": str(pl.get("scope") or "personal"),
                    "tier": tier,
                    "origin": "external" if tier == "external" else str(pl.get("scope", "claude")).split(":", 1)[0].split("-", 1)[0],
                    "score": round(float(top.get("score", 0.0)), 4),
                    "path": _public_path(str(pl.get("scope") or ""), str(pl.get("path") or "")),
                }
            )
        return out
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def _lexical_candidates(
    goal: str,
    include_external: bool,
    include_foreign: bool = False,
    bot_ctx: dict | None = None,
) -> list[dict]:
    g_tokens = _tokens(goal)
    tiers = (bot_ctx or {}).get("tiers") or {}
    rows: list[dict] = []
    for item in _discover_candidates(include_external=include_external, include_foreign=include_foreign):
        name = item["name"]
        bare = name.split(":", 1)[1] if ":" in name else name
        n_tokens = _tokens(bare)
        d_tokens = _tokens(item.get("description", ""))
        all_tokens = n_tokens | d_tokens
        overlap = len(g_tokens & all_tokens)
        name_hits = len(g_tokens & n_tokens)
        denom = max(1, len(g_tokens))
        lex = (0.55 * overlap + 0.35 * name_hits) / denom
        if name in tiers or bare in tiers:
            lex = max(lex, 0.25)
        score = round(min(0.95, lex), 4)
        rows.append({**item, "score": score})
    rows.sort(key=lambda r: (-float(r["score"]), r["name"]))
    return rows


def recommend_for_brief(
    *,
    goal: str,
    bot: str | None = None,
    top_k: int = 5,
    include_external: bool = False,
    include_foreign: bool = False,
    offline: bool = False,
    qdrant_url: str | None = None,
    embed_port: int | None = None,
) -> dict:
    env_model = os.environ.get("SKILL_EMBED_MODEL") or orca_bots.OPTION_B_MODEL
    dim_raw = os.environ.get("SKILL_VECTOR_SIZE")
    dim = int(dim_raw) if dim_raw and dim_raw.isdigit() else orca_bots.OPTION_B_DIM
    ok_opt, msg_opt = orca_bots.validate_option_b_model(env_model, dim)
    if not ok_opt:
        return {
            "ok": False,
            "error": msg_opt,
            "goal": goal,
            "bot": bot,
            "embed_model": env_model,
            "option_b_compliant": False,
            "recommended_skills": [],
            "compile_brief_args": [],
            "results": [],
        }

    bot_name = (bot or "").strip() or None
    bot_ctx = orca_bots.load_bot_context(bot_name) if bot_name else None
    blocked = _load_blocklist()

    backend = "lexical-fallback"
    candidates: list[dict] | None = None
    if not offline:
        candidates = _semantic_candidates(
            goal,
            limit=max(40, top_k * 8),
            include_external=include_external,
            include_foreign=include_foreign,
            qdrant_url=qdrant_url,
            embed_port=embed_port,
        )
        if candidates is not None:
            backend = "semantic"
    if candidates is None:
        candidates = _lexical_candidates(
            goal,
            include_external=include_external,
            include_foreign=include_foreign,
            bot_ctx=bot_ctx,
        )

    filtered = [
        row
        for row in candidates
        if not _is_blocked(row["name"], blocked) and (include_foreign or not _is_foreign_skill(row))
    ]
    filtered = _dedupe_prefer_native(filtered)
    if bot_name:
        ranked = orca_bots.apply_bot_role_ranking(filtered, bot_name, min_score=0.20)
    else:
        ranked = sorted(filtered, key=lambda r: (-float(r.get("score", 0.0)), str(r.get("name", ""))))

    chosen = ranked[: max(1, int(top_k))]
    names = [str(r["name"]) for r in chosen]
    compile_args: list[str] = []
    for n in names:
        compile_args.extend(["--skills", n])

    out: dict = {
        "ok": True,
        "goal": goal,
        "bot": bot_name,
        "embed_model": env_model,
        "option_b_compliant": True,
        "backend": backend,
        "include_foreign": bool(include_foreign),
        "recommended_skills": names,
        "compile_brief_args": compile_args,
        "results": chosen,
    }
    if bot_ctx:
        out["bot_profile"] = bot_ctx["profile"]
        out["bot_runtime"] = bot_ctx["runtime"]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic JSON skill recommender for owner-lens --mode compile-brief.")
    ap.add_argument("--goal", required=True, help="Delegated task goal text")
    ap.add_argument("--bot", default="", help="Target Orca bot slug (e.g. r-d, builder, butler)")
    ap.add_argument("--top-k", type=int, default=5, help="Maximum skills to recommend")
    ap.add_argument("--include-external", action="store_true", help="Include external/ondemand catalog skills")
    ap.add_argument(
        "--include-foreign",
        action="store_true",
        help="Include cross-harness foreign skill roots (.hermes, .omp, .codex, .opencode, .cline, .cursor, .zcode, .dsh, .commandcode)",
    )
    ap.add_argument("--offline", action="store_true", help="Use deterministic lexical+role fallback without live Qdrant/embed")
    ap.add_argument("--qdrant-url", default=None, help="Override Qdrant URL")
    ap.add_argument("--embed-port", type=int, default=None, help="Override local index-owner embed port")
    ap.add_argument("--json", action="store_true", help="Emit JSON output (always JSON)")
    args = ap.parse_args(argv)

    res = recommend_for_brief(
        goal=args.goal,
        bot=args.bot or None,
        top_k=args.top_k,
        include_external=args.include_external,
        include_foreign=args.include_foreign,
        offline=args.offline,
        qdrant_url=args.qdrant_url,
        embed_port=args.embed_port,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
