import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from .config import DB_PATH, FILES_DIR, STORAGE_DIR

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS firms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clients (
    id TEXT PRIMARY KEY,
    firm_id TEXT NOT NULL REFERENCES firms(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS matters (
    id TEXT PRIMARY KEY,
    firm_id TEXT NOT NULL REFERENCES firms(id) ON DELETE CASCADE,
    client_id TEXT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    encrypted_dek TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    firm_id TEXT NOT NULL REFERENCES firms(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    global_role TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS matter_memberships (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('partner', 'editor', 'invited_reviewer')),
    added_at TEXT NOT NULL,
    PRIMARY KEY (user_id, matter_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS invitations (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    firm_id TEXT NOT NULL REFERENCES firms(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('partner', 'editor', 'invited_reviewer')),
    token_hash TEXT NOT NULL UNIQUE,
    invited_by TEXT NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL,
    used_at TEXT,
    accepted_by TEXT REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    parent_folder_id TEXT REFERENCES folders(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL CHECK(doc_type IN ('editable', 'source_file')),
    mime_type TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    logical_source_id TEXT,
    source_revision INTEGER NOT NULL DEFAULT 1,
    replaces_document_id TEXT REFERENCES documents(id),
    is_archived INTEGER NOT NULL DEFAULT 0,
    file_sha256 TEXT,
    encrypted_file_path TEXT,
    file_size INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS branches (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    base_revision_id TEXT,
    head_revision_id TEXT,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    is_merged INTEGER NOT NULL DEFAULT 0,
    UNIQUE(document_id, name)
);

CREATE TABLE IF NOT EXISTS document_revisions (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    revision_number INTEGER NOT NULL,
    parent_revision_id TEXT REFERENCES document_revisions(id),
    second_parent_revision_id TEXT REFERENCES document_revisions(id),
    content_json TEXT NOT NULL,
    content_text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    change_note TEXT NOT NULL,
    author_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applied_operations (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    client_op_id TEXT NOT NULL,
    resulting_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE(document_id, branch_id, client_op_id)
);

CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    block_id TEXT NOT NULL,
    quote_snapshot TEXT NOT NULL,
    body TEXT NOT NULL,
    author_id TEXT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL CHECK(status IN ('OPEN', 'RESOLVED')) DEFAULT 'OPEN',
    anchor_status TEXT NOT NULL CHECK(anchor_status IN ('VALID', 'MOVED', 'UNRESOLVED')) DEFAULT 'VALID',
    resolved_by TEXT REFERENCES users(id),
    resolved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_table_entries (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    field_key TEXT NOT NULL CHECK(field_key IN ('effective_date', 'liability_cap', 'notice_period')),
    field_label TEXT NOT NULL,
    extracted_values_json TEXT NOT NULL,
    review_status TEXT NOT NULL,
    lawyer_correction TEXT,
    correction_by TEXT REFERENCES users(id),
    correction_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(matter_id, field_key)
);

CREATE TABLE IF NOT EXISTS review_requests (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    source_branch_id TEXT NOT NULL REFERENCES branches(id),
    target_branch_id TEXT NOT NULL REFERENCES branches(id),
    source_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    target_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    lca_revision_id TEXT REFERENCES document_revisions(id),
    status TEXT NOT NULL CHECK(status IN ('DRAFT', 'IN_REVIEW', 'CHANGES_REQUESTED', 'APPROVED', 'MERGED')),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    requested_by TEXT NOT NULL REFERENCES users(id),
    resolutions_json TEXT NOT NULL DEFAULT '{}',
    preview_blocks_json TEXT NOT NULL DEFAULT '[]',
    preview_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    review_request_id TEXT NOT NULL REFERENCES review_requests(id) ON DELETE CASCADE,
    approver_id TEXT NOT NULL REFERENCES users(id),
    source_revision_id TEXT NOT NULL,
    target_revision_id TEXT NOT NULL,
    preview_hash TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('APPROVED', 'CHANGES_REQUESTED')),
    note TEXT NOT NULL,
    is_valid INTEGER NOT NULL DEFAULT 1,
    invalidated_reason TEXT,
    consumed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS merge_records (
    id TEXT PRIMARY KEY,
    review_request_id TEXT NOT NULL REFERENCES review_requests(id),
    approval_id TEXT NOT NULL REFERENCES approvals(id),
    document_id TEXT NOT NULL REFERENCES documents(id),
    source_branch_id TEXT NOT NULL REFERENCES branches(id),
    target_branch_id TEXT NOT NULL REFERENCES branches(id),
    source_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    target_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    lca_revision_id TEXT REFERENCES document_revisions(id),
    merged_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    merged_by TEXT NOT NULL REFERENCES users(id),
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_contexts (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source_document_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
    source_label TEXT NOT NULL,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_requests (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    input_revision_id TEXT NOT NULL REFERENCES document_revisions(id),
    block_id TEXT NOT NULL,
    selected_text TEXT NOT NULL,
    instruction TEXT NOT NULL,
    context_snapshot_json TEXT NOT NULL,
    provider_mode TEXT NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1,
    active_attempt_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('QUEUED', 'RUNNING', 'WAITING_FOR_REVIEW', 'COMPLETED', 'FAILED', 'CANCELLED')),
    progress INTEGER NOT NULL DEFAULT 0,
    proposed_text TEXT,
    error_message TEXT,
    feedback TEXT,
    applied_revision_id TEXT REFERENCES document_revisions(id),
    undo_revision_id TEXT REFERENCES document_revisions(id),
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    firm_id TEXT,
    matter_id TEXT,
    user_id TEXT,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS share_links (
    id TEXT PRIMARY KEY,
    matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    revision_id TEXT NOT NULL REFERENCES document_revisions(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT 'Client Review Copy',
    token_hash TEXT NOT NULL UNIQUE,
    created_by TEXT NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL
);
"""


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection, immediate: bool = False) -> Generator[sqlite3.Connection, None, None]:
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def init_db(db_path: Path = DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
    finally:
        conn.close()
