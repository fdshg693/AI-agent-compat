// Connects Kilo's plugin API to the hook in the Python file next to this one.
//
// Python gets one JSON on stdin and prints { deny } or { additionalContext } (or nothing).
// Everything is awaited, never run synchronously: a blocking call would stop all of Kilo.
// Kilo passes newer shapes than the types of @kilocode/plugin describe, so use them loosely.
import { type ChildProcessByStdio, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import path from "node:path";
import type { Readable, Writable } from "node:stream";
import { fileURLToPath } from "node:url";
import type { Plugin } from "@kilocode/plugin";

type Answer = { deny?: unknown; additionalContext?: unknown };

const CONFIG: {
  id: string;
  script: string;
  // Block a tool call when the hook itself cannot run.
  failClosed: boolean;
  // Event -> the tools it is wanted for; null: always.
  events: Record<string, string[] | null>;
} = __AHK_CONFIG__;

const TIMEOUT_MS = 15_000;
const SESSION_TIMEOUT_MS = 3_000;
// Context of calls that never finish must not pile up.
const MAX_PENDING = 200;

const wants = (event: string, tool?: unknown): boolean => {
  if (!Object.hasOwn(CONFIG.events, event)) return false;
  const tools = CONFIG.events[event];
  return tools === null || tools.includes(String(tool));
};

// stdout; null when the hook failed; undefined when there is no such interpreter. Never rejects.
function runOnce(command: string, stdin: string): Promise<string | null | undefined> {
  return new Promise((resolve) => {
    const script = path.join(path.dirname(fileURLToPath(import.meta.url)), CONFIG.script);
    const failed = (error: any) => resolve(error?.code === "ENOENT" ? undefined : null);
    let child: ChildProcessByStdio<Writable, Readable, null>;
    try {
      child = spawn(command, [script], {
        stdio: ["pipe", "pipe", "ignore"],
        windowsHide: true,
      });
    } catch (error) {
      failed(error);
      return;
    }
    // Do not wait for "close" here: a grandchild may keep the pipe open.
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      child.stdout.destroy();
      resolve(null);
    }, TIMEOUT_MS);
    const chunks: Buffer[] = [];
    child.stdout.on("data", (chunk) => chunks.push(chunk));
    child.on("error", (error) => {
      clearTimeout(timer);
      failed(error);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve(code === 0 ? Buffer.concat(chunks).toString("utf8") : null);
    });
    child.stdin.on("error", () => {});
    child.stdin.end(stdin);
  });
}

// null: the hook could not run or gave no usable answer. Never rejects.
async function ask(payload: Record<string, unknown>): Promise<Answer | null> {
  try {
    const stdin = JSON.stringify(payload);
    const commands = process.platform === "win32" ? ["python", "python3"] : ["python3", "python"];
    for (const command of commands) {
      const stdout = await runOnce(command, stdin);
      // Only a missing interpreter is a reason to try the next one: the hook has not run yet.
      if (stdout === undefined) continue;
      if (stdout === null) return null;
      const answer = stdout.trim() ? JSON.parse(stdout) : {};
      return answer !== null && typeof answer === "object" ? answer : null;
    }
  } catch {
    // Fall through.
  }
  return null;
}

const contextOf = (answer: Answer | null): string[] => {
  const text = answer?.additionalContext;
  return typeof text === "string" && text.trim() ? [text] : [];
};

// Parts are ordered by ID: "prt_", the time in 12 hex digits, then random characters.
function partID(): string {
  const time = BigInt.asUintN(48, BigInt(Date.now()) * 0x1000n + 0xfffn);
  return `prt_${time.toString(16).padStart(12, "0")}${randomBytes(7).toString("hex")}`;
}

function appendToResult(output: any, texts: string[]): void {
  const text = `<system-reminder>\n${texts.join("\n\n")}\n</system-reminder>`;
  // Kilo builds the result of an MCP tool from content and ignores output.
  if (Array.isArray(output.content)) output.content.push({ type: "text", text });
  else output.output = `${typeof output.output === "string" ? output.output : ""}\n\n${text}\n`;
}

