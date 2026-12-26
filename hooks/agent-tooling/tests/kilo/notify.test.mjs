// generated/kilo/notify.ts と、その隣の本物の Python を動かす。test_notify_adapters.py から `node --test` で起動する。
// 通知を出す・消す関数だけを差し替え、呼び出しを RESULT に 1 行ずつ書く。
import { strict as assert } from "node:assert";
import { copyFile, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";
import { setTimeout as sleep } from "node:timers/promises";

const BUILT = process.env.KILO_NOTIFY_DIR;
assert.ok(BUILT, "KILO_NOTIFY_DIR is required");

// 許可待ちの通知だけを遅らせ、後の呼び出しが追い越さないことを確かめられるようにする
const wrapper = `import json, os, sys, time
import real_notify as real

def note(*values):
    with open(os.environ["RESULT"], "a", encoding="utf-8") as f:
        f.write(json.dumps(values) + "\\n")
    return {"ok": True}

def post(title, subtitle, body, **options):
    if "許可" in title:
        time.sleep(0.3)
    return note("post", options["notification_id"], title, body)

real.notify_post = post
real.notify_remove = lambda notification_id, **options: note("remove", notification_id)
with open(os.environ["RESULT"] + ".runs", "a") as f:
    f.write("x")
sys.exit(real.run_hook(real.hook, real.KILO))
`;

let dir;
let plugin;

beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "kilo-notify-"));
  await copyFile(join(BUILT, "notify.ts"), join(dir, "notify.ts"));
  await copyFile(join(BUILT, "notify.py"), join(dir, "real_notify.py"));
  await writeFile(join(dir, "notify.py"), wrapper);
  process.env.RESULT = join(dir, "result");
  ({ default: plugin } = await import(pathToFileURL(join(dir, "notify.ts")).href));
});

afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

// ses_root（/project）と、その子 ses_child・孫 ses_grandchild
const sessions = {
  ses_root: { id: "ses_root", directory: "/project" },
  ses_child: { id: "ses_child", directory: "/project", parentID: "ses_root" },
  ses_grandchild: { id: "ses_grandchild", directory: "/project", parentID: "ses_child" },
};

const setup = async () => {
  const calls = { get: 0, messages: 0 };
  const client = {
    session: {
      get: async ({ path }) => {
        calls.get++;
        return { data: sessions[path.id] };
      },
      messages: async () => {
        calls.messages++;
        return {
          data: [
            { info: { role: "assistant" }, parts: [{ type: "text", text: "old" }] },
            { info: { role: "user" }, parts: [{ type: "text", text: "q" }] },
            {
              info: { role: "assistant" },
              parts: [{ type: "text", text: "finished" }, { type: "text", text: "x", synthetic: true }],
            },
          ],
        };
      },
    },
  };
  const hooks = await plugin.server({ client, directory: "/fallback", worktree: "/fallback" });
  const event = (type, properties) => hooks.event({ event: { type, properties } });
  return { hooks, event, calls };
};

const results = async (n) => {
  for (let i = 0; i < 500; i++) {
    const lines = await readFile(process.env.RESULT, "utf8").then(
      (s) => s.trim().split("\n").filter(Boolean),
      () => [],
    );
    if (lines.length >= n) return lines.map((line) => JSON.parse(line));
    await sleep(20);
  }
  assert.fail(`${n} notifications were expected`);
};
const runs = async () => (await readFile(`${process.env.RESULT}.runs`, "utf8")).length;

// 無視されるイベントのあとに、必ず届くイベントを送って、それだけが届くことを確かめる
const sentinel = (event) => event("question.replied", { sessionID: "ses_root", requestID: "sentinel" });
const removed = ["remove", "ses_root"];

test("plugin id is notify", () => {
  assert.equal(plugin.id, "notify");
});

test("only the root's idle is posted, with the last assistant text", async () => {
  const { event } = await setup();
  await event("session.status", { sessionID: "ses_root", status: { type: "busy" } });
  await event("session.status", { sessionID: "ses_child", status: { type: "idle" } });
  await event("session.status", { sessionID: "ses_root", status: { type: "idle" } });
  await sentinel(event);
  assert.deepEqual(await results(2), [["post", "ses_root", "✅ 完了 [project]", "finished"], removed]);
});

test("what a descendant asks is posted for the root", async () => {
  const { event } = await setup();
  await event("permission.asked", {
    id: "per_1",
    sessionID: "ses_grandchild",
    permission: "bash",
    patterns: ["git push"],
  });
  await event("question.asked", { id: "que_1", sessionID: "ses_child", questions: [{ question: "Q?" }] });
  assert.deepEqual(await results(2), [
    ["post", "ses_root", "🔐 許可待ち [project]", "bash git push"],
    ["post", "ses_root", "❓ 質問 [project]", "Q?"],
  ]);
});

test("a remove right after a post does not overtake it", async () => {
  const { hooks, event } = await setup();
  await event("permission.asked", { id: "per_1", sessionID: "ses_child", permission: "edit", patterns: ["a"] });
  await event("permission.replied", { sessionID: "ses_child", requestID: "per_1", reply: "once" });
  await event("question.rejected", { sessionID: "ses_root", requestID: "que_1" });
  await hooks["chat.message"]({ sessionID: "ses_root" }, { message: {}, parts: [] });
  const got = await results(4);
  assert.deepEqual(got.map(([action, id]) => [action, id]), [["post", "ses_root"], removed, removed, removed]);
});

test("a message removes only when the user wrote it", async () => {
  const { hooks, event } = await setup();
  await hooks["chat.message"]({ sessionID: "ses_child" }, { message: {}, parts: [] });
  await hooks["chat.message"]({ sessionID: "ses_root" }, { message: {}, parts: [] });
  await event("question.asked", { sessionID: "ses_root", questions: [{ question: "end" }] });
  const got = await results(2);
  assert.deepEqual(got.map(([action]) => action), ["remove", "post"]);
});

test("session.deleted is judged from info without get", async () => {
  const { event, calls } = await setup();
  await event("session.deleted", { sessionID: "ses_gone", info: { id: "ses_gone", directory: "/gone" } });
  assert.deepEqual(await results(1), [["remove", "ses_gone"]]);
  assert.equal(calls.get, 0);
  await event("session.deleted", { sessionID: "ses_gone_child", info: { id: "ses_gone_child", parentID: "ses_gone" } });
  await sentinel(event);
  assert.deepEqual(await results(2), [["remove", "ses_gone"], removed]);
});

test("session parents are cached", async () => {
  const { event, calls } = await setup();
  await event("permission.asked", { id: "per_1", sessionID: "ses_child", permission: "edit", patterns: [] });
  await event("permission.replied", { sessionID: "ses_child", requestID: "per_1", reply: "once" });
  await results(2);
  assert.equal(calls.get, 2); // ses_child と ses_root を 1 回ずつ
});

test("unrelated events do not start Python", async () => {
  const { event } = await setup();
  await event("message.updated", { info: { sessionID: "ses_root", role: "user" } });
  await event("session.created", { info: { id: "ses_root" } });
  await event("session.updated", { info: { id: "ses_root", directory: "/project" } });
  await event("session.status", { sessionID: "ses_root", status: { type: "busy" } });
  await sentinel(event);
  assert.deepEqual(await results(1), [removed]);
  assert.equal(await runs(), 1);
});

test("a failed lookup does not stop the queue or throw", async () => {
  const { event } = await setup();
  await event("permission.asked", { id: "per_x", sessionID: "ses_unknown", permission: "edit" });
  await event(undefined, undefined);
  await sentinel(event);
  assert.deepEqual(await results(1), [removed]);
});
