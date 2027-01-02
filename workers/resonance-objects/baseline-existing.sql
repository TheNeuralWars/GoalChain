-- Only for an existing database already using provider_sync_id after a manual setup.
-- Check PRAGMA table_info(candidates) first. Do not run this on an empty database.
CREATE TABLE IF NOT EXISTS d1_migrations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT UNIQUE,
  applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
);
INSERT OR IGNORE INTO d1_migrations (name) VALUES
  ('0000_initial.sql'),
  ('0001_neutral_provider_column.sql');
