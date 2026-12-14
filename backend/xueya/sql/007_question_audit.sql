-- R1 v2 question audit and publication gate (catalog schema version 4).
CREATE TABLE IF NOT EXISTS question_audits (
  id TEXT PRIMARY KEY,
  question_id TEXT NOT NULL,
  question_version INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  audit_version TEXT NOT NULL,
  scene TEXT NOT NULL DEFAULT '',
  subject TEXT NOT NULL DEFAULT '',
  qtype TEXT NOT NULL DEFAULT '',
  structural_ok INTEGER NOT NULL DEFAULT 0,
  deterministic_status TEXT NOT NULL DEFAULT 'not_applicable',
  independent_status TEXT NOT NULL DEFAULT 'pending',
  semantic_status TEXT NOT NULL DEFAULT 'pending',
  teaching_status TEXT NOT NULL DEFAULT 'pending',
  verdict TEXT NOT NULL DEFAULT 'pending',
  failure_reasons_json TEXT,
  independent_json TEXT,
  semantic_json TEXT,
  deterministic_json TEXT,
  model TEXT NOT NULL DEFAULT '',
  input_hash TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_question_audits_qid ON question_audits(question_id, question_version, created_at);

CREATE TABLE IF NOT EXISTS question_publications (
  question_id TEXT PRIMARY KEY,
  question_version INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  audit_id TEXT NOT NULL,
  status TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_question_publications_status ON question_publications(status);

CREATE TABLE IF NOT EXISTS question_audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  question_id TEXT NOT NULL,
  event TEXT NOT NULL,
  detail_json TEXT,
  created_at TEXT NOT NULL
);
