"""Orca fleet parity, Option B embedding guard (embeddinggemma-2:270m / 768-dim),
and per-bot role-aware ranking for Antigravity (agy), Claude, and Pi bots.

Stdlib-only so both the MCP engine and offline CLI helpers can share one source of truth.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

OPTION_B_MODEL = "embeddinggemma-2:270m"
OPTION_B_DIM = 768
DISALLOWED_EMBED_TOKENS = ("qwen", "bge")

TIER_BOOSTS = {
    "bot_extra": 0.06,
    "bot_local": 0.06,
    "profile": 0.04,
    "core": 0.02,
}
ROLE_BOOST_MIN_SCORE = 0.25
PLUGIN_ID = "skill-concierge@skill-concierge"


def default_bots_dir() -> Path:
    raw = os.environ.get("SKILL_ORCA_BOTS_DIR", "").strip()
    if raw:
        return Path(os.path.expanduser(os.path.expandvars(raw)))
    return Path.home() / ".orca" / "bots"


def default_profiles_path(bots_dir: Path | None = None) -> Path:
    raw = os.environ.get("SKILL_ORCA_BOT_PROFILES", "").strip()
    if raw:
        return Path(os.path.expanduser(os.path.expandvars(raw)))
    base = bots_dir or default_bots_dir()
    return base / "chief-of-staff" / ".orca" / "bot-profiles.json"


def validate_option_b_model(model: str, dim: int | None = None) -> tuple[bool, str]:
    """Enforce Embeddings Option B: strictly embeddinggemma-2:270m (768-dim), NO Qwen/BGE."""
    m = str(model or "").strip()
    low = m.lower()
    if not m:
        return False, "embedder model is empty (expected embeddinggemma-2:270m)"
    for bad in DISALLOWED_EMBED_TOKENS:
        if bad in low:
            return False, f"disallowed embedder model {m!r} (Option B prohibits Qwen/BGE)"
    if m != OPTION_B_MODEL:
        return False, f"non-Option-B model {m!r} (expected {OPTION_B_MODEL!r})"
    if dim is not None and int(dim) != OPTION_B_DIM:
        return False, f"non-Option-B embedding dimension {dim} (expected {OPTION_B_DIM})"
    return True, "ok"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def infer_bot(explicit: str | None = None, bots_dir: Path | None = None) -> str | None:
    """Resolve active Orca bot slug from explicit arg, SKILL_CONCIERGE_BOT, or CWD inside bots_dir."""
    if explicit and str(explicit).strip():
        return str(explicit).strip()
    env_bot = os.environ.get("SKILL_CONCIERGE_BOT", "").strip()
    if env_bot:
        return env_bot
    bdir = bots_dir or default_bots_dir()
    try:
        cwd = Path.cwd().resolve()
        root = bdir.resolve()
        rel = cwd.relative_to(root)
        if rel.parts and (root / rel.parts[0] / "bot.json").is_file():
            return rel.parts[0]
    except (OSError, ValueError):
        pass
    return None


def _bot_installed_skills(bot_dir: Path) -> tuple[set[str], set[str]]:
    """Return (linked_or_installed_names, bot_local_names) for one bot directory."""
    installed: set[str] = set()
    local_only: set[str] = set()
    for rel in (".agents/skills", ".claude/skills", ".pi/skills"):
        d = bot_dir / rel
        if not d.is_dir():
            continue
        try:
            for entry in d.iterdir():
                if entry.name.startswith("."):
                    continue
                if (entry / "SKILL.md").is_file():
                    installed.add(entry.name)
        except OSError:
            continue
    local_dir = bot_dir / "skills"
    if local_dir.is_dir():
        try:
            for entry in local_dir.iterdir():
                if entry.name.startswith("."):
                    continue
                if (entry / "SKILL.md").is_file():
                    local_only.add(entry.name)
                    installed.add(entry.name)
        except OSError:
            pass
    return installed, local_only


def load_bot_context(
    bot: str,
    bots_dir: Path | None = None,
    profiles_path: Path | None = None,
) -> dict:
    """Load runtime, role profile, installed set, and role-tier boosts for `bot`."""
    bdir = bots_dir or default_bots_dir()
    ppath = profiles_path or default_profiles_path(bdir)
    cfg = _read_json(ppath)
    bot_dir = bdir / bot
    bot_json = _read_json(bot_dir / "bot.json")
    bot_meta = (cfg.get("bots") or {}).get(bot, {}) if isinstance(cfg.get("bots"), dict) else {}

    runtime = str(bot_json.get("agent") or bot_meta.get("runtime") or "unknown").strip() or "unknown"
    profile_name = str(bot_meta.get("profile") or "core").strip() or "core"

    tiers: dict[str, str] = {}
    core_skills = ((cfg.get("core_floor") or {}).get("skills") or []) if isinstance(cfg.get("core_floor"), dict) else []
    for s in core_skills:
        if isinstance(s, str) and s:
            tiers[s] = "core"

    prof_obj = (cfg.get("profiles") or {}).get(profile_name, {}) if isinstance(cfg.get("profiles"), dict) else {}
    for s in prof_obj.get("extra_skills") or []:
        if isinstance(s, str) and s:
            tiers[s] = "profile"

    installed, local_only = _bot_installed_skills(bot_dir) if bot_dir.is_dir() else (set(), set())
    for s in installed:
        tiers.setdefault(s, "profile")
    for s in local_only:
        tiers[s] = "bot_local"

    for s in bot_meta.get("extra_skills") or []:
        if isinstance(s, str) and s:
            tiers[s] = "bot_extra"

    return {
        "bot": bot,
        "runtime": runtime,
        "profile": profile_name,
        "installed": installed,
        "tiers": tiers,
    }


def apply_bot_role_ranking(
    rows: list[dict],
    bot: str,
    *,
    min_score: float = ROLE_BOOST_MIN_SCORE,
    bots_dir: Path | None = None,
    profiles_path: Path | None = None,
) -> list[dict]:
    """Deterministically re-rank search rows using `bot`'s role profile & installed skills."""
    ctx = load_bot_context(bot, bots_dir=bots_dir, profiles_path=profiles_path)
    tiers = ctx["tiers"]
    installed = ctx["installed"]
    out = []
    for row in rows:
        item = dict(row)
        name = str(item.get("name", ""))
        bare = name.split(":", 1)[1] if ":" in name else name
        base = float(item.get("score", 0.0))
        tier = tiers.get(name) or tiers.get(bare)
        boost = TIER_BOOSTS.get(tier, 0.0) if (tier and base >= min_score) else 0.0
        item["base_score"] = round(base, 4)
        if boost > 0.0:
            item["score"] = round(min(1.0, base + boost), 4)
            item["role_boost"] = boost
            item["bot_tier"] = tier
        item["bot_installed"] = (name in installed or bare in installed)
        out.append(item)
    out.sort(key=lambda r: (-float(r.get("score", 0.0)), -float(r.get("base_score", 0.0)), str(r.get("name", ""))))
    return out


