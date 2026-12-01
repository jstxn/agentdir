from __future__ import annotations

import json
import os
import sqlite3
import time
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - AgentDir targets Unix-like developer machines.
    fcntl = None

from .envelope import header_value, parse_envelope, validate_required
from .mailbox import iter_records
from .memory import (
    MEMORY_EXCLUDED_EVENT_TYPES,
    MEMORY_EXCLUDED_HEADER_NAMES,
    index_memory_document,
    index_session_summaries,
    memory_schema_sql,
)
from .store import RootPaths, discover_mailboxes, paths_for, require_root

SQLITE_BUSY_TIMEOUT_MS = 5000
RACY_WATERMARK_WINDOW_NS = 2_000_000_000
_SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
_SQLITE_BUSY = getattr(sqlite3, "SQLITE_BUSY", 5)
_SQLITE_LOCKED = getattr(sqlite3, "SQLITE_LOCKED", 6)

MAILBOX_WATERMARKS_DDL = """
create table if not exists mailbox_watermarks (
  mailbox_path text not null,
  state text not null,
  mtime_ns integer not null,
  ctime_ns integer not null,
  scanned_at_ns integer not null,
  primary key (mailbox_path, state)
)
"""

ROWID_INDEXES: tuple[tuple[str, str], ...] = (
    (
        "headers_message_idx",
        "create index if not exists headers_message_idx on headers(message_rowid)",
    ),
    (
        "headers_lower_name_value_idx",
        "create index if not exists headers_lower_name_value_idx on headers(lower(name), value)",
    ),
    (
        "message_artifacts_message_idx",
        "create index if not exists message_artifacts_message_idx on message_artifacts(message_rowid)",
    ),
    (
        "memory_documents_message_idx",
        "create index if not exists memory_documents_message_idx on memory_documents(message_rowid)",
    ),
    (
        "memory_passages_message_idx",
        "create index if not exists memory_passages_message_idx on memory_passages(message_rowid)",
    ),
)

SCHEMA = """
pragma foreign_keys = on;
create table if not exists metadata (key text primary key, value text not null);
create table if not exists messages (
  id integer primary key,
  message_id text,
  mailbox_kind text not null,
  mailbox_path text not null,
  file_path text not null unique,
  state text not null,
  event_type text,
  subject text,
  from_actor text,
  to_actor text,
  session_id text,
  task_id text,
  parent_message_id text,
  date_header text,
  date_utc text,
  created_ns integer,
  git_head text,
  workspace text,
  tool text,
  tool_exit_code integer,
  body_sha256 text,
  body_text text,
  indexed_at text not null,
  malformed integer not null default 0,
  errors text not null default '[]'
);
create index if not exists messages_message_id_idx on messages(message_id);
create index if not exists messages_session_idx on messages(session_id);
create index if not exists messages_event_type_idx on messages(event_type);
create index if not exists messages_task_idx on messages(task_id);
create table if not exists headers (
  message_rowid integer not null references messages(id) on delete cascade,
  name text not null,
  value text not null
);
create index if not exists headers_message_idx on headers(message_rowid);
create index if not exists headers_lower_name_value_idx on headers(lower(name), value);
create table if not exists artifacts (
  sha256 text primary key,
  path text not null,
  bytes integer,
  mime_type text,
  created_at text not null
);
create table if not exists message_artifacts (
  message_rowid integer not null references messages(id) on delete cascade,
  sha256 text not null
);
create index if not exists message_artifacts_message_idx on message_artifacts(message_rowid);
"""


@dataclass
class IndexResult:
    indexed: int = 0
    malformed: int = 0
    duplicates: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class _MailboxStateDir:
    kind: str
    mailbox: Path
    mailbox_path: str
    state: str
    mtime_ns: int
    ctime_ns: int


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _ensure_rowid_indexes(conn: sqlite3.Connection) -> None:
    conn.execute(MAILBOX_WATERMARKS_DDL)
    existing = {
        row[0]
        for row in conn.execute("select name from sqlite_master where type = 'index'")
    }
    for name, ddl in ROWID_INDEXES:
        if name not in existing:
            conn.execute(ddl)


