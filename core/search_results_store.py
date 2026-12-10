"""Disk-backed storage for a single Deep Search run."""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path

from core.deep_search import SearchBatch, SearchFile, SearchHit, SearchIssue

_HIT_COLUMNS = 'path, filename, page, keyword, source, context, position, edit_distance, file_order'


def stable_hit_order(order: str) -> str:
    """Resolve ties as if files had been scanned sequentially."""
    if order.endswith(', id DESC'):
        return f"{order.removesuffix(', id DESC')}, file_order DESC, id DESC"
    return f"{order.removesuffix(', id')}, file_order, id"


class SearchResultsStore:
    """Keep all occurrences exportable while the dialog only loads visible rows."""

    def __init__(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(prefix="pdfdocuedit-search-")
        self.path = Path(self._temporary.name) / "results.sqlite3"
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(f"""
            CREATE TABLE hits (
                id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, filename TEXT NOT NULL,
                page INTEGER NOT NULL, keyword TEXT NOT NULL, source TEXT NOT NULL,
                context TEXT NOT NULL, position INTEGER NOT NULL, edit_distance INTEGER,
                file_order INTEGER NOT NULL
            );
            CREATE TABLE files (
                path TEXT PRIMARY KEY, filename TEXT NOT NULL, pages INTEGER NOT NULL,
                matching_pages INTEGER NOT NULL, matches INTEGER NOT NULL,
                no_text INTEGER NOT NULL
            );
            CREATE TABLE issues (
                path TEXT NOT NULL, filename TEXT NOT NULL, message TEXT NOT NULL
            );
            CREATE INDEX hits_path ON hits(path);
            CREATE INDEX hits_keyword ON hits(keyword);
            CREATE TABLE pending_hits AS SELECT {_HIT_COLUMNS} FROM hits WHERE 0;
            CREATE INDEX pending_hits_path ON pending_hits(path);
        """)

    @classmethod
    def open_reader(cls, path: str | Path) -> SearchResultsStore:
        reader = object.__new__(cls)
        reader.path = Path(path)
        reader._temporary = None
        reader.db = sqlite3.connect(reader.path.as_uri() + "?mode=ro", uri=True)
        reader.db.execute("BEGIN")
        return reader

    @classmethod
    def open_writer(cls, path: str | Path) -> SearchResultsStore:
        writer = object.__new__(cls)
        writer.path = Path(path)
        writer._temporary = None
        writer.db = sqlite3.connect(writer.path)
        writer.db.execute("PRAGMA synchronous=NORMAL")
        return writer

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
            self.db = None
            if self._temporary is not None:
                self._temporary.cleanup()

    def remove_incomplete_files(self) -> None:
        """Drop streamed hits from a file interrupted before its summary arrived."""
        with self.db:
            self.db.execute("DELETE FROM hits WHERE path NOT IN (SELECT path FROM files)")
            self.db.execute("DELETE FROM pending_hits")

    def discard_incomplete_file(self, path: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM hits WHERE path=? AND NOT EXISTS (SELECT 1 FROM files WHERE path=?)",
                            (path, path))
            self.db.execute("DELETE FROM pending_hits WHERE path=?", (path,))

    def hit_count(self, paths: Sequence[str] | None = None,
                  keyword: str = "", source: str = "", *, cutoff: int | None = None) -> int:
        where, args = self._where(paths, keyword, source, cutoff)
        return int(self.db.execute(f"SELECT COUNT(*) FROM hits{where}", args).fetchone()[0])

    def add(self, batch: SearchBatch) -> None:
        with self.db:
            if batch.hits:
                table = 'pending_hits' if batch.staged else 'hits'
                self.db.executemany(
                    f"INSERT INTO {table}({_HIT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ((h.path, h.filename, h.page, h.keyword, h.source, h.context, h.position, h.edit_distance, batch.file_order)
                     for h in batch.hits),
                )
            if batch.file:
                f = batch.file
                if batch.staged:
                    self.db.execute(f"INSERT INTO hits({_HIT_COLUMNS}) SELECT {_HIT_COLUMNS} "
                                    "FROM pending_hits WHERE path=? ORDER BY rowid", (f.path,))
                    self.db.execute("DELETE FROM pending_hits WHERE path=?", (f.path,))
                self.db.execute(
                    "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?)",
                    (f.path, f.filename, f.pages, f.matching_pages, f.matches, int(f.no_text)),
                )
            if batch.issue:
                i = batch.issue
                if batch.staged:
                    self.db.execute("DELETE FROM pending_hits WHERE path=?", (i.path,))
                self.db.execute("INSERT INTO issues VALUES (?, ?, ?)", (i.path, i.filename, i.message))

    def files(self) -> list[SearchFile]:
        return [SearchFile(*row[:5], bool(row[5])) for row in self.db.execute(
            "SELECT path, filename, pages, matching_pages, matches, no_text "
            "FROM files WHERE matches > 0 ORDER BY filename COLLATE NOCASE, path"
        )]

    def issues(self) -> list[SearchIssue]:
        return [SearchIssue(*row) for row in self.db.execute(
            "SELECT path, filename, message FROM issues ORDER BY filename COLLATE NOCASE, path"
        )]

    def counts(self, paths: Sequence[str] | None = None,
               keyword: str = "", source: str = "") -> tuple[int, int, int]:
        where, args = self._where(paths, keyword, source)
        hits, files = self.db.execute(
            f"SELECT COUNT(*), COUNT(DISTINCT path) FROM hits{where}", args
        ).fetchone()
        pages = self.db.execute(
            f"SELECT COUNT(*) FROM (SELECT path, page FROM hits{where} GROUP BY path, page)",
            args,
        ).fetchone()[0]
        return int(hits), int(files), int(pages)

    def _where(self, paths: Sequence[str] | None, keyword: str,
               source: str, cutoff: int | None = None) -> tuple[str, list[str | int]]:
        clauses: list[str] = []
        args: list[str | int] = []
        if cutoff is not None:
            clauses.append("id <= ?")
            args.append(cutoff)
        if paths is not None:
            if not paths:
                return " WHERE 0", []
            clauses.append("path IN (" + ",".join("?" for _ in paths) + ")")
            args.extend(paths)
        if keyword:
            clauses.append("keyword = ?")
            args.append(keyword)
        if source:
            clauses.append("source = ?")
            args.append(source)
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), args

    def iter_hits(self, paths: Sequence[str] | None = None,
                  keyword: str = "", source: str = "",
                  order: str = "path COLLATE NOCASE, page, position, id") -> Iterator[SearchHit]:
        where, args = self._where(paths, keyword, source)
        cursor = self.db.execute(
            "SELECT path, filename, page, keyword, source, context, position, edit_distance "
            f"FROM hits{where} ORDER BY {stable_hit_order(order)}", args
        )
        for row in cursor:
            yield SearchHit(*row)

    def hit_page(self, offset: int, limit: int, paths: Sequence[str] | None = None,
                 keyword: str = "", source: str = "",
                 order: str = "path COLLATE NOCASE, page, position, id",
                 *, cutoff: int | None = None) -> list[SearchHit]:
        where, args = self._where(paths, keyword, source, cutoff)
        rows = self.db.execute(
            "SELECT path, filename, page, keyword, source, context, position, edit_distance "
            f"FROM hits{where} ORDER BY {stable_hit_order(order)} LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )
        return [SearchHit(*row) for row in rows]
