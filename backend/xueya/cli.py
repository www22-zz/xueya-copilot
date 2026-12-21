"""Python maintenance CLI. Backups/doctor never run startup recovery on live data."""
import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path
import httpx
from .backup import create_backup, inventory, restore_backup
from .common import AppError, dumps, require, utc_now
from .config import load_config
from .database import Database
from .maintenance import ReadOnlyDatabase, apply, plan
from .platform import Platform
from .repository import Repository


def _server_lock(config):
    return config.data_dir / "server.json"


def _assert_server_stopped(config):
    lock = _server_lock(config)
    if not lock.exists():
        return
    from .server import pid_alive
    info = json.loads(lock.read_text(encoding="utf-8"))
    require(not pid_alive(info.get("pid")), "SERVER_RUNNING_STOP_BEFORE_MAINTENANCE")


def _open_database(config):
    filename = config.data_dir / "workspace.sqlite"
    require(filename.is_file(), "DATABASE_NOT_FOUND")
    return Database(filename)


async def main(args=None):
    parser = argparse.ArgumentParser(description="学涯 Copilot 本地工程工具")
    parser.add_argument("command", nargs="?", default="doctor",
                        choices=["doctor", "init", "backup", "restore", "export", "gc", "stop",
                                 "cleanup-plan", "cleanup-apply", "catalog-migrate", "catalog-import", "catalog-verify"])
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--apply", action="store_true", help="实际清理无历史版本引用的原件；默认只预览")
    parser.add_argument("--owners", default="", help="维护命令的 owner 白名单（逗号分隔）")
    parser.add_argument("--residue", action="store_true", help="维护命令同时清理旧 learning 残留（全局）")
    parser.add_argument("--backup-dir", default="", help="cleanup-apply 的备份父目录")
    parser.add_argument("--confirmation", default="", help="cleanup-plan 输出的确认令牌")
    options = parser.parse_args(args)
    config, command = load_config(), options.command
    owners = [item.strip() for item in options.owners.split(",") if item.strip()]
    if command == "doctor":
        from . import judge_toolchain
        judge = judge_toolchain.detect(force=True)
        print(json.dumps({"python": sys.version.split()[0], "pythonSupported": sys.version_info >= (3, 11), "sqlite": sqlite3.sqlite_version, "dataDir": str(config.data_dir), "model": config.model, "apiConfigured": bool(config.api_key), "inference": "external-api-only", "pythonRequired": True, "gpuRequired": False,
                          "codeEvaluation": {"languages": judge["languages"], "detail": judge["capabilities"]}}, ensure_ascii=False, indent=2))
        require(sys.version_info >= (3, 11), "PYTHON_VERSION_UNSUPPORTED")
        return
    if command == "restore":
        require(len(options.paths) == 2, "RESTORE_REQUIRES_SOURCE_AND_NEW_DESTINATION")
        print(dumps(restore_backup(*options.paths)))
        return
    if command == "backup":
        require(len(options.paths) == 1, "BACKUP_REQUIRES_NEW_DESTINATION")
        print(dumps(create_backup(config.data_dir, options.paths[0])))
        return
    if command == "stop":
        lock = _server_lock(config)
        require(lock.exists(), "SERVER_PID_NOT_FOUND")
        info = json.loads(lock.read_text(encoding="utf-8"))
        async with httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False) as client:
            base = "http://127.0.0.1:"+str(int(info["port"]))
            response = await client.get(base+"/api/health")
            require(response.json().get("instanceId") == info["instanceId"], "SERVER_IDENTITY_MISMATCH")
            response = await client.post(base+"/api/platform/shutdown", headers={"X-Xueya-Stop": info["stopToken"]})
            require(response.is_success, "STOP_REJECTED")
        print("已请求安全停止")
        return
    if command in ("catalog-migrate", "catalog-import", "catalog-verify"):
        from .catalog import apply_schema, schema_ready
        from .catalog_import import import_catalog
        from .common import require as _require
        database_path = config.data_dir / "workspace.sqlite"
        if command == "catalog-verify":
            if not database_path.is_file():
                raise SystemExit("DATABASE_NOT_FOUND")
            probe = sqlite3.connect(database_path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                ready = probe.execute("SELECT value FROM meta WHERE key='catalog:schema-version'").fetchone()
                counts = {name: probe.execute('SELECT COUNT(*) FROM "%s"' % name).fetchone()[0]
                          for name in ("course_catalog", "knowledge_nodes", "questions", "question_versions",
                                       "papers", "attempts", "content_sources")} if ready else {}
            finally:
                probe.close()
            print(dumps({"schemaReady": bool(ready), "counts": counts}))
            return
        _assert_server_stopped(config)
        _require(database_path.is_file(), "DATABASE_NOT_FOUND")
        database = Database(database_path)
        try:
            if command == "catalog-migrate":
                if schema_ready(database):
                    print(dumps({"schemaReady": True, "alreadyApplied": True}))
                    return
                _require(bool(options.backup_dir), "BACKUP_DIR_REQUIRED")
                backup = create_backup(config.data_dir, Path(options.backup_dir))
                applied = apply_schema(database)
                database.execute("INSERT INTO audits(id,user_id,course_id,action_id,data,at) VALUES(?,?,?,?,?,?)",
                                 ("catalog-migrate-" + __import__("uuid").uuid4().hex[:20], "system", "maintenance",
                                  "catalog-migrate-v1", dumps({"schemaVersion": applied["version"], "backup": str(backup)}),
                                  utc_now()))
                print(dumps({"schema": applied, "backup": backup}))
                return
            _require(schema_ready(database), "CATALOG_SCHEMA_NOT_APPLIED")
            if options.apply:
                _require(bool(options.backup_dir), "BACKUP_DIR_REQUIRED")
                backup = create_backup(config.data_dir, Path(options.backup_dir))
            else:
                backup = None
            report = import_catalog(database, config.data_dir, dry_run=not options.apply)
            print(dumps({"dryRun": report.get("dryRun"), "backup": str(backup) if backup else None,
                         "imported": report.get("imported"), "unchanged": report.get("unchanged"),
                         "conflicts": report.get("conflicts"), "skipped": report.get("skipped"),
                         "unresolved": report.get("unresolved"), "reconcile": report.get("reconcile")}))
        finally:
            database.close()
        return
    if command in ("cleanup-plan", "cleanup-apply"):
        # Destructive maintenance never runs while the service is live.
        _assert_server_stopped(config)
        if command == "cleanup-plan":
            database = ReadOnlyDatabase(config.data_dir / "workspace.sqlite")
            try:
                print(dumps(plan(database, config.data_dir, owners=owners or None, residue=bool(options.residue)), indent=2))
            finally:
                database.close()
            return
        require(bool(options.confirmation), "CONFIRMATION_REQUIRED")
        require(bool(options.backup_dir), "BACKUP_DIR_REQUIRED")
        database = _open_database(config)
        try:
            result = apply(database, config.data_dir, confirmation=options.confirmation,
                           backup_root=Path(options.backup_dir), owners=owners,
                           residue=bool(options.residue))
            print(dumps(result, indent=2))
        finally:
            database.close()
        return
    platform = Platform(config.data_dir, config.api_slots, recover=False, preserve_legacy_data=config.preserve_legacy_data)
    try:
        platform.resources.set_reserved_text_slots(getattr(config, 'text_reserved_slots', 0))
    except Exception:
        pass
    try:
        if command == "init":
            print(dumps({"ok": True, "dataDir": str(config.data_dir), "courses": platform.repo.courses(platform.user_id)}))
        elif command == "export":
            require(len(options.paths) == 1 and not Path(options.paths[0]).exists(), "EXPORT_REQUIRES_NEW_FILE")
            with Path(options.paths[0]).open("x", encoding="utf-8") as stream:
                json.dump({"schemaVersion": 1, "workspace": platform.repo.get_workspace(platform.user_id), "courses": platform.repo.courses(platform.user_id)}, stream, ensure_ascii=False, indent=2)
            print("导出完成")
        elif command == "gc":
            refs = {value["fileHash"] for row in platform.db.all("SELECT data FROM revisions WHERE kind='document'") if (value := json.loads(row["data"])).get("fileHash")}
            refs.update(value['bundleHash'] for row in platform.db.all("SELECT input FROM jobs WHERE type='rag-prepared-pdf'")
                        if (value := json.loads(row['input'])).get('bundleHash'))
            candidates = [f for f in inventory(platform.files) if f["hash"] not in refs]
            if options.apply:
                for file in candidates:
                    platform.files.path(file["hash"]).unlink()
            print(dumps({"dryRun": not options.apply, "candidates": candidates}))
    finally:
        await platform.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except AppError as error:
        print(error.code, file=sys.stderr)
        raise SystemExit(1)