def initialize_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.executescript(memory_schema_sql())
    _ensure_rowid_indexes(conn)
    conn.execute("insert or replace into metadata(key, value) values('schema_version', '3')")
    conn.execute("insert or replace into metadata(key, value) values('vector_memory', 'yes')")
    conn.execute("insert or replace into metadata(key, value) values('hybrid_passages', 'yes')")
    conn.execute("insert or replace into metadata(key, value) values('memory_backend', 'local-hybrid')")
    conn.execute("insert or replace into metadata(key, value) values('semantic_embeddings', 'optional')")
    try:
        conn.execute(
            "create virtual table if not exists message_fts using fts5(message_id, subject, body_text)"
        )
        conn.execute("insert or replace into metadata(key, value) values('fts5', 'yes')")
    except sqlite3.DatabaseError:
        conn.execute("insert or replace into metadata(key, value) values('fts5', 'no')")


def connect_index_path(
    index_path: str | Path,
    *,
    enable_wal: bool = True,
) -> sqlite3.Connection:
    conn = sqlite3.connect(index_path, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute(f"pragma busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        if enable_wal:
            conn.execute("pragma journal_mode = WAL")
            conn.execute("pragma synchronous = NORMAL")
        conn.execute("pragma foreign_keys = on")
        return conn
    except Exception:
        conn.close()
        raise


def connect_index(root: str | Path) -> sqlite3.Connection:
    paths = require_root(root)
    return connect_index_path(paths.index_path, enable_wal=True)


@contextmanager
def index_rebuild_lock(indexes: Path):
    indexes.mkdir(parents=True, exist_ok=True)
    lock_path = indexes / ".agentdir-index.lock"
    with lock_path.open("a+", encoding="utf-8") as lock:
        if fcntl is not None:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def rebuild_index(root: str | Path) -> IndexResult:
    paths = require_root(root)
    with index_rebuild_lock(paths.indexes):
        return _rebuild_index_locked(paths)


def update_index(root: str | Path) -> IndexResult:
    """Incrementally index added and removed envelope files.

    Diffs mailbox contents against indexed file paths, so it only parses new
    envelopes and drops rows for deleted ones. It does not detect in-place
    edits to existing envelopes; flows that mutate stored envelopes (secret
    redaction) must run a full rebuild_index() instead. Falls back to a full
    rebuild when the index is missing or has an unexpected schema.
    """
    paths = require_root(root)
    with index_rebuild_lock(paths.indexes):
        if not paths.index_path.exists() or not _index_schema_current(paths.index_path):
            return _rebuild_index_locked(paths)
        try:
            with closing(connect_index(paths.root)) as conn:
                _ensure_rowid_indexes(conn)
                result = _update_into(conn, paths.root)
                conn.commit()
                return result
        except sqlite3.DatabaseError as exc:
            if _is_rebuildable_index_error(exc):
                return _rebuild_index_locked(paths)
            raise


def _is_lock_error(exc: sqlite3.DatabaseError) -> bool:
    message = str(exc).lower()
    return "locked" in message or "busy" in message


def _is_rebuildable_index_error(exc: sqlite3.DatabaseError) -> bool:
    if _is_lock_error(exc):
        return False
    message = str(exc).lower()
    return any(
        marker in message
        for marker in (
            "malformed",
            "no such table",
            "no such column",
            "not a database",
            "corrupt",
        )
    )


def _index_schema_current(index_path: Path) -> bool:
    if not index_path.is_file() or index_path.stat().st_size == 0:
        return False
    try:
        with closing(connect_index_path(index_path, enable_wal=False)) as conn:
            row = conn.execute("select value from metadata where key = 'schema_version'").fetchone()
    except sqlite3.DatabaseError as exc:
        if _is_lock_error(exc):
            raise
        return False
    return bool(row) and row[0] == "3"


def _sqlite_sidecar_paths(db_path: Path) -> tuple[Path, ...]:
    return tuple(db_path.with_name(f"{db_path.name}{suffix}") for suffix in _SQLITE_SIDECAR_SUFFIXES)


def _unlink_sqlite_sidecars(db_path: Path) -> None:
    for sidecar in _sqlite_sidecar_paths(db_path):
        try:
            sidecar.unlink()
        except FileNotFoundError:
            pass


def _backup_database(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    deadline = time.monotonic() + (SQLITE_BUSY_TIMEOUT_MS / 1000.0)

    def _progress(status: int, _remaining: int, _total: int) -> None:
        if status in (_SQLITE_BUSY, _SQLITE_LOCKED) and time.monotonic() >= deadline:
            raise sqlite3.OperationalError("database is locked")

    source.backup(target, progress=_progress, sleep=0.05)


def _discover_mailbox_dirs(root: Path) -> dict[tuple[str, str], _MailboxStateDir]:
    discovered: dict[tuple[str, str], _MailboxStateDir] = {}
    for kind, mailbox in discover_mailboxes(root):
        rel_mailbox = str(mailbox.relative_to(root))
        for state in ("new", "cur"):
            state_dir = mailbox / state
            try:
                st = state_dir.stat()
            except OSError:
                continue
            discovered[(rel_mailbox, state)] = _MailboxStateDir(
                kind=kind,
                mailbox=mailbox,
                mailbox_path=rel_mailbox,
                state=state,
                mtime_ns=st.st_mtime_ns,
                ctime_ns=st.st_ctime_ns,
            )
    return discovered


def _watermark_is_fresh(
    stored: tuple[int, int, int] | None,
    *,
    mtime_ns: int,
    ctime_ns: int,
    now_ns: int,
) -> bool:
    if stored is None:
        return False
    wm_mtime_ns, wm_ctime_ns, wm_scanned_at_ns = stored
    if wm_mtime_ns != mtime_ns or wm_ctime_ns != ctime_ns:
        return False
    if now_ns - mtime_ns < RACY_WATERMARK_WINDOW_NS:
        return False
    if wm_scanned_at_ns - wm_mtime_ns < RACY_WATERMARK_WINDOW_NS:
        return False
    return True


def _update_into(conn: sqlite3.Connection, root: str | Path) -> IndexResult:
    _ensure_rowid_indexes(conn)
    paths = paths_for(root)
    scan_start_ns = time.time_ns()

    stored_watermarks: dict[tuple[str, str], tuple[int, int, int]] = {
        (row["mailbox_path"], row["state"]): (
            int(row["mtime_ns"]),
            int(row["ctime_ns"]),
            int(row["scanned_at_ns"]),
        )
        for row in conn.execute(
            "select mailbox_path, state, mtime_ns, ctime_ns, scanned_at_ns from mailbox_watermarks"
        )
    }

    discovered_dirs = _discover_mailbox_dirs(paths.root)
    dirs_to_scan: dict[tuple[str, str], _MailboxStateDir] = {
        key: entry
        for key, entry in discovered_dirs.items()
        if not _watermark_is_fresh(
            stored_watermarks.get(key),
            mtime_ns=entry.mtime_ns,
            ctime_ns=entry.ctime_ns,
            now_ns=scan_start_ns,
        )
    }
    removed_watermark_keys = set(stored_watermarks.keys()) - set(discovered_dirs.keys())

    message_dirs = {
        (row["mailbox_path"], row["state"])
        for row in conn.execute("select distinct mailbox_path, state from messages")
    }
    deleted_dirs = message_dirs - set(discovered_dirs.keys())

    result = IndexResult()
    affected_sessions: set[str] = set()

    # Forward-clean telemetry that an older AgentDir version may have indexed
    # before it knew these events were intentionally excluded from memory.
    predicates: list[str] = []
    excluded_params: list[str] = []
    if MEMORY_EXCLUDED_EVENT_TYPES:
        event_marks = ",".join("?" for _ in MEMORY_EXCLUDED_EVENT_TYPES)
        predicates.append(f"m.event_type in ({event_marks})")
        excluded_params.extend(sorted(MEMORY_EXCLUDED_EVENT_TYPES))
    if MEMORY_EXCLUDED_HEADER_NAMES:
        header_marks = ",".join("?" for _ in MEMORY_EXCLUDED_HEADER_NAMES)
        predicates.append(
            f"exists (select 1 from headers h where h.message_rowid = m.id and lower(h.name) in ({header_marks}))"
        )
        excluded_params.extend(sorted(MEMORY_EXCLUDED_HEADER_NAMES))
    if predicates:
        excluded_rows = conn.execute(
            f"""
            select distinct m.id, m.session_id
            from messages m
            join memory_documents md on md.message_rowid = m.id
            where {' or '.join(predicates)}
            """,
            excluded_params,
        ).fetchall()
        excluded_ids = [row["id"] for row in excluded_rows]
        if excluded_ids:
            for start in range(0, len(excluded_ids), 500):
                chunk = excluded_ids[start : start + 500]
                id_marks = ",".join("?" for _ in chunk)
                conn.execute(
                    f"""
                    delete from memory_documents
                    where message_rowid in ({id_marks})
                    """,
                    chunk,
                )
            affected_sessions.update(
                row["session_id"] for row in excluded_rows if row["session_id"]
            )

    existing_by_dir: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    if dirs_to_scan or deleted_dirs:
        for row in conn.execute("select id, file_path, mailbox_path, state from messages"):
            existing_by_dir[(row["mailbox_path"], row["state"])][row["file_path"]] = row["id"]

    removed_ids: list[int] = []
    for deleted_key in deleted_dirs:
        removed_ids.extend(existing_by_dir[deleted_key].values())

    to_insert: dict[str, tuple[str, Path, str, Path]] = {}
    if dirs_to_scan:
        states_by_mailbox: dict[str, tuple[str, Path, list[str]]] = {}
        for (rel_mailbox, state), entry in dirs_to_scan.items():
            if rel_mailbox not in states_by_mailbox:
                states_by_mailbox[rel_mailbox] = (entry.kind, entry.mailbox, [])
            states_by_mailbox[rel_mailbox][2].append(state)

        for rel_mailbox, (kind, mailbox, states) in states_by_mailbox.items():
            on_disk_by_state: dict[str, dict[str, Path]] = {state: {} for state in states}
            for record in iter_records(mailbox, states=tuple(states)):
                relative = str(record.path.relative_to(paths.root))
                on_disk_by_state[record.state][relative] = record.path

            for state in states:
                existing_for_dir = existing_by_dir[(rel_mailbox, state)]
                on_disk_for_dir = on_disk_by_state[state]
                for file_path in existing_for_dir.keys() - on_disk_for_dir.keys():
                    removed_ids.append(existing_for_dir[file_path])
                for file_path in on_disk_for_dir.keys() - existing_for_dir.keys():
                    to_insert[file_path] = (kind, mailbox, state, on_disk_for_dir[file_path])

    for start in range(0, len(removed_ids), 500):
        chunk = removed_ids[start : start + 500]
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(f"select session_id from messages where id in ({marks})", chunk):
            if row["session_id"]:
                affected_sessions.add(row["session_id"])
        try:
            conn.execute(f"delete from message_fts where rowid in ({marks})", chunk)
        except sqlite3.DatabaseError:
            pass
        conn.execute(f"delete from messages where id in ({marks})", chunk)

    for relative in sorted(to_insert.keys()):
        kind, mailbox, state, path = to_insert[relative]
        rowid, _message_id, malformed = _insert_record(
            conn=conn,
            root=paths.root,
            kind=kind,
            mailbox=mailbox,
            state=state,
            path=path,
        )
        result.indexed += 1
        if malformed:
            result.malformed += 1
        row = conn.execute("select session_id from messages where id = ?", (rowid,)).fetchone()
        if row and row["session_id"]:
            affected_sessions.add(row["session_id"])

    if removed_watermark_keys:
        conn.executemany(
            "delete from mailbox_watermarks where mailbox_path = ? and state = ?",
            sorted(removed_watermark_keys),
        )
    if dirs_to_scan:
        conn.executemany(
            """
            insert or replace into mailbox_watermarks(
              mailbox_path, state, mtime_ns, ctime_ns, scanned_at_ns
            ) values (?, ?, ?, ?, ?)
            """,
            [
                (
                    entry.mailbox_path,
                    entry.state,
                    entry.mtime_ns,
                    entry.ctime_ns,
                    scan_start_ns,
                )
                for entry in dirs_to_scan.values()
            ],
        )

    if affected_sessions:
        index_session_summaries(conn, only_sessions=affected_sessions)
        conn.execute(
            """
            delete from memory_documents
            where source_kind = 'session_summary'
              and session_id is not null
              and session_id not in (
                select distinct session_id from messages where session_id is not null
              )
            """
        )

    duplicate_rows = conn.execute(
        """
        select message_id, group_concat(file_path, char(10)) as files
        from messages
        where message_id is not null
        group by message_id
        having count(*) > 1
        """
    ).fetchall()
    result.duplicates = {row["message_id"]: row["files"].split("\n") for row in duplicate_rows}
    return result


def _rebuild_index_locked(paths: RootPaths) -> IndexResult:
    # Caller must hold index_rebuild_lock.
    temp_path = paths.index_path.with_name(
        f"{paths.index_path.name}.{os.getpid()}.{time.time_ns()}.tmp"
    )
    replaced = False
    backed_up = False
    try:
        with closing(connect_index_path(temp_path, enable_wal=False)) as conn:
            initialize_schema(conn)
            result = _index_into(conn, paths.root)
            conn.commit()
            _carry_forward_semantic_embeddings(conn, paths.index_path)
            if paths.index_path.is_file() and paths.index_path.stat().st_size > 0:
                try:
                    with closing(connect_index(paths.root)) as live_conn:
                        check = live_conn.execute("pragma quick_check(1)").fetchone()
                        if check is not None and check[0] == "ok":
                            _backup_database(conn, live_conn)
                            backed_up = True
                except sqlite3.DatabaseError as exc:
                    if _is_lock_error(exc):
                        raise
                    # Corrupt or unreadable live DB: fall through to sidecar cleanup + replace.
        if not backed_up:
            _unlink_sqlite_sidecars(paths.index_path)
            os.replace(temp_path, paths.index_path)
            replaced = True
            _unlink_sqlite_sidecars(paths.index_path)
            with closing(connect_index(paths.root)):
                pass
        return result
    finally:
        if not replaced and temp_path.exists():
            temp_path.unlink()
        _unlink_sqlite_sidecars(temp_path)


def _carry_forward_semantic_embeddings(conn: sqlite3.Connection, previous_index: Path) -> None:
    # Rebuilds start from an empty temp database, which would discard the
    # semantic embedding cache and force a full re-embed on the next semantic
    # query. Embeddings are content-addressed by (source_id, model,
    # text_sha256), so rows whose document text is unchanged stay valid; the
    # join drops rows for documents that no longer exist.
    if not previous_index.is_file() or previous_index.stat().st_size == 0:
        return
    try:
        conn.execute("attach database ? as previous", (str(previous_index),))
    except sqlite3.DatabaseError:
        return
    try:
        conn.execute(
            """
            insert or replace into semantic_embeddings(
              source_id, model, text_sha256, dimensions, vector_json, indexed_at
            )
            select prev.source_id, prev.model, prev.text_sha256,
                   prev.dimensions, prev.vector_json, prev.indexed_at
            from previous.semantic_embeddings prev
            join memory_documents md
              on md.source_id = prev.source_id and md.text_sha256 = prev.text_sha256
            """
        )
        conn.commit()
    except sqlite3.DatabaseError:
        conn.rollback()
    finally:
        conn.execute("detach database previous")


def _index_into(conn: sqlite3.Connection, root: str | Path) -> IndexResult:
    _ensure_rowid_indexes(conn)
    conn.execute("delete from mailbox_watermarks")
    conn.execute("delete from memory_terms")
    conn.execute("delete from memory_passages")
    conn.execute("delete from memory_documents")
    conn.execute("delete from message_artifacts")
    conn.execute("delete from headers")
    conn.execute("delete from messages")
    try:
        conn.execute("delete from message_fts")
    except sqlite3.DatabaseError:
        pass

    paths = paths_for(root)
    scan_start_ns = time.time_ns()
    result = IndexResult()
    seen: dict[str, list[str]] = defaultdict(list)
    watermarks: list[tuple[str, str, int, int, int]] = []
    for kind, mailbox in discover_mailboxes(paths.root):
        rel_mailbox = str(mailbox.relative_to(paths.root))
        for state in ("new", "cur"):
            state_dir = mailbox / state
            try:
                st = state_dir.stat()
            except OSError:
                continue
            watermarks.append((rel_mailbox, state, st.st_mtime_ns, st.st_ctime_ns, scan_start_ns))
        for record in iter_records(mailbox):
            rowid, message_id, malformed = _insert_record(
                conn=conn,
                root=paths.root,
                kind=kind,
                mailbox=record.mailbox,
                state=record.state,
                path=record.path,
            )
            result.indexed += 1
            if malformed:
                result.malformed += 1
            if message_id:
                seen[message_id].append(str(record.path.relative_to(paths.root)))

    if watermarks:
        conn.executemany(
            """
            insert or replace into mailbox_watermarks(
              mailbox_path, state, mtime_ns, ctime_ns, scanned_at_ns
            ) values (?, ?, ?, ?, ?)
            """,
            watermarks,
        )

    index_session_summaries(conn)
    result.duplicates = {mid: files for mid, files in seen.items() if len(files) > 1}
    return result


def _insert_record(
    *,
    conn: sqlite3.Connection,
    root: Path,
    kind: str,
    mailbox: Path,
    state: str,
    path: Path,
) -> tuple[int, str | None, bool]:
    relative_mailbox = str(mailbox.relative_to(root))
    relative_file = str(path.relative_to(root))
    errors: list[str] = []
    parsed = None
    try:
        parsed = parse_envelope(path)
        errors.extend(validate_required(parsed))
        msg = parsed.message
        body_text = parsed.body_text
        body_sha = parsed.body_sha256
    except Exception as exc:
        msg = None
        body_text = ""
        body_sha = None
        errors.append(f"parse error: {exc}")

    get = parsed.header if parsed is not None else lambda _name: None
    malformed = bool(errors)
    message_id = get("Message-ID")
    event_type = get("X-AgentDir-Event-Type")
    subject = get("Subject")
    from_actor = get("From")
    to_actor = get("To")
    session_id = get("X-AgentDir-Session")
    task_id = get("X-AgentDir-Task")
    date_header = get("Date")
    date_utc = _date_to_utc_iso(date_header)
    git_head = get("X-AgentDir-Git-Head")
    workspace = get("X-AgentDir-Workspace")
    tool = get("X-AgentDir-Tool")
    tool_exit_code = _int_or_none(get("X-AgentDir-Tool-Exit-Code"))
    indexed_at = now_iso()
    cursor = conn.execute(
        """
        insert into messages(
          message_id, mailbox_kind, mailbox_path, file_path, state, event_type,
          subject, from_actor, to_actor, session_id, task_id, parent_message_id,
          date_header, date_utc, created_ns, git_head, workspace, tool,
          tool_exit_code, body_sha256, body_text, indexed_at,
          malformed, errors
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            message_id,
            kind,
            relative_mailbox,
            relative_file,
            state,
            event_type,
            subject,
            from_actor,
            to_actor,
            session_id,
            task_id,
            get("In-Reply-To"),
            date_header,
            date_utc,
            _int_or_none(get("X-AgentDir-Created-Ns")),
            git_head,
            workspace,
            tool,
            tool_exit_code,
            body_sha,
            body_text,
            indexed_at,
            1 if malformed else 0,
            json.dumps(errors),
        ),
    )
    rowid = int(cursor.lastrowid)
    if msg is not None and parsed is not None:
        for name, value in msg.items():
            conn.execute(
                "insert into headers(message_rowid, name, value) values (?, ?, ?)",
                (rowid, name, header_value(value)),
            )
        for sha in parsed.headers("X-AgentDir-Blob-SHA256"):
            conn.execute(
                "insert into message_artifacts(message_rowid, sha256) values (?, ?)",
                (rowid, sha),
            )
    try:
        conn.execute(
            "insert into message_fts(rowid, message_id, subject, body_text) values (?, ?, ?, ?)",
            (rowid, message_id, subject, body_text),
        )
    except sqlite3.DatabaseError:
        pass
    memory_excluded_by_header = bool(
        parsed is not None
        and any(parsed.headers(name) for name in MEMORY_EXCLUDED_HEADER_NAMES)
    )
    if event_type not in MEMORY_EXCLUDED_EVENT_TYPES and not memory_excluded_by_header:
        index_memory_document(
            conn,
            message_rowid=rowid,
            message_id=message_id,
            session_id=session_id,
            event_type=event_type,
            subject=subject,
            from_actor=from_actor,
            to_actor=to_actor,
            task_id=task_id,
            tool=tool,
            tool_exit_code=tool_exit_code,
            workspace=workspace,
            git_head=git_head,
            date_header=date_header,
            date_utc=date_utc,
            file_path=relative_file,
            body_text=body_text,
            indexed_at=indexed_at,
        )
    return rowid, message_id, malformed


def _int_or_none(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _date_to_utc_iso(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()
