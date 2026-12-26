// generated/kilo/agent_mailbox.ts と、その隣の本物の Python を動かす。test_agent_mailbox.py から `node --test` で起動する。
// 受信箱への問い合わせだけを差し替え、尋ねたフォルダを RESULT に 1 行ずつ書く。
import { strict as assert } from "node:assert";
import { copyFile, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";

const BUILT = process.env.KILO_MAILBOX_DIR;
assert.ok(BUILT, "KILO_MAILBOX_DIR is required");

const wrapper = (notice) => `import json, os, sys
import real_mailbox as real

def check_inbox(agent, cwd):
    with open(os.environ["RESULT"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"agent": agent, "cwd": cwd}) + "\\n")
    return ${notice}

real.check_inbox = check_inbox
sys.exit(real.run_hook(real.hook, real.KILO))
`;

let dir;
let plugin;

beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "kilo-mailbox-"));
  await copyFile(join(BUILT, "agent_mailbox.ts"), join(dir, "agent_mailbox.ts"));
  await copyFile(join(BUILT, "agent_mailbox.py"), join(dir, "real_mailbox.py"));
  await writeFile(join(dir, "agent_mailbox.py"), wrapper('real.Notice("1", "📬 依頼")'));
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
  assert.deepEqual(await asked(), [{ agent: "kilo", cwd: "/project" }]);
});

test("subagents and headless runs never ask the inbox", async () => {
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
  assert.deepEqual((await asked()).at(-1), { agent: "kilo", cwd: "/fallback" });
});

test("nothing arrived leaves the message alone", async () => {
  await writeFile(join(dir, "agent_mailbox.py"), wrapper("None"));
  const send = await start();
  assert.deepEqual(await send("ses_root"), []);
  assert.equal((await asked()).length, 1);
});

test("a message without Python next to the plugin is left alone", async () => {
  await rm(join(dir, "agent_mailbox.py"));
  const send = await start();
  assert.deepEqual(await send("ses_root"), []);
});
