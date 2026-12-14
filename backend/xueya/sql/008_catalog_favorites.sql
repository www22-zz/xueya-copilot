-- Catalog favorites (schema v5): owner-scoped favorites of catalog knowledge nodes.
-- Explicitly applied through catalog-migrate/apply_schema only; never auto-DDL at runtime.
CREATE TABLE IF NOT EXISTS catalog_favorites (
  owner_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  course_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(owner_id, node_id)
);
CREATE INDEX IF NOT EXISTS catalog_favorites_owner ON catalog_favorites(owner_id, created_at);
