-- La Resonancia / The Resonance — Objects Voting & Proposals (D1 Schema, Phase 0)
CREATE TABLE IF NOT EXISTS candidates (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  artwork_title TEXT NOT NULL,
  current_key TEXT NOT NULL,
  chapter_ref TEXT NOT NULL,
  product_type TEXT NOT NULL,
  product_label TEXT NOT NULL,
  render_path TEXT NOT NULL,
  mockup_url TEXT NOT NULL,
  proposer_alias TEXT NOT NULL DEFAULT 'Studio Canon Vault',
  status TEXT NOT NULL DEFAULT 'voting',
  votes_count INTEGER NOT NULL DEFAULT 0,
  printful_sync_id TEXT,
  nico_signed_at TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_candidates_status ON candidates(status);
CREATE INDEX IF NOT EXISTS idx_candidates_current ON candidates(current_key);

CREATE TABLE IF NOT EXISTS votes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  candidate_id TEXT NOT NULL,
  voter_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(candidate_id, voter_hash)
);

CREATE INDEX IF NOT EXISTS idx_votes_voter ON votes(voter_hash);

CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY,
  artwork_ref TEXT NOT NULL,
  product_type TEXT NOT NULL,
  current_key TEXT NOT NULL,
  proposer_alias TEXT NOT NULL,
  note TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending_review',
  voter_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_proposals_status ON proposals(status);

CREATE TABLE IF NOT EXISTS rate_limits (
  bucket_key TEXT PRIMARY KEY,
  window_start INTEGER NOT NULL,
  count INTEGER NOT NULL DEFAULT 0
);
