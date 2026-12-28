-- Fictional Kilo Code v7 database (user "alice"): uses of skills and subagents.

CREATE TABLE `project` (
  `id` text PRIMARY KEY, `worktree` text NOT NULL, `vcs` text, `name` text,
  `icon_url` text, `icon_color` text, `time_created` integer NOT NULL,
  `time_updated` integer NOT NULL, `time_initialized` integer, `sandboxes` text, `commands` text
);
CREATE TABLE `session` (
  `id` text PRIMARY KEY, `project_id` text NOT NULL, `workspace_id` text, `parent_id` text,
  `slug` text NOT NULL, `directory` text NOT NULL, `path` text, `title` text NOT NULL,
  `version` text NOT NULL, `share_url` text, `summary_additions` integer, `summary_deletions` integer,
  `summary_files` integer, `summary_diffs` text, `metadata` text, `cost` real DEFAULT 0 NOT NULL,
  `tokens_input` integer DEFAULT 0 NOT NULL, `tokens_output` integer DEFAULT 0 NOT NULL,
  `tokens_reasoning` integer DEFAULT 0 NOT NULL, `tokens_cache_read` integer DEFAULT 0 NOT NULL,
  `tokens_cache_write` integer DEFAULT 0 NOT NULL, `revert` text, `permission` text, `agent` text,
  `model` text, `time_created` integer NOT NULL, `time_updated` integer NOT NULL,
  `time_compacting` integer, `time_archived` integer
);
CREATE INDEX `session_project_idx` ON `session` (`project_id`);
CREATE INDEX `session_parent_idx` ON `session` (`parent_id`);
CREATE TABLE `message` (
  `id` text PRIMARY KEY, `session_id` text NOT NULL, `time_created` integer NOT NULL,
  `time_updated` integer NOT NULL, `data` text NOT NULL
);
CREATE INDEX `message_session_time_created_id_idx` ON `message` (`session_id`,`time_created`,`id`);
CREATE TABLE `part` (
  `id` text PRIMARY KEY, `message_id` text NOT NULL, `session_id` text NOT NULL,
  `time_created` integer NOT NULL, `time_updated` integer NOT NULL, `data` text NOT NULL
);
CREATE INDEX `part_message_id_id_idx` ON `part` (`message_id`,`id`);
CREATE INDEX `part_session_idx` ON `part` (`session_id`);

INSERT INTO `project` (id, worktree, time_created, time_updated) VALUES ('p1', '/Users/alice/app', 1772359200000, 1772359200000);
INSERT INTO `session` (id, project_id, parent_id, slug, directory, title, version, time_created, time_updated) VALUES
  ('ses_0000000000000000000000000p', 'p1', NULL, 'a', '/Users/alice/app', 'Main', '7.11.3', 1772359200000, 1772359300000),
  ('ses_0000000000000000000000000q', 'p1', 'ses_0000000000000000000000000p', 'b', '/Users/alice/app', 'Child', '7.11.3', 1772359210000, 1772359290000);
UPDATE `session` SET tokens_input = 100, tokens_output = 20 WHERE id = 'ses_0000000000000000000000000q';
INSERT INTO `message` VALUES ('msg_1', 'ses_0000000000000000000000000p', 1772359200000, 1772359200000, '{"role":"assistant","time":{"created":1772359200000}}');
INSERT INTO `part` VALUES
  ('prt_0001', 'msg_1', 'ses_0000000000000000000000000p', 1772359201000, 1772359201200,
   '{"type": "tool", "tool": "skill", "callID": "call_1", "state": {"status": "completed", "input": {"name": "review"}, "metadata": {"name": "review"}, "time": {"start": 1772359201000, "end": 1772359201200}}}'),
  ('prt_0002', 'msg_1', 'ses_0000000000000000000000000p', 1772359202000, 1772359202100,
   '{"type": "tool", "tool": "skill", "callID": "call_2", "state": {"status": "error", "input": {"name": "missing"}, "metadata": {}, "error": "Skill \"missing\" not found: FAKE-SECRET-VALUE", "time": {"start": 1772359202000, "end": 1772359202100}}}'),
  ('prt_0003', 'msg_1', 'ses_0000000000000000000000000p', 1772359203000, 1772359203100,
   '{"type": "tool", "tool": "skill", "callID": "call_3", "state": {"status": "error", "input": {"name": "refused"}, "metadata": {}, "error": "The user has specified a rule which prevents you from using this specific tool call", "time": {"start": 1772359203000, "end": 1772359203100}}}'),
  ('prt_0004', 'msg_1', 'ses_0000000000000000000000000p', 1772359204000, 1772359209000,
   '{"type": "tool", "tool": "task", "callID": "call_4", "state": {"status": "completed", "input": {"subagent_type": "explore", "prompt": "FAKE-SECRET-VALUE"}, "metadata": {"sessionId": "ses_0000000000000000000000000q"}, "output": "FAKE-SECRET-VALUE", "time": {"start": 1772359204000, "end": 1772359209000}}}'),
  ('prt_0005', 'msg_1', 'ses_0000000000000000000000000p', 1772359210000, 1772359212000,
   '{"type": "tool", "tool": "task", "callID": "call_5", "state": {"status": "completed", "input": {"subagent_type": "explore", "task_id": "ses_0000000000000000000000000q"}, "metadata": {"sessionId": "ses_0000000000000000000000000q"}, "time": {"start": 1772359210000, "end": 1772359212000}}}'),
  ('prt_0006', 'msg_1', 'ses_0000000000000000000000000p', 1772359213000, 1772359213100,
   '{"type": "tool", "tool": "task", "callID": "call_6", "state": {"status": "completed", "input": {"subagent_type": "general", "background": true}, "metadata": {"sessionId": "ses_gone", "jobId": "j1"}, "time": {"start": 1772359213000, "end": 1772359213100}}}'),
  ('prt_0007', 'msg_1', 'ses_0000000000000000000000000p', 1772359214000, 1772359215000,
   '{"type": "tool", "tool": "task", "callID": "call_7", "state": {"status": "error", "input": {"subagent_type": "general"}, "metadata": {"interrupted": true}, "error": "Tool execution aborted", "time": {"start": 1772359214000, "end": 1772359215000}}}'),
  ('prt_0008', 'msg_1', 'ses_0000000000000000000000000p', 1772359216000, 1772359216100,
   '{"type": "tool", "tool": "read", "callID": "call_8", "state": {"status": "completed", "input": {"filePath": "/x/other/SKILL.md"}, "metadata": {}, "time": {"start": 1772359216000, "end": 1772359216100}}}');
