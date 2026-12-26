// generated/kilo/agent_sessions.ts と、その隣の本物の Python を動かす。test_agent_session_adapters.py から `node --test` で起動する。
import { strict as assert } from "node:assert";
import { mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { test } from "node:test";
import { setTimeout as sleep } from "node:timers/promises";

const BUILT = process.env.KILO_SESSIONS_DIR;
assert.ok(BUILT, "KILO_SESSIONS_DIR is required");

test("the registry follows a session from its start to its end", async () => {
  const registry = await mkdtemp(join(tmpdir(), "kilo-sessions-"));
  process.env.AGENT_SESSIONS_DIR = registry;
  const entries = async () => {
    const names = (await readdir(registry)).filter((name) => name.endsWith(".json"));
    return Promise.all(names.map(async (n) => JSON.parse(await readFile(join(registry, n), "utf8"))));
  };
  const until = async (check) => {
    for (let i = 0; i < 500; i++) {
      const found = await entries().catch(() => []);
      if (check(found)) return found;
      await sleep(20);
    }
    assert.fail(`not reached: ${JSON.stringify(await entries())}`);
  };
  try {
    const { default: plugin } = await import(pathToFileURL(join(BUILT, "agent_sessions.ts")).href);
    assert.equal(plugin.id, "agent-sessions");
    const client = { session: { get: async () => ({ data: undefined }) } };
    const hooks = await plugin.server({ client, directory: "/fallback", worktree: "/" });
    const send = (type, info) => hooks.event({ event: { type, properties: { info } } });

    await send("session.created", { id: "ses_1" });
    const [entry] = await until((found) => found.length === 1);
    assert.equal(entry.session_id, "ses_1");
    assert.equal(entry.cwd, "/fallback");
    assert.equal(entry.pid, process.pid);
    assert.equal(entry.pid_source, "host");

    // 続けて送っても、届いた順に反映される
    await send("session.updated", { id: "ses_1", directory: "/moved" });
    await until((found) => found[0]?.cwd === "/moved");
    await hooks.event({ event: { type: "session.idle", properties: { sessionID: "ses_1" } } });
    await send("session.created", { id: "ses_2", directory: "/other" });
    await send("session.deleted", { id: "ses_1" });
    await until((found) => found.length === 1 && found[0].session_id === "ses_2");
  } finally {
    await rm(registry, { recursive: true, force: true });
  }
});
