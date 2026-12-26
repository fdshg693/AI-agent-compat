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
  // Events whose functions may answer. Nobody waits for the others.
  answers: string[];
  // Event -> what to ask Kilo for, because a function reads it.
  needs: Record<string, string[]>;
} = __AHK_CONFIG__;

const TIMEOUT_MS = 15_000;
// A hook nobody waits for may take longer, such as one that plays a sound to its end.
const UNATTENDED_LIMIT_MS = 600_000;
const SESSION_TIMEOUT_MS = 3_000;
const MESSAGES_TIMEOUT_MS = 10_000;

const wants = (event: string, tool?: unknown): boolean => {
  if (!Object.hasOwn(CONFIG.events, event)) return false;
  const tools = CONFIG.events[event];
  return tools === null || tools.includes(String(tool));
};

// stdout; null when the hook failed; undefined when there is no such interpreter. Never rejects.
function runOnce(
  command: string,
  stdin: string,
  unattended: boolean,
): Promise<string | null | undefined> {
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
      if (unattended) {
        // Only stop waiting, so that the next event gets its turn.
        setTimeout(() => child.kill("SIGKILL"), UNATTENDED_LIMIT_MS).unref();
        child.unref();
      } else {
        child.kill("SIGKILL");
      }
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
async function ask(
  payload: Record<string, unknown>,
  unattended = false,
): Promise<Answer | null> {
  try {
    const stdin = JSON.stringify(payload);
    const commands = process.platform === "win32" ? ["python", "python3"] : ["python3", "python"];
    for (const command of commands) {
      const stdout = await runOnce(command, stdin, unattended);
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

// undefined when the promise fails or takes too long. Never rejects.
async function within(limit: number, start: () => Promise<any>): Promise<any> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const late = new Promise<undefined>((resolve) => {
      timer = setTimeout(() => resolve(undefined), limit);
    });
    return await Promise.race([start(), late]);
  } catch {
    return undefined;
  } finally {
    clearTimeout(timer);
  }
}

type Session = { cwd: string; parent_id: string | null; headless: boolean };

// `kilo run` creates its sessions with `question` denied. The last rule wins.
function isHeadless(info: any): boolean {
  const rules: any[] = Array.isArray(info.permission) ? info.permission : [];
  return rules.filter((rule) => rule?.permission === "question").at(-1)?.action === "deny";
}

const bridge: Plugin = async ({ client, directory, worktree }) => {
  const sdk = client as any;
  const fallback = directory || worktree || process.cwd();
  const sessions = new Map<string, Session>();
  const greeted = new Set<string>();
  let queue: Promise<unknown> = Promise.resolve();

  // One at a time and in order, without holding up Kilo.
  const enqueue = (task: () => Promise<unknown>) => {
    queue = queue.then(task).catch(() => {});
  };

  const readSession = (info: any): Session => ({
    cwd: info.directory || fallback,
    parent_id: info.parentID || null,
    headless: isHeadless(info),
  });

  const findSession = async (id: string): Promise<Session | undefined> => {
    const known = sessions.get(id);
    if (known) return known;
    const got = await within(SESSION_TIMEOUT_MS, () => sdk.session.get({ path: { id } }));
    if (!got?.data) return undefined;
    const found = readSession(got.data);
    sessions.set(id, found);
    return found;
  };

  const findRoot = async (id: string, session: Session) => {
    const passed = new Set([id]);
    while (session.parent_id) {
      id = session.parent_id;
      const parent = passed.has(id) ? undefined : await findSession(id);
      if (!parent) return null;
      passed.add(id);
      session = parent;
    }
    return { id, cwd: session.cwd };
  };

  const lastMessage = async (id: string): Promise<string | null> => {
    const got = await within(MESSAGES_TIMEOUT_MS, () => sdk.session.messages({ path: { id } }));
    const messages: any[] = Array.isArray(got?.data) ? got.data : [];
    const last = messages.filter((message) => message?.info?.role === "assistant").at(-1);
    const parts: any[] = Array.isArray(last?.parts) ? last.parts : [];
    const texts = parts.filter((part) => part?.type === "text" && !part.synthetic);
    return texts.map((part) => String(part.text ?? "")).join("\n") || null;
  };

  // The fields every payload has. parent_id and headless are missing when the session cannot
  // be read. `info` is the session as the event itself describes it.
  const describe = async (event: string, sessionID: unknown, info?: any) => {
    const base = {
      hook_event_name: event,
      session_id: sessionID,
      cwd: fallback,
      pid: process.pid,
    };
    const id = typeof sessionID === "string" ? sessionID : undefined;
    let session: Session | undefined;
    if (id && info) {
      session = readSession(info);
      sessions.set(id, session);
    } else if (id && event !== "session.deleted") {
      // A deleted session cannot be read any more.
      session = await findSession(id);
    }
    const asked: Record<string, unknown> = {};
    for (const need of CONFIG.needs[event] ?? []) {
      if (need === "root_session") asked[need] = id && session ? await findRoot(id, session) : null;
      if (need === "last_message") asked[need] = id ? await lastMessage(id) : null;
    }
    return { ...base, ...session, ...asked };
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
    },

    "tool.execute.after": async (input, output) => {
      // A throw here would turn a finished call into an error.
      try {
        const { tool, sessionID, callID, args } = input as any;
        if (!wants("tool.execute.after", tool)) return;
        const result = output as any;
        const answer = await ask({
          ...(await describe("tool.execute.after", sessionID)),
          tool_name: tool,
          tool_input: args ?? result.args ?? {},
          tool_use_id: callID,
          tool_response: Array.isArray(result.content) ? result.content : result.output,
        });
        const texts = contextOf(answer);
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
        const events = ["chat.message"];
        if (!greeted.has(sessionID)) events.unshift("session.first_message");
        greeted.add(sessionID);
        const wanted = events.filter((event) => wants(event));
        const payload = async (event: string) => ({
          ...(await describe(event, sessionID)),
          prompt,
        });
        // In line with the bus events: a message may take back what an earlier event showed.
        for (const event of wanted.filter((item) => !CONFIG.answers.includes(item))) {
          enqueue(async () => ask(await payload(event), true));
        }
        const texts: string[] = [];
        for (const event of wanted.filter((item) => CONFIG.answers.includes(item))) {
          texts.push(...contextOf(await ask(await payload(event))));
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
      const { type, properties } = (event ?? {}) as any;
      const names = [type];
      // Not session.idle: Kilo sends both for the same moment.
      if (type === "session.status" && properties?.status?.type === "idle") {
        names.push("session.status.idle");
      }
      const sessionID = properties?.sessionID ?? properties?.info?.id;
      let info: any;
      if (/^session\.(created|updated|deleted)$/.test(type)) {
        // An update without a folder may hold only what changed.
        const whole = type !== "session.updated" || properties?.info?.directory;
        info = whole ? properties?.info : undefined;
      }
      for (const name of names.filter((item) => wants(item))) {
        enqueue(async () =>
          ask({ ...(await describe(name, sessionID, info)), properties }, true),
        );
      }
      if (type === "session.deleted") {
        enqueue(async () => {
          sessions.delete(sessionID);
          greeted.delete(sessionID);
        });
      }
    },
  };
};

export default { id: CONFIG.id.replaceAll("_", "-"), server: bridge };
