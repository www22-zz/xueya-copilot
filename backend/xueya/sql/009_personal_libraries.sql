CREATE TABLE IF NOT EXISTS personal_libraries (
    user_id TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    linked_course_id TEXT,
    owns_scope INTEGER NOT NULL CHECK (owns_scope IN (0, 1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1)),
    version INTEGER NOT NULL DEFAULT 1,
    create_signature TEXT,
    PRIMARY KEY (user_id, id),
    FOREIGN KEY (user_id, id) REFERENCES courses(user_id, id)
);
CREATE INDEX IF NOT EXISTS personal_library_live_sources
ON entities(user_id,id,course_id) WHERE kind='source' AND deleted=0;
