// generated/kilo/nested_agents_md.ts と、その隣の本物の Python を動かす。test_adapters.py から `node --test` で起動する。
import { strict as assert } from "node:assert";
import { copyFile, mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";
import { pathToFileURL } from "node:url";

const PLUGIN = process.env.KILO_NESTED_DIR;
assert.ok(PLUGIN, "KILO_NESTED_DIR is required");
const realTmp = tmpdir();

let dir;
let repo;
let hooks;

const FILES = {
  "AGENTS.md": "root rules",
  "pkg/AGENTS.md": "pkg rules",
  "pkg/file.py": "x",
  "other/AGENT.md": "other rules",
  "other/file.py": "x",
};

const load = async () => {
  const { default: plugin } = await import(
    pathToFileURL(join(dir, "plugin/nested_agents_md.ts")).href
  );
  assert.equal(plugin.id, "nested-agents-md");
  const client = {
    session: { get: async ({ path }) => ({ data: { id: path.id, directory: repo } }) },
  };
  hooks = await plugin.server({ client, directory: repo, worktree: repo });
};

beforeEach(async () => {
  dir = await realpath(await mkdtemp(join(realTmp, "kilo-nested-")));
  repo = join(dir, "repo");
  await mkdir(join(repo, ".git"), { recursive: true });
  for (const [name, text] of Object.entries(FILES)) {
    await mkdir(dirname(join(repo, name)), { recursive: true });
    await writeFile(join(repo, name), text);
  }
  await mkdir(join(dir, "plugin"));
  await mkdir(join(dir, "tmp"));
  // どのディレクトリを注入済みかの記録を、テストごとに分ける
  for (const key of ["TMPDIR", "TEMP", "TMP"]) process.env[key] = join(dir, "tmp");
  for (const suffix of ["py", "ts"]) {
    const name = `nested_agents_md.${suffix}`;
    await copyFile(join(PLUGIN, name), join(dir, "plugin", name));
  }
  await load();
});

afterEach(() => rm(dir, { recursive: true, force: true }));

// Kilo と同じ順に呼ぶ。失敗したツールでは after が呼ばれない
let calls = 0;
const call = async (tool, args, { sessionID = "s1", fails = false } = {}) => {
  const before = structuredClone(args);
  const input = { tool, sessionID, callID: `c${++calls}` };
  await hooks["tool.execute.before"]?.(input, { args });
  assert.deepEqual(args, before, "args must not change");
  if (fails) return null;
  const output = { title: "t", output: "done", metadata: {} };
  await hooks["tool.execute.after"]({ ...input, args }, output);
  assert.deepEqual([output.title, output.metadata], ["t", {}]);
  return output.output;
};
const HEADING =
  "The following nested AGENTS.md files apply to the tool call that just ran " +
  "(outside the project-root file loaded at session start):";
const injected = (body) =>
  `done\n\n<system-reminder>\n${HEADING}\n\n${body}\n\n</system-reminder>\n`;
const PKG = injected("pkg/AGENTS.md:\npkg rules");
const OTHER = injected("other/AGENT.md:\nother rules");

test("the nested file is appended once per session, and the root one never", async () => {
  assert.equal(await call("read", { filePath: join(repo, "AGENTS.md") }), "done");
  assert.equal(await call("read", { filePath: join(repo, "pkg/file.py") }), PKG);
  assert.equal(await call("read", { filePath: join(repo, "pkg/file.py") }), "done");
  assert.equal(await call("read", { filePath: join(repo, "pkg/file.py") }, { sessionID: "s2" }), PKG);
});

for (const [tool, args] of [
  ["edit", { filePath: "other/file.py", oldString: "x", newString: "y" }],
  ["write", { filePath: "other/new.py", content: "y" }],
  ["glob", { pattern: "*.py", path: "other" }],
  ["grep", { pattern: "x", path: "other" }],
  ["bash", { command: "cd other && cat file.py" }],
  [
    "apply_patch",
    { patchText: "*** Begin Patch\n*** Update File: other/file.py\n@@\n-x\n+y\n*** End Patch" },
  ],
]) {
  test(`${tool} is covered, and AGENT.md is read when there is no AGENTS.md`, async () => {
    assert.equal(await call(tool, args), OTHER);
  });
}

test("a tool without a path is left alone", async () => {
  assert.equal(await call("todowrite", { filePath: "pkg/file.py" }), "done");
  assert.equal(await call("bash", { command: "echo hi" }), "done");
});

test("a failed call does not use up the injection", async () => {
  await call("read", { filePath: "pkg/missing.py" }, { fails: true });
  assert.equal(await call("read", { filePath: "pkg/file.py" }), PKG);
});

test("a broken Python side never breaks the tool", async () => {
  await writeFile(join(dir, "plugin/nested_agents_md.py"), "print('not json')");
  assert.equal(await call("read", { filePath: "pkg/file.py" }), "done");
  await rm(join(dir, "plugin/nested_agents_md.py"));
  assert.equal(await call("read", { filePath: "pkg/file.py" }), "done");
});
