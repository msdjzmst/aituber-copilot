PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS streams (
  id TEXT PRIMARY KEY,
  title TEXT,
  game_title TEXT,
  started_at TEXT,
  ended_at TEXT,
  short_summary TEXT,
  important_moments_json TEXT,
  running_gags_created_json TEXT,
  unresolved_topics_json TEXT,
  viewer_highlights_json TEXT,
  next_stream_seed_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stream_id TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  source TEXT NOT NULL,
  speaker_id TEXT,
  speaker_name TEXT,
  text TEXT,
  raw_payload_json TEXT,
  importance REAL DEFAULT 0,
  created_at TEXT NOT NULL,
  FOREIGN KEY(stream_id) REFERENCES streams(id)
);

CREATE INDEX IF NOT EXISTS idx_events_stream_time ON events(stream_id, timestamp);
CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(text, speaker_name, content='events', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
  INSERT INTO events_fts(rowid, text, speaker_name) VALUES (new.id, new.text, new.speaker_name);
END;
CREATE TRIGGER IF NOT EXISTS events_ad AFTER DELETE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, text, speaker_name) VALUES('delete', old.id, old.text, old.speaker_name);
END;
CREATE TRIGGER IF NOT EXISTS events_au AFTER UPDATE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, text, speaker_name) VALUES('delete', old.id, old.text, old.speaker_name);
  INSERT INTO events_fts(rowid, text, speaker_name) VALUES (new.id, new.text, new.speaker_name);
END;

CREATE TABLE IF NOT EXISTS viewer_profiles (
  viewer_id TEXT PRIMARY KEY,
  current_display_name TEXT NOT NULL,
  display_name_history_json TEXT NOT NULL DEFAULT '[]',
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  total_streams_seen INTEGER NOT NULL DEFAULT 0,
  total_comments INTEGER NOT NULL DEFAULT 0,
  last_greeted_at TEXT,
  relationship_level TEXT NOT NULL DEFAULT 'new',
  preferred_greeting_style TEXT,
  safe_to_name INTEGER NOT NULL DEFAULT 1,
  opt_out_memory INTEGER NOT NULL DEFAULT 0,
  notes_summary TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS viewer_stream_attendance (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stream_id TEXT NOT NULL,
  viewer_id TEXT NOT NULL,
  first_comment_at TEXT NOT NULL,
  last_comment_at TEXT NOT NULL,
  comment_count INTEGER NOT NULL DEFAULT 0,
  greeted_this_stream INTEGER NOT NULL DEFAULT 0,
  notable_comment_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  UNIQUE(stream_id, viewer_id),
  FOREIGN KEY(stream_id) REFERENCES streams(id),
  FOREIGN KEY(viewer_id) REFERENCES viewer_profiles(viewer_id)
);

CREATE TABLE IF NOT EXISTS viewer_memory_cards (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  viewer_id TEXT NOT NULL,
  stream_id TEXT,
  memory_type TEXT NOT NULL,
  summary TEXT NOT NULL,
  example_comment TEXT,
  safe_to_reuse INTEGER NOT NULL DEFAULT 1,
  sensitivity_level TEXT NOT NULL DEFAULT 'low',
  last_used_at TEXT,
  use_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  FOREIGN KEY(viewer_id) REFERENCES viewer_profiles(viewer_id)
);

CREATE TABLE IF NOT EXISTS memory_cards (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stream_id TEXT NOT NULL,
  type TEXT NOT NULL,
  time_label TEXT,
  title TEXT NOT NULL,
  summary TEXT NOT NULL,
  people_json TEXT NOT NULL DEFAULT '[]',
  keywords_json TEXT NOT NULL DEFAULT '[]',
  callback_line TEXT,
  safe_to_reuse INTEGER NOT NULL DEFAULT 1,
  last_used_at TEXT,
  use_count INTEGER NOT NULL DEFAULT 0,
  salience REAL NOT NULL DEFAULT 0.5,
  created_at TEXT NOT NULL,
  FOREIGN KEY(stream_id) REFERENCES streams(id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_cards_fts USING fts5(title, summary, callback_line, content='memory_cards', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS memory_cards_ai AFTER INSERT ON memory_cards BEGIN
  INSERT INTO memory_cards_fts(rowid, title, summary, callback_line) VALUES (new.id, new.title, new.summary, new.callback_line);
END;
CREATE TRIGGER IF NOT EXISTS memory_cards_ad AFTER DELETE ON memory_cards BEGIN
  INSERT INTO memory_cards_fts(memory_cards_fts, rowid, title, summary, callback_line) VALUES('delete', old.id, old.title, old.summary, old.callback_line);
END;
CREATE TRIGGER IF NOT EXISTS memory_cards_au AFTER UPDATE ON memory_cards BEGIN
  INSERT INTO memory_cards_fts(memory_cards_fts, rowid, title, summary, callback_line) VALUES('delete', old.id, old.title, old.summary, old.callback_line);
  INSERT INTO memory_cards_fts(rowid, title, summary, callback_line) VALUES (new.id, new.title, new.summary, new.callback_line);
END;

CREATE TABLE IF NOT EXISTS running_gags (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stream_id TEXT,
  phrase TEXT NOT NULL,
  origin_stream_id TEXT,
  origin_time TEXT,
  origin_viewer_id TEXT,
  origin_context TEXT NOT NULL,
  triggers_json TEXT NOT NULL DEFAULT '[]',
  safe_callback_lines_json TEXT NOT NULL DEFAULT '[]',
  cooldown_seconds INTEGER NOT NULL DEFAULT 600,
  cooldown_streams INTEGER NOT NULL DEFAULT 0,
  max_uses_per_stream INTEGER NOT NULL DEFAULT 3,
  max_uses_total INTEGER,
  use_count_stream INTEGER NOT NULL DEFAULT 0,
  use_count_total INTEGER NOT NULL DEFAULT 0,
  last_used_stream_id TEXT,
  last_used_at TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  approved_by_host INTEGER NOT NULL DEFAULT 0,
  safe_to_reuse INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS comedy_opportunities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stream_id TEXT NOT NULL,
  trigger_type TEXT NOT NULL,
  source_event_id INTEGER,
  summary TEXT NOT NULL,
  suggested_line TEXT,
  risk_level TEXT NOT NULL DEFAULT 'low',
  host_initiated INTEGER NOT NULL DEFAULT 0,
  viewer_initiated INTEGER NOT NULL DEFAULT 0,
  ai_initiated INTEGER NOT NULL DEFAULT 0,
  approved INTEGER NOT NULL DEFAULT 0,
  used INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  FOREIGN KEY(stream_id) REFERENCES streams(id),
  FOREIGN KEY(source_event_id) REFERENCES events(id)
);
