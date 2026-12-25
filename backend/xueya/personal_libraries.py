"""Independent library metadata over the platform's existing storage scopes."""

from .common import digest, identifier, require


class PersonalLibraries:
    def __init__(self, platform):
        self.db, self.repo = platform.db, platform.repo

    def _rows(self, owner, library_id=None):
        return self.db.all(
            "SELECT c.id,c.name AS course_name,l.name,l.linked_course_id,l.owns_scope,"
            "COALESCE(l.version,0) AS version FROM courses c LEFT JOIN personal_libraries l "
            "ON l.user_id=c.user_id AND l.id=c.id WHERE c.user_id=? AND c.archived=0 "
            "AND COALESCE(l.deleted,0)=0" + (" AND c.id=?" if library_id is not None else "") + " ORDER BY c.id",
            (owner, library_id) if library_id is not None else (owner,),
        )

    def _project(self, owner, rows, *, count):
        courses = {course["id"]: course["name"] for course in self.linkable_courses(owner)}
        counts = {}
        if count and rows:
            ids = [row["id"] for row in rows]
            # Count active visible documents without reading the originals or chunks.
            marks = ",".join("?" for _ in ids)
            counts = {row["course_id"]: row["total"] for row in self.db.all(
                "SELECT course_id,COUNT(*) AS total FROM entities WHERE user_id=? "
                "AND kind='document' AND deleted=0 AND COALESCE(json_extract(data,'$.archived'),0)=0 "
                "AND COALESCE(json_extract(data,'$.superseded'),0)=0 AND COALESCE(json_extract(data,'$.deleted'),0)=0 "
                "AND (COALESCE(json_extract(data,'$.status'),'')!='示例已索引' OR json_extract(data,'$.fileHash') IS NOT NULL "
                "OR COALESCE(json_array_length(data,'$.chunks'),0)>0) "
                "AND course_id IN (" + marks + ") GROUP BY course_id", (owner, *ids))}
        libraries = []
        for row in rows:
            library_id = row["id"]
            link = row["linked_course_id"] if row["version"] else (
                None if library_id.startswith("kb-") else library_id)
            libraries.append({
                "id": library_id, "courseId": library_id,
                "name": row["name"] or courses.get(library_id, row["course_name"]),
                "linkedCourseId": link, "linkedCourseName": courses.get(link),
                "legacy": not bool(row["owns_scope"]), "version": row["version"],
                **({"documentCount": counts.get(library_id, 0)} if count else {}),
            })
        return libraries

    def list(self, owner, *, count=True):
        return self._project(owner, self._rows(owner), count=count)

    def linkable_courses(self, owner):
        courses = {course["id"]: course for course in self.repo.courses(owner) if not course["archived"]}
        if self.db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='course_catalog'"):
            from .catalog import CatalogRepository
            for row in CatalogRepository(self.db).visible_courses(owner):
                courses.setdefault(row["id"], {"id": row["id"], "name": row["name"]})
        return list(courses.values())

    def resolve(self, owner, library_id, *, count=True):
        identifier(library_id)
        rows = self._rows(owner, library_id)
        require(rows, "LIBRARY_NOT_FOUND")
        return self._project(owner, rows, count=count)[0]

    def is_deleted(self, owner, library_id):
        return bool(self.db.one(
            "SELECT 1 FROM personal_libraries WHERE user_id=? AND id=? AND deleted=1",
            (owner, library_id)))

    def owns_scope(self, owner, library_id):
        return bool(self.db.one(
            "SELECT 1 FROM personal_libraries WHERE user_id=? AND id=? AND owns_scope=1",
            (owner, library_id)))

    def _name_and_link(self, owner, value, existing=None):
        name = value.get("name", existing["name"] if existing else None)
        require(isinstance(name, str) and 0 < len(name.strip()) <= 60, "INVALID_KNOWLEDGE_NAME")
        link = value.get("linkedCourseId", existing["linkedCourseId"] if existing else None)
        if link is not None:
            identifier(link)
            require(any(course["id"] == link for course in self.linkable_courses(owner)), "COURSE_NOT_FOUND")
        return name.strip(), link

    def create(self, owner, value):
        key = identifier(value.get("idempotencyKey"))
        library_id = "pl-" + digest(key)[:32]
        with self.db.transaction():
            name, link = self._name_and_link(owner, value)
            signature = digest([name, link])
            old = self.db.one("SELECT create_signature FROM personal_libraries WHERE user_id=? AND id=?",
                              (owner, library_id))
            if old:
                require(old["create_signature"] == signature, "IDEMPOTENCY_CONFLICT")
            else:
                require(not self.db.one("SELECT 1 FROM courses WHERE user_id=? AND id=?", (owner, library_id)),
                        "IDEMPOTENCY_CONFLICT")
                self.repo.ensure_course(owner, {"id": library_id, "name": name})
                self.db.execute(
                    "INSERT INTO personal_libraries(user_id,id,name,linked_course_id,owns_scope,create_signature)"
                    " VALUES(?,?,?,?,1,?)", (owner, library_id, name, link, signature))
            return self.resolve(owner, library_id)

    def change(self, owner, value, *, delete=False):
        library_id, version = value.get("libraryId"), value.get("version")
        require(type(version) is int and version >= 0, "INVALID_VERSION")
        require(not delete or value.get("confirmed") is True, "CONFIRMATION_REQUIRED")
        with self.db.transaction():
            existing = self.resolve(owner, library_id, count=False)
            require(existing["version"] == version, "VERSION_CONFLICT")
            name, link = ((existing["name"], existing["linkedCourseId"]) if delete
                          else self._name_and_link(owner, value, existing))
            self.db.execute(
                "INSERT INTO personal_libraries(user_id,id,name,linked_course_id,owns_scope,deleted) VALUES(?,?,?,?,0,?) "
                "ON CONFLICT(user_id,id) DO UPDATE SET name=excluded.name,linked_course_id=excluded.linked_course_id,"
                "deleted=excluded.deleted,version=personal_libraries.version+1",
                (owner, library_id, name, link, int(delete)),
            )
            if not delete:
                return self.resolve(owner, library_id)
            return {**existing, "version": version + 1, "deleted": True}