const bridge: Plugin = async ({ client, directory, worktree }) => {
  const sdk = client as any;
  const fallback = directory || worktree || process.cwd();
  const sessions = new Map<string, { cwd: string; parent_id: string | null }>();
  const greeted = new Set<string>();
  // Context from before a tool call, for its result.
  const pending = new Map<string, string[]>();
  let queue: Promise<unknown> = Promise.resolve();

  // The fields every payload has. parent_id is missing when the session cannot be read.
  const describe = async (event: string, sessionID: unknown) => {
    const base = { hook_event_name: event, session_id: sessionID, cwd: fallback };
    if (typeof sessionID !== "string") return base;
    let known = sessions.get(sessionID);
    if (!known) {
      let timer: ReturnType<typeof setTimeout> | undefined;
      try {
        const late = new Promise<undefined>((resolve) => {
          timer = setTimeout(() => resolve(undefined), SESSION_TIMEOUT_MS);
        });
        const got = await Promise.race([sdk.session.get({ path: { id: sessionID } }), late]);
        const data = got?.data;
        if (data) {
          known = { cwd: data.directory || fallback, parent_id: data.parentID ?? null };
          sessions.set(sessionID, known);
        }
      } catch {
        // Unknown session.
      } finally {
        clearTimeout(timer);
      }
    }
    return { ...base, ...known };
  };

  return {
    "tool.execute.before": async (input, output) => {
      const { tool, sessionID, callID } = input as any;
      if (!wants("tool.execute.before", tool)) return;
      const answer = await ask({
        ...(await describe("tool.execute.before", sessionID)),
        tool_name: tool,
        tool_input: (output as any)?.args ?? {},
        tool_use_id: callID,
      });
      // Throwing is how a plugin denies a call, so nothing here may catch it.
      if (answer === null && CONFIG.failClosed) {
        throw new Error(`Blocked because the hook '${CONFIG.id}' did not run.`);
      }
      if (typeof answer?.deny === "string") throw new Error(answer.deny);
      const texts = contextOf(answer);
      if (!texts.length) return;
      pending.set(`${sessionID}:${callID}`, texts);
      if (pending.size > MAX_PENDING) pending.delete(pending.keys().next().value as string);
    },

    "tool.execute.after": async (input, output) => {
      // A throw here would turn a finished call into an error.
      try {
        const { tool, sessionID, callID, args } = input as any;
        const key = `${sessionID}:${callID}`;
        const texts = [...(pending.get(key) ?? [])];
        pending.delete(key);
        if (wants("tool.execute.after", tool)) {
          const result = output as any;
          const answer = await ask({
            ...(await describe("tool.execute.after", sessionID)),
            tool_name: tool,
            tool_input: args ?? result.args ?? {},
            tool_use_id: callID,
            tool_response: Array.isArray(result.content) ? result.content : result.output,
          });
          texts.push(...contextOf(answer));
        }
        if (texts.length) appendToResult(output, texts);
      } catch {
        // The tool has already run.
      }
    },

    "chat.message": async (input, output) => {
      // A throw here would lose the user's message.
      try {
        const { sessionID } = input as any;
        const { message, parts } = output as any;
        const prompt = parts
          .filter((part: any) => part?.type === "text" && !part.synthetic)
          .map((part: any) => part.text)
          .join("\n");
        const texts: string[] = [];
        for (const event of ["session.first_message", "chat.message"]) {
          if (event === "session.first_message") {
            if (greeted.has(sessionID)) continue;
            greeted.add(sessionID);
          }
          if (!wants(event)) continue;
          texts.push(...contextOf(await ask({ ...(await describe(event, sessionID)), prompt })));
        }
        const messageID = message?.id ?? parts[0]?.messageID;
        if (!texts.length || !messageID) return;
        const text = texts.join("\n\n");
        parts.push({ id: partID(), sessionID, messageID, type: "text", text, synthetic: true });
      } catch {
        // Keep the message as it was.
      }
    },

    event: async ({ event }) => {
      const { type, properties } = event as any;
      const names = [type];
      if (type === "session.status" && properties?.status?.type === "idle") {
        names.push("session.status.idle");
      }
      for (const name of names.filter((item) => wants(item))) {
        // One at a time and in order, without holding up Kilo.
        queue = queue
          .then(async () => {
            const sessionID = properties?.sessionID ?? properties?.info?.id;
            await ask({ ...(await describe(name, sessionID)), properties });
          })
          .catch(() => {});
      }
    },
  };
};

export default { id: CONFIG.id.replaceAll("_", "-"), server: bridge };
