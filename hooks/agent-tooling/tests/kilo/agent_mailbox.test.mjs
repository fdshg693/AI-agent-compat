// generated/kilo/agent_mailbox.ts（TS sidecar）の単体テスト。test_agent_mailbox.py から `node --test` で起動する。
// sidecar を一時ディレクトリへコピーし、隣に偽の agent_mailbox.py（stdin を RESULT に追記）を置く。
import { strict as assert } from "node:assert";
import { copyFile, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";

const SIDECAR = process.env.KILO_MAILBOX_TS;
assert.ok(SIDECAR, "KILO_MAILBOX_TS is required");

const fakePython = (output) => `import os, sys
with open(os.environ["RESULT"], "a", encoding="utf-8") as f:
    f.write(sys.stdin.read() + "\\n")
sys.stdout.buffer.write(${JSON.stringify(output)}.encode("utf-8"))
`;
const ANSWER = JSON.stringify({ additionalContext: "📬 依頼" });

let dir;
let plugin;

beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "kilo-mailbox-"));
  await copyFile(SIDECAR, join(dir, "agent_mailbox.ts"));
  await writeFile(join(dir, "agent_mailbox.py"), fakePython(ANSWER));
  process.env.RESULT = join(dir, "result");
  ({ default: plugin } = await import(pathToFileURL(join(dir, "agent_mailbox.ts")).href));
});

afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

const question = (action) => ({ permission: "question", pattern: "*", action });
const sessions = {
  ses_root: { id: "ses_root", directory: "/project" },
  ses_child: { id: "ses_child", directory: "/project", parentID: "ses_root" },
  ses_run: { id: "ses_run", directory: "/project", permission: [question("deny")] },
  ses_allowed: { id: "ses_allowed", permission: [question("deny"), question("allow")] },
  ses_other: {
    id: "ses_other",
    permission: [{ permission: "bash", pattern: "*", action: "deny" }],
  },
};

const start = async () => {
  const client = {
    session: {
      get: async ({ path }) => {
        if (path.id === "ses_broken") throw new Error("unreachable");
        return { data: sessions[path.id] };
      },
    },
  };
  const hooks = await plugin.server({ client, directory: "/fallback", worktree: "/" });
  return async (sessionID) => {
    const output = {
      message: { id: "msg_1" },
      parts: [{ id: "prt_0", sessionID, messageID: "msg_1", type: "text", text: "hi" }],
    };
    await hooks["chat.message"]({ sessionID }, output);
    return output.parts.slice(1);
  };
};

const asked = () =>
  readFile(process.env.RESULT, "utf8").then(
    (s) => s.trim().split("\n").map((line) => JSON.parse(line)),
    () => [],
  );

test("plugin id is agent-mailbox", () => {
  assert.equal(plugin.id, "agent-mailbox");
});

test("the first message of a session gets one synthetic part", async () => {
  const send = await start();
  const [part, ...rest] = await send("ses_root");
  const { id, ...fields } = part;
  assert.equal(rest.length, 0);
  assert.match(id, /^prt_[0-9a-f]{12}[0-9a-zA-Z]{14}$/);
  assert.deepEqual(fields, {
    sessionID: "ses_root",
    messageID: "msg_1",
    type: "text",
    text: "📬 依頼",
    synthetic: true,
  });
  assert.deepEqual(await send("ses_root"), []);
  assert.deepEqual(await asked(), [{ cwd: "/project" }]);
});

test("subagents and headless runs never start Python", async () => {
  const send = await start();
  assert.deepEqual(await send("ses_child"), []);
  assert.deepEqual(await send("ses_run"), []);
  assert.deepEqual(await asked(), []);
});

test("anything that does not deny questions counts as interactive", async () => {
  const send = await start();
  for (const id of ["ses_allowed", "ses_other", "ses_unknown", "ses_broken"]) {
    assert.equal((await send(id)).length, 1, id);
  }
  assert.deepEqual((await asked()).at(-1), { cwd: "/fallback" });
});

test("no text or a broken answer leaves the message alone", async () => {
  for (const output of [JSON.stringify({ additionalContext: "" }), "", "broken", "null"]) {
    await writeFile(join(dir, "agent_mailbox.py"), fakePython(output));
    const send = await start();
    assert.deepEqual(await send("ses_root"), [], output);
  }
});

test("a message without Python next to the plugin is left alone", async () => {
  await rm(join(dir, "agent_mailbox.py"));
  const send = await start();
  assert.deepEqual(await send("ses_root"), []);
});