_WRAPPER_MODEL_RE = re.compile(r'SKILL_EMBED_MODEL[^"\n]*["\']([^"\'}]+)["\']')


def _wrapper_model(wrapper_path: Path) -> str | None:
    try:
        txt = wrapper_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in txt.splitlines():
        if "SKILL_EMBED_MODEL" not in line or line.lstrip().startswith("#"):
            continue
        if ":-" in line:
            part = line.split(":-", 1)[1].split("}", 1)[0].strip().strip("\"'")
            if part:
                return part
        m = _WRAPPER_MODEL_RE.search(line)
        if m:
            return m.group(1).strip()
    return None


def _plugin_provides_skill_search(bot_dir: Path, user_settings: Path, plugin_registry: Path) -> bool:
    """True when this bot's Claude session gets `skill-search` from the skill-concierge plugin:
    switched on in `enabledPlugins` (user settings, then the bot's project and local settings; the
    later file wins) and installed for the user with an `.mcp.json` that declares the server. The
    fleet sync writes no direct `.orca/bot-tools.json` entry for such a bot."""
    enabled = False
    for f in (user_settings, bot_dir / ".claude" / "settings.json", bot_dir / ".claude" / "settings.local.json"):
        layer = _read_json(f).get("enabledPlugins")
        if isinstance(layer, dict) and PLUGIN_ID in layer:
            enabled = layer[PLUGIN_ID] is True
    plugins = _read_json(plugin_registry).get("plugins")
    if not enabled or not isinstance(plugins, dict):
        return False
    for entry in plugins.get(PLUGIN_ID) or []:
        if not isinstance(entry, dict) or entry.get("scope", "user") != "user" or not entry.get("installPath"):
            continue
        mcp = _read_json(Path(str(entry["installPath"])) / ".mcp.json")
        servers = mcp.get("mcpServers", mcp)
        if isinstance(servers, dict) and "skill-search" in servers:
            return True
    return False


