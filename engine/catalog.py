"""Analyse once, reuse every time.

Every media file is identified by a fingerprint of its content, never by its
name. Each analysis step stores its result per fingerprint, with a version, so
a step reruns only when the file changes or the step itself is improved.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from .ff import MediaInfo

_CHUNK = 1 << 20

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    fp TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER, kind TEXT,
    camera TEXT DEFAULT '', roll TEXT DEFAULT '', info TEXT NOT NULL, first_seen REAL
);
CREATE INDEX IF NOT EXISTS files_path ON files(path);
CREATE TABLE IF NOT EXISTS results (
    fp TEXT NOT NULL, step TEXT NOT NULL, version INTEGER NOT NULL,
    data TEXT NOT NULL, created REAL, PRIMARY KEY (fp, step)
);
"""


def fingerprint(path: Path) -> str:
    """Size plus a hash of the first, middle and last megabyte.

    Renaming, moving or copying a file keeps its fingerprint.
    """
    size = path.stat().st_size
    h = hashlib.sha1(str(size).encode())
    with path.open("rb") as f:
        for offset in sorted({0, max(0, size // 2 - _CHUNK // 2), max(0, size - _CHUNK)}):
            f.seek(offset)
            h.update(f.read(_CHUNK))
    return h.hexdigest()[:20]


class FileRow:
    def __init__(self, row: sqlite3.Row):
        self.fp: str = row["fp"]
        self.path = Path(row["path"])
        self.size: int = row["size"]
        self.kind: str = row["kind"]
        self.camera: str = row["camera"]
        self.roll: str = row["roll"]
        self.info = MediaInfo.model_validate_json(row["info"])


class Catalog:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)

    # files -----------------------------------------------------------------
    def file(self, fp: str) -> FileRow | None:
        row = self.db.execute("SELECT * FROM files WHERE fp=?", (fp,)).fetchone()
        return FileRow(row) if row else None

    def file_by_path(self, path: Path) -> FileRow | None:
        row = self.db.execute("SELECT * FROM files WHERE path=?", (str(path),)).fetchone()
        return FileRow(row) if row else None

    def files(self, kind: str | None = None) -> list[FileRow]:
        q, args = "SELECT * FROM files", ()
        if kind:
            q, args = q + " WHERE kind=?", (kind,)
        return [FileRow(r) for r in self.db.execute(q + " ORDER BY path", args)]

    def upsert_file(self, fp: str, path: Path, info: MediaInfo, camera: str = "", roll: str = "") -> None:
        self.db.execute(
            "INSERT INTO files (fp, path, size, kind, camera, roll, info, first_seen) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(fp) DO UPDATE SET path=excluded.path, size=excluded.size, camera=excluded.camera, roll=excluded.roll",
            (fp, str(path), path.stat().st_size, info.kind, camera, roll, info.model_dump_json(), time.time()),
        )
        self.db.commit()

    # step results ----------------------------------------------------------
    def get(self, fp: str, step: str, version: int = 1) -> Any | None:
        row = self.db.execute("SELECT version, data FROM results WHERE fp=? AND step=?", (fp, step)).fetchone()
        if row is None or row["version"] != version:
            return None
        return json.loads(row["data"])

    def put(self, fp: str, step: str, data: Any, version: int = 1) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO results (fp, step, version, data, created) VALUES (?,?,?,?,?)",
            (fp, step, version, json.dumps(data), time.time()),
        )
        self.db.commit()

    def cached(self, fp: str, step: str, version: int, compute: Callable[[], Any], force: bool = False) -> tuple[Any, bool]:
        """Return (result, was_cached). Runs compute() only when needed."""
        if not force:
            hit = self.get(fp, step, version)
            if hit is not None:
                return hit, True
        data = compute()
        self.put(fp, step, data, version)
        return data, False

    def summary(self) -> dict[str, int]:
        out = {"files": self.db.execute("SELECT COUNT(*) FROM files").fetchone()[0]}
        for row in self.db.execute("SELECT step, COUNT(*) AS n FROM results GROUP BY step ORDER BY step"):
            out[row["step"]] = row["n"]
        return out
