-- Stage 01 unified catalog schema (explicitly applied, not part of automatic
-- user_version 1..3 migrations). Apply only after a reviewed plan and backup.
CREATE TABLE IF NOT EXISTS app_users (
  owner_id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS owner_namespaces (
  legacy_key TEXT PRIMARY KEY,
  owner_id TEXT,
  status TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '{}',
  decided_by TEXT,
  decided_at TEXT
);
CREATE TABLE IF NOT EXISTS course_catalog (
  id TEXT PRIMARY KEY,
  owner_id TEXT,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  cover TEXT,
  visibility TEXT NOT NULL DEFAULT 'private',
  status TEXT NOT NULL DEFAULT 'draft',
  version INTEGER NOT NULL DEFAULT 1,
  source_ref TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS course_catalog_visibility ON course_catalog(visibility, status);
CREATE INDEX IF NOT EXISTS course_catalog_owner ON course_catalog(owner_id);
CREATE TABLE IF NOT EXISTS knowledge_nodes (
  id TEXT PRIMARY KEY,
  course_id TEXT NOT NULL,
  parent_id TEXT,
  sort INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL,
  level INTEGER NOT NULL DEFAULT 1,
  summary TEXT NOT NULL DEFAULT '',
  content_l1 TEXT NOT NULL DEFAULT '',
  content_l2 TEXT NOT NULL DEFAULT '',
  goals_json TEXT NOT NULL DEFAULT '[]',
  source_ref TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  visibility TEXT NOT NULL DEFAULT 'private',
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(course_id, parent_id, title)
);
CREATE INDEX IF NOT EXISTS knowledge_nodes_course ON knowledge_nodes(course_id, parent_id, sort);
CREATE TABLE IF NOT EXISTS knowledge_relations (
  id TEXT PRIMARY KEY,
  from_node TEXT NOT NULL,
  to_node TEXT NOT NULL,
  type TEXT NOT NULL,
  source_id TEXT,
  status TEXT NOT NULL DEFAULT 'candidate',
  created_at TEXT NOT NULL,
  UNIQUE(from_node, to_node, type)
);
CREATE TABLE IF NOT EXISTS syllabus_mappings (
  id TEXT PRIMARY KEY,
  node_id TEXT NOT NULL,
  exam_code TEXT NOT NULL,
  syllabus_version TEXT NOT NULL,
  item TEXT NOT NULL,
  scope_status TEXT NOT NULL DEFAULT 'candidate',
  source_id TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(node_id, exam_code, syllabus_version, item)
);
CREATE TABLE IF NOT EXISTS content_sources (
  id TEXT PRIMARY KEY,
  owner_id TEXT,
  title TEXT NOT NULL,
  url TEXT,
  internal_path TEXT,
  publisher TEXT NOT NULL DEFAULT '',
  accessed_at TEXT,
  version TEXT NOT NULL DEFAULT '',
  license_status TEXT NOT NULL DEFAULT 'unknown',
  scope TEXT NOT NULL DEFAULT 'metadata',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS content_sources_owner ON content_sources(owner_id);
CREATE TABLE IF NOT EXISTS resource_links (
  id TEXT PRIMARY KEY,
  course_id TEXT,
  node_id TEXT,
  source_id TEXT,
  document_id TEXT,
  owner_id TEXT,
  kind TEXT NOT NULL,
  anchor TEXT,
  permission TEXT NOT NULL DEFAULT 'private',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS resource_links_node ON resource_links(node_id, course_id);
CREATE TABLE IF NOT EXISTS questions (
  id TEXT PRIMARY KEY,
  owner_id TEXT,
  current_version INTEGER NOT NULL DEFAULT 1,
  visibility TEXT NOT NULL DEFAULT 'public_fixed',
  scene TEXT NOT NULL DEFAULT 'course',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS questions_visibility ON questions(visibility, scene);
CREATE INDEX IF NOT EXISTS questions_owner ON questions(owner_id);
CREATE TABLE IF NOT EXISTS question_versions (
  question_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  type TEXT NOT NULL,
  course_id TEXT,
  subject TEXT NOT NULL DEFAULT '',
  topic TEXT NOT NULL DEFAULT '',
  prompt TEXT NOT NULL,
  options_json TEXT,
  parts_json TEXT,
  answer_json TEXT NOT NULL,
  explanation TEXT NOT NULL DEFAULT '',
  difficulty TEXT NOT NULL DEFAULT '',
  source_type TEXT NOT NULL,
  source_ref TEXT,
  license_status TEXT NOT NULL DEFAULT 'unknown',
  content_hash TEXT NOT NULL,
  review_status TEXT NOT NULL DEFAULT 'unreviewed',
  created_at TEXT NOT NULL,
  PRIMARY KEY(question_id, version)
);
CREATE INDEX IF NOT EXISTS question_versions_review ON question_versions(review_status);
CREATE TABLE IF NOT EXISTS question_knowledge (
  question_id TEXT NOT NULL,
  question_version INTEGER NOT NULL,
  node_id TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'primary',
  part_id TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(question_id, question_version, node_id, role, part_id)
);
CREATE TABLE IF NOT EXISTS question_reviews (
  id TEXT PRIMARY KEY,
  question_id TEXT NOT NULL,
  question_version INTEGER NOT NULL,
  reviewer TEXT NOT NULL,
  method TEXT NOT NULL,
  result TEXT NOT NULL,
  independent_answer TEXT,
  evidence TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_blueprints (
  id TEXT NOT NULL,
  version INTEGER NOT NULL,
  mode TEXT NOT NULL,
  exam_code TEXT NOT NULL DEFAULT '408',
  total_score REAL NOT NULL,
  duration_minutes INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft',
  definition_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(id, version)
);
CREATE TABLE IF NOT EXISTS papers (
  id TEXT PRIMARY KEY,
  blueprint_id TEXT,
  mode TEXT NOT NULL,
  exam_year TEXT,
  owner_id TEXT,
  status TEXT NOT NULL,
  total_score REAL,
  duration_minutes INTEGER,
  snapshot_hash TEXT NOT NULL,
  source_ref TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS papers_owner ON papers(owner_id, status);
CREATE TABLE IF NOT EXISTS paper_questions (
  paper_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  question_id TEXT NOT NULL,
  question_version INTEGER NOT NULL,
  points REAL NOT NULL DEFAULT 1,
  body_snapshot TEXT NOT NULL,
  PRIMARY KEY(paper_id, position)
);
CREATE TABLE IF NOT EXISTS paper_answers (
  paper_id TEXT NOT NULL,
  question_id TEXT NOT NULL,
  answer_json TEXT NOT NULL,
  rubric_json TEXT,
  PRIMARY KEY(paper_id, question_id)
);
CREATE TABLE IF NOT EXISTS attempts (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  scene TEXT NOT NULL,
  question_id TEXT NOT NULL,
  question_version INTEGER NOT NULL,
  paper_id TEXT,
  answer_json TEXT NOT NULL,
  score REAL,
  max_score REAL,
  grading_method TEXT NOT NULL DEFAULT 'deterministic',
  grading_status TEXT NOT NULL DEFAULT 'graded',
  duration_ms INTEGER,
  evidence_json TEXT,
  idempotency_key TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(owner_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS attempts_owner ON attempts(owner_id, scene, question_id);
CREATE TABLE IF NOT EXISTS attempt_responses (
  attempt_id TEXT NOT NULL,
  part_id TEXT NOT NULL DEFAULT '',
  answer_json TEXT NOT NULL,
  score REAL,
  feedback TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(attempt_id, part_id)
);
CREATE TABLE IF NOT EXISTS mastery_evidence (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  source_id TEXT NOT NULL,
  reliability TEXT NOT NULL DEFAULT 'unrated',
  scene TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS mastery_evidence_owner ON mastery_evidence(owner_id, node_id);
CREATE TABLE IF NOT EXISTS generation_requests (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  scene TEXT NOT NULL,
  request_json TEXT NOT NULL,
  budget_json TEXT,
  status TEXT NOT NULL DEFAULT 'queued',
  job_id TEXT,
  result_ref TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_events (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  scene TEXT NOT NULL,
  action TEXT NOT NULL,
  question_id TEXT,
  question_version INTEGER,
  payload_json TEXT NOT NULL DEFAULT '{}',
  effective_at TEXT,
  source TEXT NOT NULL DEFAULT 'legacy',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS learning_events_owner ON learning_events(owner_id, scene, question_id);
