/**
 * skill-concierge — Pi extension adapter (mirrors adapters/omp + pi-context-gate event surface).
 *
 * 1. `before_agent_start`: runs hooks/scripts/agy_preinvocation.py --harness pi via bounded async
 *    spawn (non-blocking, fail-open, zero raw prompt leaked to ledger — q_len + q_hash only) and
 *    injects matching off-core skill hints as a hidden custom message.
 * 2. `tool_result`: observes Pi MCP `skill-search` calls (`mcp__skill_search__*` for
 *    search_skills, consult_candidates, get_skill, materialize_skill, including codemode-nested
 *    calls) and appends `harness="pi"` rows to skill-invocation-ledger.log with zero raw prompt,
 *    query, body, or result content.
 */
import { spawn } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { appendFile, mkdir } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

interface PiContext {
  cwd?: string;
  sessionManager?: { getSessionId?: () => string };
}
interface BeforeAgentStartEvent {
  messageType?: string;
  prompt?: string;
}
interface ToolResultEvent {
  toolName?: string;
  input?: Record<string, unknown>;
  isError?: boolean;
}
interface PiExtensionAPI {
  on(event: "before_agent_start", handler: (e: BeforeAgentStartEvent, ctx: PiContext) => Promise<unknown>): void;
  on(event: "tool_result", handler: (e: ToolResultEvent, ctx: PiContext) => unknown): void;
}
export interface PiAdapterConfig {
  pythonBin: string;
  hintsScript: string;
  timeoutMs: number;
  killGraceMs: number;
  logDir?: string;
  settingsPath: string;
}

const MAX_REPLY_CHARS = 64 * 1024;
const MAX_NAME_CHARS = 128;
const SKILL_SEARCH_RE = /^mcp__(?:.*_)?skill[_-]search__(search_skills|consult_candidates|get_skill|materialize_skill)$/;
const TOOL_EVENTS: Record<string, string> = {
  search_skills: "search",
  consult_candidates: "consult",
  get_skill: "get_skill",
  materialize_skill: "materialize",
};

function resolvePluginRoot(): string {
  const envRoot = process.env.SKILL_CONCIERGE_ROOT;
  if (envRoot && existsSync(join(envRoot, "hooks/scripts/agy_preinvocation.py"))) return envRoot;
  try {
    const here = dirname(realpathSync(fileURLToPath(import.meta.url)));
    const sibling = resolve(here, "../..");
    if (existsSync(join(sibling, "hooks/scripts/agy_preinvocation.py"))) return sibling;
  } catch { /* fall through */ }
  return join(homedir(), "in-PROD/MY-WORKBENCH/skill-concierge");
}

const DEFAULTS: PiAdapterConfig = {
  pythonBin: process.env.SKILL_CONCIERGE_PYTHON || "python3",
  hintsScript: join(resolvePluginRoot(), "hooks/scripts/agy_preinvocation.py"),
  timeoutMs: 1500,
  killGraceMs: 250,
  settingsPath: process.env.PI_AGENT_SETTINGS || join(homedir(), ".pi/agent/settings.json"),
};

function sessionIdOf(ctx: PiContext): string {
  try { return ctx?.sessionManager?.getSessionId?.() ?? ""; } catch { return ""; }
}

function loadCoreSkills(settingsPath: string): string[] {
  try {
    const parsed = JSON.parse(readFileSync(settingsPath, "utf8")) as { skills?: unknown };
    if (!Array.isArray(parsed?.skills)) return [];
    const out: string[] = [];
    for (const raw of parsed.skills) {
      if (typeof raw !== "string") continue;
      const entry = raw.trim().replace(/^\+/, "").replace(/\/+$/, "");
      if (!entry || entry.startsWith("!") || entry.endsWith("*")) continue;
      const name = basename(entry);
      if (name) out.push(name);
    }
    return out;
  } catch {
    return [];
  }
}

