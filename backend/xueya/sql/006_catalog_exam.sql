-- Stage 06 incremental catalog exam fields (catalog schema version 3).
ALTER TABLE papers ADD COLUMN started_at INTEGER;
ALTER TABLE papers ADD COLUMN deadline INTEGER;
ALTER TABLE papers ADD COLUMN submitted_at TEXT;
ALTER TABLE papers ADD COLUMN revision INTEGER NOT NULL DEFAULT 1;
ALTER TABLE papers ADD COLUMN result_json TEXT;
CREATE TABLE IF NOT EXISTS paper_responses (
  paper_id TEXT NOT NULL,
  question_id TEXT NOT NULL,
  answer_json TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(paper_id, question_id)
);
