// Kilo sidecar for the `agent_mailbox` scenario: on the first message of a session, asks the
// sibling agent_mailbox.py what arrived and adds the answer to that message for the model.
//
// Python gets { cwd } on stdin and prints { additionalContext }. Everything is awaited, never
// run synchronously: a blocking call would stop the whole Kilo server.
// Kilo passes the v2 session shape; the types of @kilocode/plugin are older, so use it loosely.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { Plugin } from "@kilocode/plugin";

// Python cuts the network off after 4 seconds; this only covers a git or a Python that hangs.
const PYTHON_TIMEOUT_MS = 15_000;

function pluginDir(): string {
  try {
    return path.dirname(fileURLToPath(import.meta.url));
  } catch {
    return process.cwd();
  }
}

function pythonScript(): string | null {
  const source = path.join(pluginDir(), "agent_mailbox.py");
  return existsSync(source) ? source : null;
}

// stdout of one run, or null when the interpreter itself cannot be started. Never rejects.
function runOnce(cmd: string, script: string, stdin: string): Promise<string | null> {
  return new Promise((resolve) => {
    let child: ReturnType<typeof spawn>;
    try {
      child = spawn(cmd, [script], {
        stdio: ["pipe", "pipe", "ignore"],
        timeout: PYTHON_TIMEOUT_MS,
        windowsHide: true,
      });
    } catch {
      resolve(null);
      return;
    }
    const chunks: Buffer[] = [];
    child.stdout?.on("data", (chunk) => chunks.push(chunk));
    child.on("error", (error: NodeJS.ErrnoException) => {
      resolve(error.code === "ENOENT" ? null : "");
    });
    child.on("close", () => resolve(Buffer.concat(chunks).toString("utf8")));
    child.stdin?.on("error", () => {});
    child.stdin?.end(stdin);
  });
}

async function askPython(script: string, cwd: string): Promise<string> {
  const commands = process.platform === "win32" ? ["python", "python3"] : ["python3", "python"];
  for (const cmd of commands) {
    const stdout = await runOnce(cmd, script, JSON.stringify({ cwd }));
    if (stdout === null) continue;
    const extra = stdout.trim() ? JSON.parse(stdout).additionalContext : "";
    return typeof extra === "string" ? extra : "";
  }
  return "";
}

// `kilo run` creates its sessions with `question` denied: nobody can be asked.
function isHeadless(session: any): boolean {
  const rules: any[] = Array.isArray(session?.permission) ? session.permission : [];
  return rules.filter((rule) => rule?.permission === "question").at(-1)?.action === "deny";
}

// Parts are ordered by ID: "prt_", the time in 12 hex digits, then 14 random characters.
function partID(): string {
  const time = BigInt.asUintN(48, BigInt(Date.now()) * 0x1000n + 0xfffn);
  return `prt_${time.toString(16).padStart(12, "0")}${randomBytes(7).toString("hex")}`;
}

const agentMailbox: Plugin = async ({ client, directory, worktree }) => {
  const script = pythonScript();
  const sdk = client as any;
  // Per process: a session that is opened again later may be told again.
  const seen = new Set<string>();

  return {
    "chat.message": async (input, output) => {
      try {
        const { sessionID } = input as { sessionID?: string };
        if (!script || !sessionID || seen.has(sessionID)) return;
        seen.add(sessionID);

        // A session that cannot be read counts as interactive.
        const session = await sdk.session
          .get({ path: { id: sessionID } })
          .then((result: any) => result?.data)
          .catch(() => undefined);
        if (session?.parentID || isHeadless(session)) return;

        const cwd = session?.directory || directory || worktree || process.cwd();
        const text = await askPython(script, cwd);
        if (!text) return;
        const { message, parts } = output as { message?: { id?: string }; parts: any[] };
        const messageID = message?.id ?? parts[0]?.messageID;
        if (!messageID) return;
        parts.push({ id: partID(), sessionID, messageID, type: "text", text, synthetic: true });
      } catch {
        // Never fail the message of the user.
      }
    },
  };
};

export default { id: "agent-mailbox", server: agentMailbox };