def audit_orca_fleet(
    bots_dir: Path | None = None,
    profiles_path: Path | None = None,
    user_settings: Path | None = None,
    plugin_registry: Path | None = None,
) -> dict:
    """Audit live Orca bots for agy/claude/pi parity and strict Option B embeddinggemma-2:270m."""
    bdir = bots_dir or default_bots_dir()
    claude_dir = Path.home() / ".claude"
    user_settings = user_settings or claude_dir / "settings.json"
    plugin_registry = plugin_registry or claude_dir / "plugins" / "installed_plugins.json"
    ppath = profiles_path or default_profiles_path(bdir)
    if not bdir.is_dir():
        return {"ok": True, "installed": False, "bots": {}, "problems": []}
    cfg = _read_json(ppath)
    bots_cfg = cfg.get("bots") if isinstance(cfg.get("bots"), dict) else {}

    targets: list[str] = []
    if bots_cfg:
        for name, meta in sorted(bots_cfg.items()):
            if not isinstance(meta, dict):
                continue
            if meta.get("status") in ("paused", "deactivated") or meta.get("managed") is False:
                continue
            targets.append(name)
    else:
        for p in sorted(bdir.iterdir()):
            if p.is_dir() and (p / "bot.json").is_file():
                targets.append(p.name)

    problems: list[str] = []
    bot_reports: dict[str, dict] = {}
    for name in targets:
        bot_dir = bdir / name
        if not bot_dir.is_dir():
            problems.append(f"{name}: bot dir missing ({bot_dir})")
            continue
        bot_json = _read_json(bot_dir / "bot.json")
        runtime = str(bot_json.get("agent") or (bots_cfg.get(name) or {}).get("runtime") or "?")
        b_probs: list[str] = []
        via_plugin = False

        wrapper = bot_dir / ".orca" / "wrappers" / "skill-search-mcp.sh"
        if not wrapper.is_file():
            b_probs.append("missing .orca/wrappers/skill-search-mcp.sh")
        else:
            model = _wrapper_model(wrapper)
            if model:
                ok_m, msg_m = validate_option_b_model(model)
                if not ok_m:
                    b_probs.append(f"wrapper embed model invalid: {msg_m}")

        if runtime == "antigravity":
            plug = bot_dir / ".agents" / "plugins" / "bot-mcps"
            cfg_path = plug / "mcp_config.json"
            if not cfg_path.exists() or cfg_path.is_symlink():
                b_probs.append("missing or symlinked .agents/plugins/bot-mcps/mcp_config.json")
            else:
                mode = stat.S_IMODE(cfg_path.lstat().st_mode)
                if mode != 0o600:
                    b_probs.append(f"mcp_config.json mode {mode:o} != 600")
                mcps = _read_json(cfg_path).get("mcpServers") or {}
                if "skill-search" not in mcps:
                    b_probs.append("bot-mcps mcp_config.json missing skill-search")
            rules_md = plug / "rules" / "AGENTS.md"
            if not rules_md.is_file() or "bot-mcps_skill-search" not in rules_md.read_text(encoding="utf-8", errors="replace"):
                b_probs.append("bot-mcps rules/AGENTS.md missing bot-mcps_skill-search")
        elif runtime in ("claude", "pi"):
            bt_path = bot_dir / ".orca" / "bot-tools.json"
            bt = _read_json(bt_path)
            servers = [s.get("name") for s in (bt.get("servers") or []) if isinstance(s, dict)]
            if "skill-search" not in servers:
                # `direct_mcps` asks the fleet sync for a direct entry even when a plugin has it.
                direct = (bots_cfg.get(name) or {}).get("direct_mcps") or []
                if (runtime == "claude" and "skill-search" not in direct
                        and _plugin_provides_skill_search(bot_dir, user_settings, plugin_registry)):
                    via_plugin = True
                else:
                    b_probs.append(".orca/bot-tools.json missing skill-search")

        bot_reports[name] = {"runtime": runtime, "ok": not b_probs, "problems": b_probs,
                             "skill_search_via_plugin": via_plugin}
        problems.extend(f"{name}: {p}" for p in b_probs)

    return {"ok": not problems, "installed": True, "bots": bot_reports, "problems": problems}
