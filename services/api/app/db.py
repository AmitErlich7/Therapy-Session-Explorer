"""SQLite job store. Only the API process writes to it."""
import sqlite3
import threading
import time

COLUMNS = [
    "job_id", "owner", "title", "youtube_url", "excerpt_start", "duration", "source",
    "media_kind", "stage", "status", "reason", "roles", "prompt", "transcript_key",
    "media_key", "audio_key", "result_key", "created_at", "updated_at",
    "analysis_queued_at", "analysis_started_at",
    "transcription_cache", "analysis_cache", "deepgram_calls", "llm_calls", "trace_context",
]
# Columns added after the first version; existing databases get them on start-up.
ADDED_COLUMNS = {"transcription_cache": "TEXT", "analysis_cache": "TEXT",
                 "deepgram_calls": "INTEGER", "llm_calls": "INTEGER", "trace_context": "TEXT"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
    youtube_url TEXT NOT NULL, excerpt_start REAL NOT NULL, duration REAL NOT NULL,
    source TEXT NOT NULL, media_kind TEXT,
    stage TEXT NOT NULL DEFAULT 'submitted', status TEXT NOT NULL DEFAULT 'waiting',
    reason TEXT, roles TEXT, prompt TEXT,
    transcript_key TEXT, media_key TEXT, audio_key TEXT, result_key TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL,
    analysis_queued_at REAL, analysis_started_at REAL,
    transcription_cache TEXT, analysis_cache TEXT, deepgram_calls INTEGER, llm_calls INTEGER, trace_context TEXT
);
CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner);
"""


class Database:
    def __init__(self, path: str):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            have = {row["name"] for row in self._conn.execute("PRAGMA table_info(jobs)")}
            for name, sql_type in ADDED_COLUMNS.items():
                if name not in have:
                    self._conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
            self._conn.commit()

    def create_job(self, **fields) -> None:
        now = time.time()
        fields.setdefault("created_at", now)
        fields.setdefault("updated_at", now)
        self._check(fields)
        names = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        with self._lock:
            self._conn.execute(f"INSERT INTO jobs ({names}) VALUES ({marks})", list(fields.values()))
            self._conn.commit()

    def update_job(self, job_id: str, **fields) -> None:
        fields["updated_at"] = time.time()
        self._check(fields)
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._lock:
            self._conn.execute(f"UPDATE jobs SET {sets} WHERE job_id = ?", [*fields.values(), job_id])
            self._conn.commit()

    def get_job(self, job_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list_jobs(self, owner: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE owner = ? ORDER BY created_at", (owner,)).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _check(fields: dict) -> None:
        unknown = set(fields) - set(COLUMNS)
        if unknown:  # column names come from code, but never format unknown ones into SQL
            raise ValueError(f"unknown job columns: {sorted(unknown)}")