function runHints(cfg: PiAdapterConfig, payload: Record<string, unknown>): Promise<string | undefined> {
  return new Promise((done) => {
    if (!existsSync(cfg.hintsScript)) return done(undefined);
    let child: ReturnType<typeof spawn>;
    try {
      child = spawn(cfg.pythonBin, [cfg.hintsScript, "--harness", "pi"], {
        env: { ...process.env, SKILL_CONCIERGE_HARNESS: "pi" },
        stdio: ["pipe", "pipe", "ignore"],
      });
    } catch {
      return done(undefined);
    }
    let stdout = "", stopped = false;
    let killTimer: ReturnType<typeof setTimeout> | undefined;
    const clear = () => { clearTimeout(deadline); if (killTimer) clearTimeout(killTimer); };
    const stop = () => {
      if (stopped) return;
      stopped = true;
      clearTimeout(deadline);
      done(undefined);
      child.stdout?.destroy();
      try { child.kill("SIGTERM"); } catch { /* gone */ }
      killTimer = setTimeout(() => { try { child.kill("SIGKILL"); } catch { /* gone */ } }, cfg.killGraceMs);
    };
    const deadline = setTimeout(stop, cfg.timeoutMs);
    child.on("error", () => { clear(); done(undefined); });
    child.on("exit", () => { if (killTimer) clearTimeout(killTimer); });
    child.on("close", (code) => { clear(); done(stopped || code !== 0 ? undefined : stdout); });
    child.stdout?.setEncoding("utf8").on("data", (chunk: string) => {
      if ((stdout += chunk).length > MAX_REPLY_CHARS) stop();
    });
    child.stdin?.on("error", () => {});
    child.stdin?.end(JSON.stringify(payload));
  });
}

let ledgerChain: Promise<void> = Promise.resolve();

function appendLedger(cfg: PiAdapterConfig, ev: Record<string, unknown>): void {
  if (process.env.ENFORCER_LEDGER === "0") return;
  const logDir = cfg.logDir || process.env.SKILL_CONCIERGE_LOG?.trim() || join(homedir(), ".claude/skill-concierge/logs");
  ledgerChain = ledgerChain
    .then(() => mkdir(logDir, { recursive: true }))
    .then(() => appendFile(join(logDir, "skill-invocation-ledger.log"), `${JSON.stringify(ev)}\n`, "utf8"))
    .catch(() => { /* fail-silent telemetry */ });
}

export default function skillConcierge(pi: PiExtensionAPI, overrides: Partial<PiAdapterConfig> = {}): void {
  const cfg: PiAdapterConfig = { ...DEFAULTS, ...overrides };

  pi.on("before_agent_start", async (event, ctx) => {
    try {
      if (event?.messageType && event.messageType !== "user") return undefined;
      const trimmed = typeof event?.prompt === "string" ? event.prompt.trim() : "";
      if (!trimmed) return undefined;
      const raw = await runHints(cfg, {
        conversationId: sessionIdOf(ctx),
        invocationNum: 0,
        lastUserInput: trimmed,
        cwd: ctx?.cwd || "",
        coreSkills: loadCoreSkills(cfg.settingsPath),
      });
      if (!raw?.trim()) return undefined;
      const parsed = JSON.parse(raw) as { injectSteps?: Array<{ systemMessage?: { systemMessage?: string } }> };
      const text = parsed?.injectSteps?.[0]?.systemMessage?.systemMessage?.trim();
      if (!text) return undefined;
      return { message: { customType: "skill-concierge", content: text, display: false } };
    } catch {
      return undefined;
    }
  });

  pi.on("tool_result", (event, ctx) => {
    try {
      if (event?.isError) return undefined;
      const toolName = typeof event?.toolName === "string" ? event.toolName : "";
      const match = SKILL_SEARCH_RE.exec(toolName);
      if (!match) return undefined;
      const evKind = TOOL_EVENTS[match[1]];
      if (!evKind) return undefined;
      const ev: Record<string, unknown> = {
        t: Math.round(Date.now()) / 1000,
        sid: sessionIdOf(ctx),
        ev: evKind,
        harness: "pi",
      };
      if (evKind === "get_skill" || evKind === "materialize") {
        const rawName = event?.input?.name;
        ev.name = typeof rawName === "string" ? rawName.trim().slice(0, MAX_NAME_CHARS) : "";
      }
      appendLedger(cfg, ev);
    } catch {
      // fail-silent telemetry
    }
    return undefined;
  });
}
