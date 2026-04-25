#!/usr/bin/env python3
"""
Memory Database - SQLite metadata storage for scalable memory system.
Phase C1: Replaces metadata.json for chunk metadata at scale.
"""

import sqlite3
import json
import os
import time
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager


SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_info (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT UNIQUE NOT NULL,
    hash TEXT,
    category TEXT,
    file_type TEXT,
    boost REAL DEFAULT 1.0,
    size_bytes INTEGER,
    last_indexed TEXT,
    chunk_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    category TEXT,
    file_type TEXT,
    boost REAL DEFAULT 1.0,
    header_context TEXT,
    tags TEXT,  -- JSON array
    char_count INTEGER,
    preview TEXT,
    created_at TEXT,
    FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE,
    UNIQUE(file_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS categories (
    name TEXT PRIMARY KEY,
    chunk_count INTEGER DEFAULT 0,
    last_updated TEXT,
    shard_version INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rebuild_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT,
    completed_at TEXT,
    rebuild_type TEXT,  -- 'full' or 'incremental'
    files_changed INTEGER,
    files_deleted INTEGER,
    chunks_total INTEGER,
    duration_seconds REAL,
    success INTEGER DEFAULT 1,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS search_telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    query TEXT NOT NULL,
    source TEXT DEFAULT 'vector',
    result_count INTEGER DEFAULT 0,
    top_score REAL DEFAULT 0,
    latency_ms REAL DEFAULT 0,
    confidence TEXT,
    top_path TEXT,
    zero_results INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS memory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    item_type TEXT NOT NULL, -- raw, fact, lesson, rule, decision, deprecation, distillation
    content TEXT NOT NULL,
    source TEXT,
    confidence TEXT DEFAULT 'MEDIUM',
    tags TEXT,
    supersedes_id INTEGER,
    active INTEGER DEFAULT 1,
    FOREIGN KEY (supersedes_id) REFERENCES memory_items(id)
);

CREATE INDEX IF NOT EXISTS idx_chunks_file_id ON chunks(file_id);
CREATE INDEX IF NOT EXISTS idx_chunks_category ON chunks(category);
CREATE INDEX IF NOT EXISTS idx_files_path ON files(path);
CREATE INDEX IF NOT EXISTS idx_files_category ON files(category);
CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash);
CREATE INDEX IF NOT EXISTS idx_search_telemetry_timestamp ON search_telemetry(timestamp);
CREATE INDEX IF NOT EXISTS idx_search_telemetry_query ON search_telemetry(query);
CREATE INDEX IF NOT EXISTS idx_memory_items_type ON memory_items(item_type);
CREATE INDEX IF NOT EXISTS idx_memory_items_active ON memory_items(active);
"""


class MemoryDB:
    """SQLite-backed metadata storage for memory chunks."""

    def __init__(self, db_path=None):
        if db_path is None:
            db_path = Path(os.environ.get("VERA_MEMORY_DB", Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "vector_memory" / "memory.db"))
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self):
        with self._conn() as conn:
            conn.executescript(SCHEMA_SQL)
            row = conn.execute("SELECT value FROM schema_info WHERE key='version'").fetchone()
            if not row:
                conn.execute("INSERT INTO schema_info (key, value) VALUES ('version', ?)",
                             (str(SCHEMA_VERSION),))

    def upsert_file(self, path, hash_val, category, file_type, boost, size_bytes, chunk_count):
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO files (path, hash, category, file_type, boost, size_bytes, last_indexed, chunk_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    hash=excluded.hash, category=excluded.category, file_type=excluded.file_type,
                    boost=excluded.boost, size_bytes=excluded.size_bytes,
                    last_indexed=excluded.last_indexed, chunk_count=excluded.chunk_count
            """, (str(path), hash_val, category, file_type, boost, size_bytes,
                  datetime.now().isoformat(), chunk_count))

    def get_file(self, path):
        with self._conn() as conn:
            return conn.execute("SELECT * FROM files WHERE path=?", (str(path),)).fetchone()

    def get_file_hash(self, path):
        with self._conn() as conn:
            row = conn.execute("SELECT hash FROM files WHERE path=?", (str(path),)).fetchone()
            return row['hash'] if row else None

    def delete_file(self, path):
        with self._conn() as conn:
            file_row = conn.execute("SELECT id, category FROM files WHERE path=?", (str(path),)).fetchone()
            if file_row:
                conn.execute("DELETE FROM chunks WHERE file_id=?", (file_row['id'],))
                conn.execute("DELETE FROM files WHERE id=?", (file_row['id'],))
                return file_row['category']
        return None

    def get_all_file_hashes(self):
        with self._conn() as conn:
            rows = conn.execute("SELECT path, hash FROM files").fetchall()
            return {r['path']: r['hash'] for r in rows}

    def insert_chunks(self, file_path, chunks_meta):
        """Insert chunks for a file. Replaces existing chunks for that file."""
        with self._conn() as conn:
            file_row = conn.execute("SELECT id FROM files WHERE path=?", (str(file_path),)).fetchone()
            if not file_row:
                return
            file_id = file_row['id']
            conn.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))
            for cm in chunks_meta:
                conn.execute("""
                    INSERT INTO chunks (file_id, chunk_index, category, file_type, boost,
                                       header_context, tags, char_count, preview, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (file_id, cm['chunk_id'], cm['category'], cm['type'], cm['boost'],
                      cm.get('header_context', ''), json.dumps(cm.get('tags', [])),
                      cm.get('char_count', 0), cm.get('preview', ''),
                      datetime.now().isoformat()))

    def get_chunks_by_category(self, category):
        with self._conn() as conn:
            return conn.execute("""
                SELECT c.*, f.path as file_path FROM chunks c
                JOIN files f ON c.file_id = f.id
                WHERE c.category = ?
                ORDER BY c.file_id, c.chunk_index
            """, (category,)).fetchall()

    def get_all_categories(self):
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT category, COUNT(*) as chunk_count FROM chunks GROUP BY category
            """).fetchall()
            return {r['category']: r['chunk_count'] for r in rows}

    def update_category_stats(self):
        with self._conn() as conn:
            conn.execute("DELETE FROM categories")
            conn.execute("""
                INSERT INTO categories (name, chunk_count, last_updated)
                SELECT category, COUNT(*), ? FROM chunks GROUP BY category
            """, (datetime.now().isoformat(),))

    def get_chunk_count(self):
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) as cnt FROM chunks").fetchone()
            return row['cnt']

    def get_file_count(self):
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) as cnt FROM files").fetchone()
            return row['cnt']

    def log_rebuild(self, rebuild_type, files_changed, files_deleted, chunks_total, duration, success=True, error=None):
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO rebuild_history (started_at, completed_at, rebuild_type,
                    files_changed, files_deleted, chunks_total, duration_seconds, success, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (datetime.now().isoformat(), datetime.now().isoformat(), rebuild_type,
                  files_changed, files_deleted, chunks_total, duration, 1 if success else 0, error))

    def log_search(self, query, source, result_count, top_score, latency_ms, confidence=None, top_path=None):
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO search_telemetry (timestamp, query, source, result_count,
                    top_score, latency_ms, confidence, top_path, zero_results)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (datetime.now().isoformat(), query, source, result_count,
                  top_score or 0, latency_ms or 0, confidence, top_path,
                  1 if result_count == 0 else 0))

    def get_search_stats(self, limit=10):
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM search_telemetry").fetchone()['c']
            zero = conn.execute("SELECT COUNT(*) AS c FROM search_telemetry WHERE zero_results=1").fetchone()['c']
            avg = conn.execute("SELECT AVG(latency_ms) AS v FROM search_telemetry").fetchone()['v'] or 0
            recent = conn.execute("""
                SELECT timestamp, query, source, result_count, top_score, latency_ms, confidence, top_path
                FROM search_telemetry ORDER BY id DESC LIMIT ?
            """, (limit,)).fetchall()
            return {
                'total': total,
                'zero_results': zero,
                'avg_latency_ms': avg,
                'recent': [dict(r) for r in recent]
            }

    def record_memory_item(self, item_type, content, source=None, confidence='MEDIUM', tags=None, supersedes_id=None, active=True):
        with self._conn() as conn:
            cur = conn.execute("""
                INSERT INTO memory_items (created_at, item_type, content, source, confidence, tags, supersedes_id, active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (datetime.now().isoformat(), item_type, content, source, confidence,
                  json.dumps(tags or []), supersedes_id, 1 if active else 0))
            return cur.lastrowid

    def deprecate_memory_items(self, pattern, reason):
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT id FROM memory_items
                WHERE active=1 AND content LIKE '%' || ? || '%'
            """, (pattern,)).fetchall()
            ids = [r['id'] for r in rows]
            if ids:
                conn.executemany("UPDATE memory_items SET active=0 WHERE id=?", [(i,) for i in ids])
            conn.execute("""
                INSERT INTO memory_items (created_at, item_type, content, source, confidence, tags, active)
                VALUES (?, 'deprecation', ?, 'forget-command', 'HIGH', ?, 1)
            """, (datetime.now().isoformat(), f"Deprecated pattern '{pattern}': {reason}", json.dumps(['deprecation', 'forget'])))
            return len(ids)

    def get_deprecation_patterns(self):
        """Return active soft-forget patterns recorded in lifecycle memory."""
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT content FROM memory_items
                WHERE active=1 AND item_type='deprecation'
                ORDER BY id DESC
            """).fetchall()

        patterns = []
        for row in rows:
            content = row['content']
            match = __import__('re').search(r"Deprecated pattern '(.+?)':", content)
            if match:
                patterns.append(match.group(1))
        return patterns

    def get_stats(self):
        with self._conn() as conn:
            chunks = conn.execute("SELECT COUNT(*) as c FROM chunks").fetchone()['c']
            files = conn.execute("SELECT COUNT(*) as c FROM files").fetchone()['c']
            cats = conn.execute("SELECT category, COUNT(*) as c FROM chunks GROUP BY category").fetchall()
            last = conn.execute("SELECT * FROM rebuild_history ORDER BY id DESC LIMIT 1").fetchone()
            return {
                'total_chunks': chunks,
                'total_files': files,
                'categories': {r['category']: r['c'] for r in cats},
                'last_rebuild': dict(last) if last else None,
                'search': self.get_search_stats(limit=5),
                'memory_items': conn.execute("SELECT COUNT(*) AS c FROM memory_items WHERE active=1").fetchone()['c'],
                'db_size_kb': os.path.getsize(self.db_path) / 1024 if self.db_path.exists() else 0
            }

    def migrate_from_json(self, metadata_json_path):
        """Migrate from legacy metadata.json to SQLite."""
        json_path = Path(metadata_json_path)
        if not json_path.exists():
            return False, "metadata.json not found"

        data = json.load(open(json_path))
        documents = data.get('documents', [])
        metadata_list = data.get('metadata', [])

        if not metadata_list:
            return False, "No metadata entries found"

        # Group by file
        files_chunks = {}
        for i, meta in enumerate(metadata_list):
            fp = meta['file']
            if fp not in files_chunks:
                files_chunks[fp] = []
            files_chunks[fp].append(meta)

        with self._conn() as conn:
            for fp, chunks in files_chunks.items():
                cat = chunks[0].get('category', 'knowledge')
                ft = chunks[0].get('type', 'knowledge_base')
                boost = chunks[0].get('boost', 1.0)
                conn.execute("""
                    INSERT OR REPLACE INTO files (path, category, file_type, boost, last_indexed, chunk_count)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (fp, cat, ft, boost, datetime.now().isoformat(), len(chunks)))

                file_row = conn.execute("SELECT id FROM files WHERE path=?", (fp,)).fetchone()
                for cm in chunks:
                    conn.execute("""
                        INSERT OR REPLACE INTO chunks (file_id, chunk_index, category, file_type, boost,
                            header_context, tags, char_count, preview, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (file_row['id'], cm['chunk_id'], cm.get('category', cat),
                          cm.get('type', ft), cm.get('boost', boost),
                          cm.get('header_context', ''), json.dumps(cm.get('tags', [])),
                          cm.get('char_count', 0), cm.get('preview', ''),
                          cm.get('timestamp', datetime.now().isoformat())))

        self.update_category_stats()
        return True, f"Migrated {len(metadata_list)} chunks from {len(files_chunks)} files"


if __name__ == "__main__":
    import sys
    db = MemoryDB()

    if len(sys.argv) < 2:
        print("Usage: python memory_db.py <migrate|stats|categories>")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "migrate":
        ok, msg = db.migrate_from_json(str(Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "vector_memory" / "metadata.json"))
        print(f"{'✅' if ok else '❌'} {msg}")
    elif cmd == "stats":
        stats = db.get_stats()
        print(f"📊 Memory DB Stats:")
        print(f"  Chunks: {stats['total_chunks']}")
        print(f"  Files: {stats['total_files']}")
        print(f"  DB Size: {stats['db_size_kb']:.1f}KB")
        print(f"  Categories: {json.dumps(stats['categories'], indent=2)}")
    elif cmd == "categories":
        cats = db.get_all_categories()
        for name, count in sorted(cats.items(), key=lambda x: -x[1]):
            print(f"  {name}: {count} chunks")
