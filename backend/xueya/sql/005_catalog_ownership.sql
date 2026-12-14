-- Stage 01R incremental catalog migration (schema version 2).
-- Never edit 004 after it has been applied; this file only adds ownership and
-- idempotency columns required for per-node permissions and request replay checks.
ALTER TABLE knowledge_nodes ADD COLUMN owner_id TEXT;
CREATE INDEX IF NOT EXISTS knowledge_nodes_owner ON knowledge_nodes(owner_id, course_id);
ALTER TABLE attempts ADD COLUMN request_hash TEXT;
