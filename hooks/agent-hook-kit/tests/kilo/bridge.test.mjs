// Started by test_kilo_bridge.py, which builds the same hook with on_error "pass" (OPEN) and
// "deny" (CLOSED).
import { strict as assert } from "node:assert";
import { copyFile, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, test } from "node:test";
import { pathToFileURL } from "node:url";

const { OPEN, CLOSED, RESULT } = process.env;
const SESSIONS = {
  root: { id: "root", directory: "/project" },
  child: { id: "child", directory: "/project", parentID: "root" },
};
const client = {
  session: {
    get: async ({ path }) => {
      if (path.id === "broken") throw new Error("unreachable");
      return { data: SESSIONS[path.id] };
    },
  },
};
const wrapped = (text) => `<system-reminder>\n${text}\n</system-reminder>`;

const load = async (folder) => {
  const { default: plugin } = await import(pathToFileURL(join(folder, "demo.ts")).href);
  return { id: plugin.id, hooks: await plugin.server({ client, directory: "/fallback" }) };
};
const seen = () =>
  readFile(RESULT, "utf8").then(
    (text) => text.trim().split("\n").map((line) => JSON.parse(line)),
    () => [],
  );
const call = async (hooks, tool, args, { sessionID = "root", callID = "c1", output } = {}) => {
  await hooks["tool.execute.before"]({ tool, sessionID, callID }, { args });
  const result = output ?? { title: "", output: "done", metadata: {} };
  await hooks["tool.execute.after"]({ tool, sessionID, callID, args }, result);
  return result;
};

beforeEach(() => rm(RESULT, { force: true }));

test("a denial is thrown with the hook's reason", async () => {
  const { id, hooks } = await load(OPEN);
  assert.equal(id, "demo");
  await assert.rejects(call(hooks, "bash", { command: "rm" }), { message: "no 日本" });
});

test("context from before and after ends up in the result", async () => {
  const { hooks } = await load(OPEN);
  const args = { command: "ls" };
  const { output } = await call(hooks, "bash", args);
  assert.equal(output, `done\n\n${wrapped("before\n\nafter")}\n`);
  assert.deepEqual(args, { command: "ls" });
  const [[, subagent, cwd, raw], [name, , , after]] = await seen();
  assert.deepEqual([subagent, cwd, raw.tool_use_id], ["no", "/project", "c1"]);
  assert.deepEqual([name, after.tool_response], ["AfterTool", "done"]);
});

test("a function that adds context does not run for a call that never finishes", async () => {
  const { hooks } = await load(OPEN);
  const input = { tool: "bash", sessionID: "root", callID: "c1" };
  await hooks["tool.execute.before"](input, { args: { command: "ls" } });
  assert.deepEqual(await seen(), []);
});

test("an MCP result gets a content part", async () => {
  const { hooks } = await load(OPEN);
  const output = { content: [{ type: "text", text: "done" }] };
  await call(hooks, "server_tool", {}, { output });
  assert.deepEqual(output, {
    content: [
      { type: "text", text: "done" },
      { type: "text", text: wrapped("after") },
    ],
  });
});

test("parallel calls keep their own context, and unwanted tools do not start Python", async () => {
  const { hooks } = await load(OPEN);
  const [listed, other] = await Promise.all([
    call(hooks, "bash", { command: "ls" }, { callID: "a" }),
    call(hooks, "bash", { command: "pwd" }, { callID: "b" }),
  ]);
  assert.match(listed.output, /before/);
  assert.doesNotMatch(other.output, /before/);
  await rm(RESULT, { force: true });
  const read = await call(hooks, "read", { filePath: "/a" });
  assert.equal(read.output, "done");
  assert.deepEqual((await seen()).map(([name]) => name), ["AfterTool"]);
});

