"""SQLite-backed conversion cache primitives.

The converter keeps thin compatibility wrappers around this module so existing
CLI callers retain their function names while cache schema and SQL live here.
"""

from datetime import datetime
import hashlib
from pathlib import Path
import threading


class CacheStore:
    def __init__(self, lock=None):
        self._lock = lock or threading.Lock()

    @staticmethod
    def params_hash(**kwargs):
        payload = repr(sorted(kwargs.items()))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def file_hash(file_path):
        hasher = hashlib.sha256()
        with open(file_path, "rb") as source:
            for chunk in iter(lambda: source.read(65536), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def initialize(connection, schema_version):
        cursor = connection.cursor()
        cursor.execute("PRAGMA user_version")
        user_version = cursor.fetchone()[0]
        if user_version != schema_version:
            cursor.execute("DROP TABLE IF EXISTS processed_files")
            cursor.execute("PRAGMA user_version = {}".format(int(schema_version)))
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS processed_files (
                file_hash TEXT NOT NULL,
                params_hash TEXT NOT NULL,
                file_path TEXT,
                file_size INTEGER,
                mode TEXT,
                word_mode TEXT,
                ocr_engine TEXT,
                output_path TEXT,
                processed_at TEXT,
                PRIMARY KEY (file_hash, params_hash)
            )"""
        )
        # Additive migration also supports databases created by older builds.
        columns = {row[1] for row in cursor.execute("PRAGMA table_info(processed_files)")}
        for column, kind in (("output_hash", "TEXT"), ("output_size", "INTEGER")):
            if column not in columns:
                cursor.execute("ALTER TABLE processed_files ADD COLUMN {} {}".format(column, kind))
        connection.commit()
        return connection

    @staticmethod
    def clear(database_path):
        ok = True
        for suffix in ("", "-wal", "-shm"):
            target = Path("{}{}".format(database_path, suffix))
            try:
                target.unlink(missing_ok=True)
            except OSError:
                ok = False
        return ok

    def check(self, connection, file_hash, params_hash, mode, word_mode, ocr_engine):
        with self._lock:
            cursor = connection.cursor()
            cursor.execute(
                """SELECT output_path, processed_at, output_hash, output_size FROM processed_files
                   WHERE file_hash = ? AND params_hash = ?
                     AND mode = ? AND word_mode = ? AND ocr_engine = ?""",
                (file_hash, params_hash, mode, word_mode or "", ocr_engine or ""),
            )
            result = cursor.fetchone()
            if not result:
                return None, None
            output_path, processed_at, output_hash, output_size = result
            try:
                cached_file = Path(output_path)
                if (output_hash and cached_file.is_file()
                        and cached_file.stat().st_size == output_size
                        and self.file_hash(cached_file) == output_hash):
                    return output_path, processed_at
            except (OSError, TypeError, ValueError):
                pass
            return None, None

    def save(self, connection, file_hash, params_hash, file_path, file_size,
             mode, word_mode, ocr_engine, output_path):
        # Hash before the DB lock; a missing/unreadable result must not be cached.
        output_path = Path(output_path).resolve()
        output_size = output_path.stat().st_size
        if output_size <= 0:
            return
        output_hash = self.file_hash(output_path)
        with self._lock:
            cursor = connection.cursor()
            cursor.execute(
                """INSERT OR REPLACE INTO processed_files
                   (file_hash, params_hash, file_path, file_size, mode, word_mode,
                    ocr_engine, output_path, processed_at, output_hash, output_size)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (file_hash, params_hash, str(file_path), file_size, mode,
                 word_mode or "", ocr_engine or "", str(output_path),
                 datetime.now().isoformat(), output_hash, output_size),
            )
            connection.commit()
