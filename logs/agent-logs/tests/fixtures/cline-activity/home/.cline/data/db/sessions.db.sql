-- Fictional index. A grandchild (eeee) has the top session as parent_session_id.
CREATE TABLE sessions (
  session_id TEXT PRIMARY KEY, source TEXT, started_at TEXT, cwd TEXT, parent_session_id TEXT,
  parent_agent_id TEXT, agent_id TEXT, is_subagent INTEGER, prompt TEXT, metadata_json TEXT, messages_path TEXT
);
INSERT INTO sessions VALUES ('1772359200000_aaaaa', 'cli', '2026-03-01T10:00:00.000Z', '/Users/alice/app', NULL, NULL, 'agent_lead', 0, 'go', '{}', NULL);
INSERT INTO sessions VALUES ('1772359200000_aaaaa__agent_bbbbbbbb-0000-4000-8000-000000000001', 'subagent', '2026-03-01T10:00:03.000Z', '/Users/alice/app', '1772359200000_aaaaa', 'agent_lead', 'agent_bbbbbbbb-0000-4000-8000-000000000001', 1, 'unique task', '{}', NULL);
INSERT INTO sessions VALUES ('1772359200000_aaaaa__agent_cccccccc-0000-4000-8000-000000000001', 'subagent', '2026-03-01T10:00:03.000Z', '/Users/alice/app', '1772359200000_aaaaa', 'agent_lead', 'agent_cccccccc-0000-4000-8000-000000000001', 1, 'same task', '{}', NULL);
INSERT INTO sessions VALUES ('1772359200000_aaaaa__agent_dddddddd-0000-4000-8000-000000000001', 'subagent', '2026-03-01T10:00:03.000Z', '/Users/alice/app', '1772359200000_aaaaa', 'agent_lead', 'agent_dddddddd-0000-4000-8000-000000000001', 1, 'same task', '{}', NULL);
INSERT INTO sessions VALUES ('1772359200000_aaaaa__agent_eeeeeeee-0000-4000-8000-000000000001', 'subagent', '2026-03-01T10:00:03.000Z', '/Users/alice/app', '1772359200000_aaaaa', 'agent_bbbbbbbb-0000-4000-8000-000000000001', 'agent_eeeeeeee-0000-4000-8000-000000000001', 1, 'nested task', '{}', NULL);
