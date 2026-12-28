// Started by test_kilo_bridge.py, which builds the same hook with on_error "pass" (OPEN) and
// "deny" (CLOSED), and a hook that only watches (WATCH).
import { strict as assert } from "node:assert";
import { copyFile, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, test } from "node:test";
import { pathToFileURL } from "node:url";

const { OPEN, CLOSED, WATCH, RESULT } = process.env;
const question = (action) => ({ permission: "question", pattern: "*", action });
const calls = { get: 0, messages: 0 };
const SESSIONS = {
  root: { id: "root", directory: "/project" },
  child: { id: "child", directory: "/project", parentID: "root" },
  grandchild: { id: "grandchild", directory: "/elsewhere", parentID: "child" },
  orphan: { id: "orphan", directory: "/project", parentID: "broken" },
  loop: { id: "loop", directory: "/project", parentID: "loop" },
  slow: { id: "slow", directory: "/project" },
  run: { id: "run", directory: "/project", permission: [question("allow"), question("deny")] },
  allowed: {
    id: "allowed",
    directory: "/project",
    permission: [question("deny"), question("allow"), { permission: "bash", action: "deny" }],
  },
};
const client = {
  session: {
    get: async ({ path }) => {
      calls.get++;
      if (path.id === "broken") throw new Error("unreachable");
      return { data: SESSIONS[path.id] };
    },
    messages: async ({ path }) => {
      calls.messages++;
      if (path.id === "child") throw new Error("unreachable");
      const text = (value, more) => ({ type: "text", text: value, ...more });
      return {
        data: [
          { info: { role: "assistant" }, parts: [text("old")] },
          { info: { role: "user" }, parts: [text("q")] },
          {
            info: { role: "assistant" },
            parts: [text("done"), text("x", { synthetic: true }), { type: "tool" }, text("日本")],
          },
        ],
      };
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

beforeEach(async () => {
  Object.assign(calls, { get: 0, messages: 0 });
  await rm(RESULT, { force: true });
});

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

// The lines of WATCH, once there are enough of them.
const watched = async (count) => {
  const until = Date.now() + 10_000;
  while ((await seen()).length < count && Date.now() < until) {
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  const lines = await seen();
  assert.equal(lines.length, count);
  return lines;
};
const send = (hooks, type, sessionID, more) =>
  hooks.event({ event: { type, properties: { sessionID, ...more } } });
const idle = (hooks, id) => send(hooks, "session.status", id, { status: { type: "idle" } });

test("nothing is asked for that no function declares", async () => {
  const { hooks } = await load(OPEN);
  await idle(hooks, "child");
  const [[, , , raw]] = await watched(1);
  assert.deepEqual(calls, { get: 1, messages: 0 });
  assert.ok(!("root_session" in raw) && !("last_message" in raw));
  assert.deepEqual([raw.pid, raw.headless], [process.pid, false]);
});

test("the root is found through every parent, once", async () => {
  const { hooks } = await load(WATCH);
  for (const id of ["grandchild", "root", "orphan", "loop", "broken"]) {
    await send(hooks, "permission.replied", id);
  }
  assert.deepEqual(await watched(5), [
    ["permission.replied", ["root", "/project"], "yes", false],
    ["permission.replied", ["root", "/project"], "no", false],
    ["permission.replied", null, "yes", false],
    ["permission.replied", null, "yes", false],
    ["permission.replied", null, "unknown", null],
  ]);
  // grandchild, child, root, orphan, broken (twice: a failure is not remembered), loop
  assert.equal(calls.get, 7);
});

test("idle brings the last reply, and session.idle does not count again", async () => {
  const { hooks } = await load(WATCH);
  await idle(hooks, "root");
  await send(hooks, "session.idle", "root");
  await idle(hooks, "child");
  assert.deepEqual(await watched(2), [
    ["session.status.idle", ["root", "/project"], "no", "done\n日本"],
    ["session.status.idle", ["root", "/project"], "yes", null],
  ]);
  assert.equal(calls.messages, 2);
});

test("a compaction is reported for the session and for a subagent", async () => {
  const { hooks } = await load(WATCH);
  await send(hooks, "session.compacted", "root");
  await send(hooks, "session.compacted", "child");
  assert.deepEqual(await watched(2), [
    ["session.compacted", ["root", "/project"], "no"],
    ["session.compacted", ["root", "/project"], "yes"],
  ]);
});

test("a changed session is described by its own event", async () => {
  const { hooks } = await load(WATCH);
  await send(hooks, "session.created", undefined, { info: { id: "new", directory: "/new" } });
  await send(hooks, "session.updated", "new", { info: { id: "new", title: "t" } });
  await send(hooks, "session.updated", "new", { info: { id: "new", directory: "/moved" } });
  await send(hooks, "session.deleted", "sub", { info: { id: "sub", parentID: "new" } });
  await send(hooks, "session.deleted", "new", { info: { id: "new", directory: "/moved" } });
  await send(hooks, "session.deleted", "bare", {});
  const { pid } = process;
  assert.deepEqual(await watched(6), [
    ["session.created", ["new", "/new"], "no", "/new", pid],
    ["session.updated", ["new", "/new"], "no", "/new", pid],
    ["session.updated", ["new", "/moved"], "no", "/moved", pid],
    ["session.deleted", ["new", "/moved"], "yes", "/fallback", pid],
    ["session.deleted", ["new", "/moved"], "no", "/moved", pid],
    ["session.deleted", null, "unknown", "/fallback", pid],
  ]);
  assert.equal(calls.get, 0);
  // It is forgotten, so the next event asks again.
  await send(hooks, "permission.replied", "new");
  await watched(7);
  assert.equal(calls.get, 1);
});

test("a message that is only watched waits its turn and does not hold up Kilo", async () => {
  const { hooks } = await load(WATCH);
  await send(hooks, "permission.asked", "root", { permission: "bash", patterns: ["ls"] });
  for (const sessionID of ["run", "allowed"]) {
    const output = { message: { id: "m" }, parts: [{ type: "text", text: "hi" }] };
    await hooks["chat.message"]({ sessionID }, output);
    assert.equal(output.parts.length, 1);
  }
  assert.deepEqual(await seen(), []);
  const lines = await watched(3);
  assert.deepEqual(lines.map(([name, , , headless]) => [name, headless]), [
    ["permission.asked", undefined],
    ["chat.message", true],
    ["chat.message", false],
  ]);
});

// A copy whose Python side is replaced. Each has its own path, so Node loads it anew.
const broken = async (source, python, change = (text) => text) => {
  const folder = await mkdtemp(join(tmpdir(), "kilo-bridge-"));
  await copyFile(join(source, "demo.ts"), join(folder, "demo.ts"));
  await writeFile(join(folder, "demo.ts"), change(await readFile(join(source, "demo.ts"), "utf8")));
  if (python !== null) await writeFile(join(folder, "demo.py"), python);
  return { folder, ...(await load(folder)) };
};
const shorter = (text) => text.replace("const TIMEOUT_MS = 15_000", "const TIMEOUT_MS = 700");
const FAILURES = {
  "missing file": [null],
  "exit code": ["import sys; sys.exit(3)"],
  "not JSON": ["print('oops')"],
  timeout: ["import time; time.sleep(30)", shorter],
};
test("a slow hook nobody waits for loses its turn, not its life", async () => {
  const { folder, hooks } = await broken(WATCH, await readFile(join(WATCH, "demo.py")), shorter);
  try {
    await idle(hooks, "slow");
    await send(hooks, "permission.replied", "root");
    const names = (await watched(2)).map(([name]) => name);
    assert.deepEqual(names, ["permission.replied", "session.status.idle"]);
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
});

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