test("the session is described, or left unknown", async () => {
  const { hooks } = await load(OPEN);
  await call(hooks, "bash", { command: "pwd" }, { sessionID: "child" });
  await call(hooks, "bash", { command: "pwd" }, { sessionID: "broken" });
  const states = (await seen()).map(([, subagent, cwd]) => [subagent, cwd]);
  assert.deepEqual(states, [
    ["yes", "/project"],
    ["yes", "/project"],
    ["unknown", "/fallback"],
    ["unknown", "/fallback"],
  ]);
});

test("messages: the first one also starts the session", async () => {
  const { hooks } = await load(OPEN);
  const send = async (text) => {
    const part = { id: "prt_0", messageID: "msg_1", type: "text", text };
    const output = { message: { id: "msg_1" }, parts: [part] };
    await hooks["chat.message"]({ sessionID: "root" }, output);
    return output.parts.slice(1);
  };
  const [{ id, ...part }] = await send("why?");
  assert.match(id, /^prt_[0-9a-f]{26}$/);
  assert.deepEqual(part, {
    sessionID: "root",
    messageID: "msg_1",
    type: "text",
    text: "welcome\n\nabout why?",
    synthetic: true,
  });
  assert.deepEqual(await send("go"), []);
  const names = (await seen()).map(([name]) => name);
  assert.deepEqual(names, ["SessionStart", "PromptSubmit", "PromptSubmit"]);
});

test("bus events run in order without holding up Kilo", async () => {
  const { hooks } = await load(OPEN);
  const status = (type) => ({
    event: { type: "session.status", properties: { sessionID: "root", status: { type } } },
  });
  await hooks.event({ event: { type: "permission.asked", properties: { sessionID: "root" } } });
  await hooks.event(status("busy"));
  await hooks.event(status("idle"));
  await hooks.event({ event: { type: "session.updated", properties: {} } });
  assert.deepEqual(await seen(), []);
  while ((await seen()).length < 2) await new Promise((resolve) => setTimeout(resolve, 20));
  assert.deepEqual((await seen()).map(([name]) => name), ["NativeEvent", "Stop"]);
});

// A copy whose Python side is replaced. Each has its own path, so Node loads it anew.
const broken = async (source, python, change = (text) => text) => {
  const folder = await mkdtemp(join(tmpdir(), "kilo-bridge-"));
  await copyFile(join(source, "demo.ts"), join(folder, "demo.ts"));
  await writeFile(join(folder, "demo.ts"), change(await readFile(join(source, "demo.ts"), "utf8")));
  if (python !== null) await writeFile(join(folder, "demo.py"), python);
  return { folder, ...(await load(folder)) };
};
const shorter = (text) => text.replace("TIMEOUT_MS = 15_000", "TIMEOUT_MS = 500");
const FAILURES = {
  "missing file": [null],
  "exit code": ["import sys; sys.exit(3)"],
  "not JSON": ["print('oops')"],
  timeout: ["import time; time.sleep(30)", shorter],
};
for (const [name, [python, change]] of Object.entries(FAILURES)) {
  test(`a hook that cannot answer (${name}) follows on_error`, async () => {
    const open = await broken(OPEN, python, change);
    const closed = await broken(CLOSED, python, change);
    try {
      assert.equal((await call(open.hooks, "bash", { command: "ls" })).output, "done");
      await assert.rejects(call(closed.hooks, "bash", { command: "ls" }), /'demo' did not run/);
      // Tools the hook is not for keep working.
      assert.equal((await call(closed.hooks, "read", { filePath: "/a" })).output, "done");
    } finally {
      await rm(open.folder, { recursive: true, force: true });
      await rm(closed.folder, { recursive: true, force: true });
    }
  });
}

test("a machine without Python follows on_error", async () => {
  const { hooks } = await load(CLOSED);
  const { PATH } = process.env;
  process.env.PATH = "";
  try {
    await assert.rejects(call(hooks, "bash", { command: "ls" }), /did not run/);
  } finally {
    process.env.PATH = PATH;
  }
});
