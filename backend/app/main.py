import base64
import hashlib
import json
import mimetypes
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from .ai_service import check_context_staleness, generate_demo_rewrite
from .config import ALLOWED_EXTENSIONS, CORS_ORIGINS, FILES_DIR, FIREBASE_PROJECT_ID, MAX_UPLOAD_BYTES
from .database import get_connection, init_db, transaction
from .docx_service import (
    block_text,
    blocks_to_plain_text,
    compute_review_table_for_matter,
    export_docx_bytes,
    extract_pdf_text,
    import_docx_bytes,
)
from .merge_engine import (
    canonical_blocks_hash,
    compute_three_way_merge,
    find_lca_revision,
    invalidate_stale_approvals,
)
from .realtime import ws_manager
from .security import (
    ROLE_PERMISSIONS,
    authenticate_token,
    create_session,
    decrypt_matter_bytes,
    encrypt_matter_bytes,
    get_current_user,
    get_db,
    hash_token,
    log_audit,
    now_iso,
    require_document_access,
    require_matter_access,
    verify_password,
)

app = FastAPI(title="Vaidh Legal Workspace API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=r"https://.*\.(vercel\.app|onrender\.com|up\.railway\.app)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    conn = get_connection()
    try:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        conn.close()
    if user_count == 0:
        from .seed import reset_and_seed
        reset_and_seed()


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    email: str
    password: str


class FirebaseGoogleLoginRequest(BaseModel):
    id_token: str


class RoleChangeRequest(BaseModel):
    user_id: str
    role: str


class InviteCreateRequest(BaseModel):
    email: str
    role: str = "invited_reviewer"
    expires_in_hours: int = 24


class InviteAcceptRequest(BaseModel):
    token: str


class FolderCreateRequest(BaseModel):
    name: str
    parent_folder_id: Optional[str] = None


class DocumentPatchRequest(BaseModel):
    title: Optional[str] = None
    folder_id: Optional[str] = None


class EditBlockRequest(BaseModel):
    client_op_id: str
    base_revision_id: str
    blocks: list[dict[str, Any]]
    edited_block_ids: list[str] = []
    change_note: str = "Live edit"
    force_overwrite: bool = False


class SaveVersionRequest(BaseModel):
    change_note: str


class RestoreRevisionRequest(BaseModel):
    target_revision_id: str
    change_note: Optional[str] = None


class CreateBranchRequest(BaseModel):
    name: str
    base_revision_id: str


class CommentCreateRequest(BaseModel):
    branch_id: str
    revision_id: str
    block_id: str
    quote_snapshot: str
    body: str


class CommentPatchRequest(BaseModel):
    status: str  # OPEN | RESOLVED


class CorrectionRequest(BaseModel):
    correction: str


class ReviewCreateRequest(BaseModel):
    source_branch_id: str
    target_branch_id: str
    title: str
    description: str = ""


class ReviewResolveRequest(BaseModel):
    resolutions: dict[str, dict[str, Any]]


class ReviewApproveRequest(BaseModel):
    decision: str = "APPROVED"  # APPROVED | CHANGES_REQUESTED
    note: str = ""


class ReviewMergeRequest(BaseModel):
    idempotency_key: str
    simulate_crash: bool = False


class ContextCreateRequest(BaseModel):
    title: str
    content: str
    source_document_id: Optional[str] = None
    source_label: str = "Manual instruction"


class ContextPatchRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None


class AIRequestCreate(BaseModel):
    document_id: str
    branch_id: str
    block_id: str
    selected_text: str
    instruction: str
    context_ids: list[str] = []
    provider_mode: str = "demo"


class AIDeliverRequest(BaseModel):
    attempt_id: Optional[str] = None
    simulate_error: Optional[str] = None
    proposed_text_override: Optional[str] = None


class AIFeedbackRequest(BaseModel):
    feedback: str


class ShareLinkCreateRequest(BaseModel):
    revision_id: str
    label: str = "Client Review Copy"
    expires_in_hours: int = 48


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sync_comments_for_revision(
    conn: sqlite3.Connection,
    document_id: str,
    branch_id: str,
    new_blocks: list[dict[str, Any]],
) -> None:
    """
    Preserves comment locations across edits/moves via block_id.
    If a block_id was deleted, marks its comments UNRESOLVED without attaching to unrelated text.
    """
    block_ids = {b["id"] for b in new_blocks}
    comments = conn.execute(
        "SELECT id, block_id, anchor_status FROM comments WHERE document_id = ? AND branch_id = ?",
        (document_id, branch_id),
    ).fetchall()
    ts = now_iso()
    for c in comments:
        if c["block_id"] in block_ids:
            if c["anchor_status"] == "UNRESOLVED":
                conn.execute(
                    "UPDATE comments SET anchor_status = 'VALID', updated_at = ? WHERE id = ?",
                    (ts, c["id"]),
                )
        else:
            if c["anchor_status"] != "UNRESOLVED":
                conn.execute(
                    "UPDATE comments SET anchor_status = 'UNRESOLVED', updated_at = ? WHERE id = ?",
                    (ts, c["id"]),
                )


def _load_matter_list(conn: sqlite3.Connection, user: dict[str, Any]) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT m.id, m.firm_id, m.client_id, m.name, m.created_at,
               c.name AS client_name, f.name AS firm_name, mm.role AS my_role
        FROM matters m
        JOIN clients c ON c.id = m.client_id
        JOIN firms f ON f.id = m.firm_id
        JOIN matter_memberships mm ON mm.matter_id = m.id AND mm.user_id = ?
        WHERE m.firm_id = ?
        ORDER BY m.created_at ASC
        """,
        (user["id"], user["firm_id"]),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Auth Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/test-accounts")
def list_test_accounts(conn: sqlite3.Connection = Depends(get_db)) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT u.id, u.name, u.email, u.global_role, f.name AS firm_name
        FROM users u
        JOIN firms f ON f.id = u.firm_id
        ORDER BY f.id, u.id
        """
    ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/auth/login")
def login(payload: LoginRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    user = conn.execute(
        """
        SELECT u.*, f.name AS firm_name
        FROM users u
        JOIN firms f ON f.id = u.firm_id
        WHERE lower(u.email) = lower(?)
        """,
        (payload.email.strip(),),
    ).fetchone()
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    with transaction(conn):
        token = create_session(conn, user["id"])
        log_audit(conn, action="USER_LOGIN", user_id=user["id"], firm_id=user["firm_id"])

    user_dict = {
        "id": user["id"],
        "firm_id": user["firm_id"],
        "firm_name": user["firm_name"],
        "name": user["name"],
        "email": user["email"],
        "global_role": user["global_role"],
    }
    return {
        "token": token,
        "user": user_dict,
        "matters": _load_matter_list(conn, user_dict),
    }


def _verify_firebase_id_token(id_token: str, project_id: str = FIREBASE_PROJECT_ID) -> dict[str, Any]:
    if not project_id:
        raise HTTPException(
            status_code=400,
            detail="FIREBASE_PROJECT_ID is not configured on the backend.",
        )
    parts = id_token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Malformed Firebase ID token.")
    header_b64, payload_b64, sig_b64 = parts

    def b64dec(s: str) -> bytes:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

    header = json.loads(b64dec(header_b64))
    claims = json.loads(b64dec(payload_b64))
    kid = header.get("kid")
    if not kid or header.get("alg") != "RS256":
        raise HTTPException(status_code=401, detail="Unsupported Firebase token header.")

    resp = httpx.get(
        "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com",
        timeout=5.0,
    )
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Unable to fetch Google public keys.")
    certs = resp.json()
    cert_pem = certs.get(kid)
    if not cert_pem:
        raise HTTPException(status_code=401, detail="Unknown Firebase signing key.")

    cert = x509.load_pem_x509_certificate(cert_pem.encode("utf-8"))
    pub_key = cert.public_key()
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    try:
        pub_key.verify(b64dec(sig_b64), signing_input, padding.PKCS1v15(), hashes.SHA256())
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid Firebase token signature.")

    now_ts = int(time.time())
    if claims.get("aud") != project_id:
        raise HTTPException(status_code=401, detail="Firebase token audience mismatch.")
    if claims.get("iss") != f"https://securetoken.google.com/{project_id}":
        raise HTTPException(status_code=401, detail="Firebase token issuer mismatch.")
    if int(claims.get("exp", 0)) <= now_ts:
        raise HTTPException(status_code=401, detail="Firebase token expired.")
    if not claims.get("email"):
        raise HTTPException(status_code=401, detail="Google account email is required.")
    return claims


@app.post("/api/auth/firebase-google")
def firebase_google_login(
    payload: FirebaseGoogleLoginRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    claims = _verify_firebase_id_token(payload.id_token)
    email = claims["email"].strip().lower()
    display_name = (claims.get("name") or email.split("@")[0]).strip()

    user = conn.execute(
        """
        SELECT u.*, f.name AS firm_name
        FROM users u
        JOIN firms f ON f.id = u.firm_id
        WHERE lower(u.email) = lower(?)
        """,
        (email,),
    ).fetchone()

    with transaction(conn):
        if not user:
            # Provision new Google user in FIRM-A with access to A-ACQ-001 (editor)
            uid = f"google-{uuid.uuid4().hex[:8]}"
            ts = now_iso()
            from .security import hash_password
            conn.execute(
                """
                INSERT INTO users (id, firm_id, name, email, password_hash, global_role, created_at)
                VALUES (?, 'FIRM-A', ?, ?, ?, 'editor', ?)
                """,
                (uid, display_name, email, hash_password(secrets.token_hex(16)), ts),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO matter_memberships (user_id, matter_id, role, added_at)
                VALUES (?, 'A-ACQ-001', 'editor', ?)
                """,
                (uid, ts),
            )
            user = conn.execute(
                """
                SELECT u.*, f.name AS firm_name
                FROM users u
                JOIN firms f ON f.id = u.firm_id
                WHERE u.id = ?
                """,
                (uid,),
            ).fetchone()

        token = create_session(conn, user["id"])
        log_audit(conn, action="USER_LOGIN_GOOGLE", user_id=user["id"], firm_id=user["firm_id"])

    user_dict = {
        "id": user["id"],
        "firm_id": user["firm_id"],
        "firm_name": user["firm_name"],
        "name": user["name"],
        "email": user["email"],
        "global_role": user["global_role"],
    }
    return {
        "token": token,
        "user": user_dict,
        "matters": _load_matter_list(conn, user_dict),
    }


@app.post("/api/auth/logout")
def logout(
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    with transaction(conn):
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE id = ?",
            (now_iso(), user["session_id"]),
        )
        log_audit(conn, action="USER_LOGOUT", user_id=user["id"], firm_id=user["firm_id"])
    return {"status": "logged_out"}


@app.get("/api/auth/me")
def me(
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return {
        "user": {
            "id": user["id"],
            "firm_id": user["firm_id"],
            "firm_name": user["firm_name"],
            "name": user["name"],
            "email": user["email"],
            "global_role": user["global_role"],
        },
        "matters": _load_matter_list(conn, user),
    }


# ---------------------------------------------------------------------------
# Task 01: Matters, Members, Invitations, Folders, Documents, Search
# ---------------------------------------------------------------------------


@app.get("/api/matters")
def list_matters(
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return _load_matter_list(conn, user)


@app.get("/api/matters/{matter_id}")
def get_matter_overview(
    matter_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_matter_access(conn, user, matter_id, "read")

    matter = conn.execute(
        """
        SELECT m.id, m.firm_id, m.client_id, m.name, m.created_at,
               c.name AS client_name, f.name AS firm_name
        FROM matters m
        JOIN clients c ON c.id = m.client_id
        JOIN firms f ON f.id = m.firm_id
        WHERE m.id = ?
        """,
        (matter_id,),
    ).fetchone()

    members = conn.execute(
        """
        SELECT u.id, u.name, u.email, mm.role, mm.added_at
        FROM matter_memberships mm
        JOIN users u ON u.id = mm.user_id
        WHERE mm.matter_id = ?
        ORDER BY mm.role, u.name
        """,
        (matter_id,),
    ).fetchall()

    folders = conn.execute(
        "SELECT * FROM folders WHERE matter_id = ? ORDER BY name ASC",
        (matter_id,),
    ).fetchall()

    documents = conn.execute(
        """
        SELECT d.id, d.matter_id, d.folder_id, d.title, d.doc_type, d.mime_type,
               d.original_filename, d.logical_source_id, d.source_revision,
               d.replaces_document_id, d.is_archived, d.file_sha256, d.file_size,
               d.created_by, d.created_at, d.updated_at
        FROM documents d
        WHERE d.matter_id = ?
        ORDER BY d.is_archived ASC, d.created_at ASC
        """,
        (matter_id,),
    ).fetchall()

    branches = conn.execute(
        """
        SELECT b.*, u.name AS created_by_name, d.title AS document_title
        FROM branches b
        JOIN documents d ON d.id = b.document_id
        JOIN users u ON u.id = b.created_by
        WHERE d.matter_id = ?
        ORDER BY b.created_at ASC
        """,
        (matter_id,),
    ).fetchall()

    reviews = conn.execute(
        """
        SELECT rr.*, sb.name AS source_branch_name, tb.name AS target_branch_name,
               d.title AS document_title, u.name AS requested_by_name
        FROM review_requests rr
        JOIN branches sb ON sb.id = rr.source_branch_id
        JOIN branches tb ON tb.id = rr.target_branch_id
        JOIN documents d ON d.id = rr.document_id
        JOIN users u ON u.id = rr.requested_by
        WHERE rr.matter_id = ?
        ORDER BY rr.updated_at DESC
        """,
        (matter_id,),
    ).fetchall()

    invitations = []
    if "invite" in ctx["permissions"]:
        invitations = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, email, role, expires_at, used_at, created_at
                FROM invitations
                WHERE matter_id = ?
                ORDER BY created_at DESC
                """,
                (matter_id,),
            ).fetchall()
        ]

    activity = conn.execute(
        """
        SELECT a.id, a.action, a.user_id, u.name AS user_name, a.target_type, a.target_id,
               a.metadata_json, a.created_at
        FROM audit_logs a
        LEFT JOIN users u ON u.id = a.user_id
        WHERE a.matter_id = ?
        ORDER BY a.created_at DESC
        LIMIT 30
        """,
        (matter_id,),
    ).fetchall()

    return {
        "matter": dict(matter),
        "my_role": ctx["role"],
        "my_permissions": ctx["permissions"],
        "members": [dict(r) for r in members],
        "folders": [dict(r) for r in folders],
        "documents": [dict(r) for r in documents],
        "branches": [dict(r) for r in branches],
        "review_requests": [dict(r) for r in reviews],
        "invitations": invitations,
        "activity": [dict(r) for r in activity],
    }


@app.get("/api/matters/{matter_id}/search")
def search_matter(
    matter_id: str,
    q: str = Query(..., min_length=1),
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    require_matter_access(conn, user, matter_id, "read")
    pattern = f"%{q.strip()}%"
    rows = conn.execute(
        """
        SELECT DISTINCT d.id AS document_id, d.title, d.doc_type, d.is_archived,
               d.source_revision, r.id AS revision_id, r.content_text
        FROM documents d
        LEFT JOIN document_revisions r ON r.document_id = d.id
        WHERE d.matter_id = ?
          AND (d.title LIKE ? OR r.content_text LIKE ?)
        ORDER BY d.is_archived ASC, d.updated_at DESC
        """,
        (matter_id, pattern, pattern),
    ).fetchall()

    seen: set[str] = set()
    results = []
    q_lower = q.strip().lower()
    for r in rows:
        if r["document_id"] in seen:
            continue
        seen.add(r["document_id"])
        txt = r["content_text"] or ""
        idx = txt.lower().find(q_lower)
        snippet = ""
        if idx >= 0:
            start = max(0, idx - 50)
            end = min(len(txt), idx + len(q) + 80)
            snippet = txt[start:end]
        results.append(
            {
                "document_id": r["document_id"],
                "title": r["title"],
                "doc_type": r["doc_type"],
                "is_archived": bool(r["is_archived"]),
                "source_revision": r["source_revision"],
                "snippet": snippet,
            }
        )
    return results


@app.post("/api/matters/{matter_id}/members/role")
def change_member_role(
    matter_id: str,
    payload: RoleChangeRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    require_matter_access(conn, user, matter_id, "manage_members")
    if payload.role not in ROLE_PERMISSIONS:
        raise HTTPException(status_code=400, detail="Invalid role.")
    if payload.user_id == user["id"] and payload.role != "partner":
        raise HTTPException(status_code=400, detail="Cannot demote yourself.")

    with transaction(conn):
        cur = conn.execute(
            "UPDATE matter_memberships SET role = ? WHERE matter_id = ? AND user_id = ?",
            (payload.role, matter_id, payload.user_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Member not found in this case.")
        log_audit(
            conn,
            action="MEMBER_ROLE_CHANGED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="user",
            target_id=payload.user_id,
            metadata={"new_role": payload.role},
        )
    return {"status": "updated", "user_id": payload.user_id, "role": payload.role}


@app.delete("/api/matters/{matter_id}/members/{target_user_id}")
async def remove_member(
    matter_id: str,
    target_user_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    require_matter_access(conn, user, matter_id, "manage_members")
    if target_user_id == user["id"]:
        raise HTTPException(status_code=400, detail="Cannot remove yourself from the case.")

    with transaction(conn):
        cur = conn.execute(
            "DELETE FROM matter_memberships WHERE matter_id = ? AND user_id = ?",
            (matter_id, target_user_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Member not found in this case.")
        log_audit(
            conn,
            action="MEMBER_ACCESS_REMOVED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="user",
            target_id=target_user_id,
        )

    await ws_manager.revoke_user_matter(target_user_id, matter_id)
    return {"status": "removed", "user_id": target_user_id}


@app.post("/api/matters/{matter_id}/invitations")
def create_invitation(
    matter_id: str,
    payload: InviteCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_matter_access(conn, user, matter_id, "invite")
    if payload.role not in ROLE_PERMISSIONS:
        raise HTTPException(status_code=400, detail="Invalid role.")
    raw_token = secrets.token_urlsafe(24)
    inv_id = f"inv-{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=payload.expires_in_hours)

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO invitations
            (id, matter_id, firm_id, email, role, token_hash, invited_by, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                inv_id,
                matter_id,
                ctx["matter"]["firm_id"],
                payload.email.strip().lower(),
                payload.role,
                hash_token(raw_token),
                user["id"],
                expires.isoformat(),
                now.isoformat(),
            ),
        )
        log_audit(
            conn,
            action="INVITATION_CREATED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="invitation",
            target_id=inv_id,
            metadata={"email": payload.email.strip().lower(), "role": payload.role},
        )
    return {
        "id": inv_id,
        "token": raw_token,
        "email": payload.email.strip().lower(),
        "role": payload.role,
        "expires_at": expires.isoformat(),
    }


@app.post("/api/invitations/accept")
def accept_invitation(
    payload: InviteAcceptRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    inv = conn.execute(
        "SELECT * FROM invitations WHERE token_hash = ?",
        (hash_token(payload.token.strip()),),
    ).fetchone()
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    if inv["used_at"] is not None:
        raise HTTPException(status_code=400, detail="Invitation has already been used.")
    if datetime.fromisoformat(inv["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Invitation has expired.")
    if inv["firm_id"] != user["firm_id"]:
        raise HTTPException(status_code=403, detail="Cross-firm invitation acceptance is forbidden.")
    if inv["email"].lower() != user["email"].lower():
        raise HTTPException(status_code=403, detail="This invitation was issued for a different email.")

    ts = now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO matter_memberships (user_id, matter_id, role, added_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, matter_id) DO UPDATE SET role = excluded.role
            """,
            (user["id"], inv["matter_id"], inv["role"], ts),
        )
        conn.execute(
            "UPDATE invitations SET used_at = ?, accepted_by = ? WHERE id = ?",
            (ts, user["id"], inv["id"]),
        )
        log_audit(
            conn,
            action="INVITATION_ACCEPTED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=inv["matter_id"],
            target_type="invitation",
            target_id=inv["id"],
        )
    return {"status": "accepted", "matter_id": inv["matter_id"], "role": inv["role"]}


@app.post("/api/matters/{matter_id}/folders")
def create_folder(
    matter_id: str,
    payload: FolderCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    require_matter_access(conn, user, matter_id, "folder_manage")
    if payload.parent_folder_id:
        parent = conn.execute(
            "SELECT id FROM folders WHERE id = ? AND matter_id = ?",
            (payload.parent_folder_id, matter_id),
        ).fetchone()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found.")

    fid = f"fld-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            "INSERT INTO folders (id, matter_id, parent_folder_id, name, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (fid, matter_id, payload.parent_folder_id, payload.name.strip(), user["id"], ts),
        )
        log_audit(
            conn,
            action="FOLDER_CREATED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="folder",
            target_id=fid,
            metadata={"name": payload.name.strip()},
        )
    return {"id": fid, "matter_id": matter_id, "parent_folder_id": payload.parent_folder_id, "name": payload.name.strip()}


@app.post("/api/matters/{matter_id}/documents/upload")
async def upload_document(
    matter_id: str,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None),
    replaces_document_id: Optional[str] = Form(None),
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_matter_access(conn, user, matter_id, "upload")
    filename = Path(file.filename or "upload.docx").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    raw_bytes = await file.read()
    if len(raw_bytes) == 0:
        raise HTTPException(status_code=400, detail="Empty file is not allowed.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail=f"File exceeds max size ({MAX_UPLOAD_BYTES} bytes).")

    sha = hashlib.sha256(raw_bytes).hexdigest()
    dek = ctx["matter"]["encrypted_dek"]
    doc_id = f"doc-{uuid.uuid4().hex[:10]}"
    enc_filename = f"{doc_id}.enc"
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    (FILES_DIR / enc_filename).write_bytes(encrypt_matter_bytes(dek, raw_bytes))

    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    is_docx = ext == ".docx"
    is_pdf = ext == ".pdf"
    doc_type = "editable" if is_docx or ext in {".txt", ".md"} else "source_file"

    source_rev = 1
    logical_source_id = f"SRC-{uuid.uuid4().hex[:6].upper()}"
    ts = now_iso()

    with transaction(conn):
        if replaces_document_id:
            old_doc = conn.execute(
                "SELECT * FROM documents WHERE id = ? AND matter_id = ?",
                (replaces_document_id, matter_id),
            ).fetchone()
            if not old_doc:
                raise HTTPException(status_code=404, detail="Replaced document not found in this case.")
            source_rev = old_doc["source_revision"] + 1
            logical_source_id = old_doc["logical_source_id"] or logical_source_id
            # Archive old document without deleting it so older links remain valid
            conn.execute(
                "UPDATE documents SET is_archived = 1, updated_at = ? WHERE id = ?",
                (ts, old_doc["id"]),
            )

        conn.execute(
            """
            INSERT INTO documents
            (id, matter_id, folder_id, title, doc_type, mime_type, original_filename,
             logical_source_id, source_revision, replaces_document_id, is_archived,
             file_sha256, encrypted_file_path, file_size, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                matter_id,
                folder_id,
                filename,
                doc_type,
                mime,
                filename,
                logical_source_id,
                source_rev,
                replaces_document_id,
                sha,
                enc_filename,
                len(raw_bytes),
                user["id"],
                ts,
                ts,
            ),
        )

        if is_docx:
            blocks = import_docx_bytes(raw_bytes)
        elif is_pdf:
            pdf_txt = extract_pdf_text(raw_bytes)
            blocks = [
                {
                    "id": f"blk-{uuid.uuid4().hex[:10]}",
                    "type": "paragraph",
                    "level": 0,
                    "list_type": None,
                    "clause_key": None,
                    "runs": [{"text": line, "bold": False, "italic": False}],
                }
                for line in pdf_txt.splitlines()
                if line.strip()
            ]
        else:
            txt = raw_bytes.decode("utf-8", errors="replace")
            blocks = [
                {
                    "id": f"blk-{uuid.uuid4().hex[:10]}",
                    "type": "paragraph",
                    "level": 0,
                    "list_type": None,
                    "clause_key": None,
                    "runs": [{"text": line, "bold": False, "italic": False}],
                }
                for line in txt.splitlines()
                if line.strip()
            ]

        branch_id = f"br-{doc_id}-main"
        rev_id = f"rev-{doc_id}-1"
        conn.execute(
            "INSERT INTO branches (id, document_id, name, base_revision_id, head_revision_id, created_by, created_at) VALUES (?, ?, 'main', NULL, NULL, ?, ?)",
            (branch_id, doc_id, user["id"], ts),
        )
        conn.execute(
            """
            INSERT INTO document_revisions
            (id, document_id, branch_id, revision_number, parent_revision_id, second_parent_revision_id,
             content_json, content_text, content_hash, change_note, author_id, created_at)
            VALUES (?, ?, ?, 1, NULL, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                rev_id,
                doc_id,
                branch_id,
                json.dumps(blocks, ensure_ascii=False),
                blocks_to_plain_text(blocks),
                canonical_blocks_hash(blocks),
                f"Uploaded {filename}",
                user["id"],
                ts,
            ),
        )
        conn.execute(
            "UPDATE branches SET base_revision_id = ?, head_revision_id = ? WHERE id = ?",
            (rev_id, rev_id, branch_id),
        )

        # Refresh review table while preserving lawyer corrections
        compute_review_table_for_matter(conn, matter_id)

        log_audit(
            conn,
            action="DOCUMENT_UPLOADED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="document",
            target_id=doc_id,
            metadata={"filename": filename, "replaces": replaces_document_id, "source_revision": source_rev},
        )

    return {
        "id": doc_id,
        "title": filename,
        "source_revision": source_rev,
        "replaces_document_id": replaces_document_id,
        "main_branch_id": branch_id,
        "head_revision_id": rev_id,
    }


@app.patch("/api/documents/{document_id}")
def patch_document(
    document_id: str,
    payload: DocumentPatchRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    ctx = require_document_access(conn, user, document_id, "folder_manage")
    matter_id = ctx["matter"]["id"]
    with transaction(conn):
        if payload.title is not None:
            conn.execute(
                "UPDATE documents SET title = ?, updated_at = ? WHERE id = ?",
                (payload.title.strip(), now_iso(), document_id),
            )
        if payload.folder_id is not None:
            if payload.folder_id != "":
                fld = conn.execute(
                    "SELECT id FROM folders WHERE id = ? AND matter_id = ?",
                    (payload.folder_id, matter_id),
                ).fetchone()
                if not fld:
                    raise HTTPException(status_code=404, detail="Target folder not found.")
            conn.execute(
                "UPDATE documents SET folder_id = ?, updated_at = ? WHERE id = ?",
                (payload.folder_id or None, now_iso(), document_id),
            )
        log_audit(
            conn,
            action="DOCUMENT_UPDATED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="document",
            target_id=document_id,
        )
    return {"status": "updated", "id": document_id}


@app.get("/api/documents/{document_id}/preview")
def preview_document(
    document_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    ctx = require_document_access(conn, user, document_id, "read")
    doc = ctx["document"]
    enc_path = FILES_DIR / doc["encrypted_file_path"]
    if not enc_path.exists():
        raise HTTPException(status_code=404, detail="Source unavailable.")
    plaintext = decrypt_matter_bytes(ctx["matter"]["encrypted_dek"], enc_path.read_bytes())
    if doc["mime_type"] == "application/pdf":
        return Response(
            content=plaintext,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{doc["original_filename"]}"'},
        )
    # For DOCX/text, return extracted JSON preview
    rev = conn.execute(
        "SELECT content_text FROM document_revisions WHERE document_id = ? ORDER BY revision_number DESC LIMIT 1",
        (document_id,),
    ).fetchone()
    return Response(
        content=json.dumps({"title": doc["title"], "text": rev["content_text"] if rev else ""}),
        media_type="application/json",
    )


@app.get("/api/documents/{document_id}/download")
def download_original_document(
    document_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    ctx = require_document_access(conn, user, document_id, "download")
    doc = ctx["document"]
    enc_path = FILES_DIR / doc["encrypted_file_path"]
    if not enc_path.exists():
        raise HTTPException(status_code=404, detail="Source file missing.")
    plaintext = decrypt_matter_bytes(ctx["matter"]["encrypted_dek"], enc_path.read_bytes())
    with transaction(conn):
        log_audit(
            conn,
            action="DOCUMENT_DOWNLOADED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="document",
            target_id=document_id,
        )
    return Response(
        content=plaintext,
        media_type=doc["mime_type"],
        headers={"Content-Disposition": f'attachment; filename="{doc["original_filename"]}"'},
    )


@app.get("/api/documents/{document_id}/export-docx")
def export_branch_docx(
    document_id: str,
    branch_id: Optional[str] = None,
    revision_id: Optional[str] = None,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    ctx = require_document_access(conn, user, document_id, "download")
    if revision_id:
        rev = conn.execute(
            "SELECT * FROM document_revisions WHERE id = ? AND document_id = ?",
            (revision_id, document_id),
        ).fetchone()
    else:
        if branch_id:
            br = conn.execute(
                "SELECT head_revision_id FROM branches WHERE id = ? AND document_id = ?",
                (branch_id, document_id),
            ).fetchone()
        else:
            br = conn.execute(
                "SELECT head_revision_id FROM branches WHERE document_id = ? AND name = 'main'",
                (document_id,),
            ).fetchone()
        if not br:
            raise HTTPException(status_code=404, detail="Branch not found.")
        rev = conn.execute(
            "SELECT * FROM document_revisions WHERE id = ?",
            (br["head_revision_id"],),
        ).fetchone()

    if not rev:
        raise HTTPException(status_code=404, detail="Revision not found.")
    blocks = json.loads(rev["content_json"])
    docx_bytes = export_docx_bytes(blocks)
    base_name = Path(ctx["document"]["original_filename"]).stem
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{base_name}_export.docx"'},
    )


# ---------------------------------------------------------------------------
# Task 02 & 03: Workspace, Live Edit, Idempotency, Comments, Review Table
# ---------------------------------------------------------------------------


@app.get("/api/documents/{document_id}/workspace")
def get_document_workspace(
    document_id: str,
    branch_id: Optional[str] = None,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "read")
    doc = ctx["document"]

    branches = [
        dict(r)
        for r in conn.execute(
            """
            SELECT b.*, u.name AS created_by_name
            FROM branches b
            JOIN users u ON u.id = b.created_by
            WHERE b.document_id = ?
            ORDER BY CASE WHEN b.name = 'main' THEN 0 ELSE 1 END, b.created_at ASC
            """,
            (document_id,),
        ).fetchall()
    ]
    active_branch = None
    if branch_id:
        active_branch = next((b for b in branches if b["id"] == branch_id), None)
    if not active_branch and branches:
        active_branch = branches[0]

    revisions = []
    head_revision = None
    comments = []
    if active_branch:
        revisions = [
            dict(r)
            for r in conn.execute(
                """
                SELECT r.id, r.document_id, r.branch_id, r.revision_number,
                       r.parent_revision_id, r.second_parent_revision_id,
                       r.content_hash, r.change_note, r.author_id, u.name AS author_name,
                       r.created_at
                FROM document_revisions r
                JOIN users u ON u.id = r.author_id
                WHERE r.branch_id = ?
                ORDER BY r.revision_number DESC
                """,
                (active_branch["id"],),
            ).fetchall()
        ]
        head_row = conn.execute(
            """
            SELECT r.*, u.name AS author_name
            FROM document_revisions r
            JOIN users u ON u.id = r.author_id
            WHERE r.id = ?
            """,
            (active_branch["head_revision_id"],),
        ).fetchone()
        if head_row:
            head_revision = dict(head_row)
            head_revision["blocks"] = json.loads(head_row["content_json"])

        comments = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*, u.name AS author_name, ru.name AS resolved_by_name
                FROM comments c
                JOIN users u ON u.id = c.author_id
                LEFT JOIN users ru ON ru.id = c.resolved_by
                WHERE c.document_id = ? AND c.branch_id = ?
                ORDER BY c.created_at ASC
                """,
                (document_id, active_branch["id"]),
            ).fetchall()
        ]

    return {
        "document": doc,
        "my_role": ctx["role"],
        "my_permissions": ctx["permissions"],
        "branches": branches,
        "active_branch": active_branch,
        "head_revision": head_revision,
        "revisions": revisions,
        "comments": comments,
        "online_users": ws_manager.get_presence(document_id, active_branch["id"]) if active_branch else [],
    }


@app.post("/api/documents/{document_id}/branches/{branch_id}/edit")
async def edit_branch(
    document_id: str,
    branch_id: str,
    payload: EditBlockRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "edit")
    matter_id = ctx["matter"]["id"]

    # 1. Idempotency check: if client_op_id was already applied, return that saved revision once
    existing_op = conn.execute(
        """
        SELECT ao.resulting_revision_id, r.revision_number, r.content_json, r.content_hash, r.created_at
        FROM applied_operations ao
        JOIN document_revisions r ON r.id = ao.resulting_revision_id
        WHERE ao.document_id = ? AND ao.branch_id = ? AND ao.client_op_id = ?
        """,
        (document_id, branch_id, payload.client_op_id),
    ).fetchone()
    if existing_op:
        return {
            "status": "already_saved",
            "idempotent_replay": True,
            "revision_id": existing_op["resulting_revision_id"],
            "revision_number": existing_op["revision_number"],
            "blocks": json.loads(existing_op["content_json"]),
            "content_hash": existing_op["content_hash"],
            "created_at": existing_op["created_at"],
        }

    br = conn.execute(
        "SELECT * FROM branches WHERE id = ? AND document_id = ?",
        (branch_id, document_id),
    ).fetchone()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found.")

    head_rev = conn.execute(
        "SELECT * FROM document_revisions WHERE id = ?",
        (br["head_revision_id"],),
    ).fetchone()
    head_blocks = json.loads(head_rev["content_json"])
    final_blocks = payload.blocks

    # 2. Optimistic concurrency / conflict check when editing from an older revision
    if payload.base_revision_id != br["head_revision_id"] and not payload.force_overwrite:
        base_rev = conn.execute(
            "SELECT content_json FROM document_revisions WHERE id = ?",
            (payload.base_revision_id,),
        ).fetchone()
        if not base_rev:
            raise HTTPException(status_code=409, detail="Base revision not found; please refresh.")
        base_blocks = json.loads(base_rev["content_json"])

        # Auto-merge if edits touched disjoint blocks
        merge_res = compute_three_way_merge(base_blocks, payload.blocks, head_blocks)
        if merge_res["unresolved_count"] > 0:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CONCURRENT_EDIT_CONFLICT",
                    "message": "Another user modified the same clause while you were offline.",
                    "head_revision_id": br["head_revision_id"],
                    "head_blocks": head_blocks,
                    "your_blocks": payload.blocks,
                    "conflicts": merge_res["conflicts"],
                },
            )
        final_blocks = merge_res["preview_blocks"]

    ts = now_iso()
    new_rev_id = f"rev-{uuid.uuid4().hex[:10]}"
    new_rev_num = head_rev["revision_number"] + 1
    plain_text = blocks_to_plain_text(final_blocks)
    c_hash = canonical_blocks_hash(final_blocks)

    with transaction(conn, immediate=True):
        conn.execute(
            """
            INSERT INTO document_revisions
            (id, document_id, branch_id, revision_number, parent_revision_id, second_parent_revision_id,
             content_json, content_text, content_hash, change_note, author_id, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_rev_id,
                document_id,
                branch_id,
                new_rev_num,
                br["head_revision_id"],
                json.dumps(final_blocks, ensure_ascii=False),
                plain_text,
                c_hash,
                payload.change_note,
                user["id"],
                ts,
            ),
        )
        conn.execute(
            "UPDATE branches SET head_revision_id = ? WHERE id = ?",
            (new_rev_id, branch_id),
        )
        conn.execute(
            """
            INSERT INTO applied_operations (id, document_id, branch_id, client_op_id, resulting_revision_id, user_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (str(uuid.uuid4()), document_id, branch_id, payload.client_op_id, new_rev_id, user["id"], ts),
        )
        conn.execute("UPDATE documents SET updated_at = ? WHERE id = ?", (ts, document_id))
        _sync_comments_for_revision(conn, document_id, branch_id, final_blocks)
        invalidate_stale_approvals(conn, document_id, branch_id, "Branch edited after approval/preview.")
        log_audit(
            conn,
            action="DOCUMENT_EDITED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="revision",
            target_id=new_rev_id,
            metadata={"branch_id": branch_id, "revision_number": new_rev_num},
        )

    await ws_manager.broadcast_room(
        document_id,
        branch_id,
        {
            "type": "doc_updated",
            "document_id": document_id,
            "branch_id": branch_id,
            "revision_id": new_rev_id,
            "revision_number": new_rev_num,
            "author_id": user["id"],
            "author_name": user["name"],
            "blocks": final_blocks,
            "updated_at": ts,
        },
    )

    return {
        "status": "saved",
        "idempotent_replay": False,
        "revision_id": new_rev_id,
        "revision_number": new_rev_num,
        "blocks": final_blocks,
        "content_hash": c_hash,
        "created_at": ts,
    }


@app.post("/api/documents/{document_id}/branches/{branch_id}/restore")
async def restore_revision(
    document_id: str,
    branch_id: str,
    payload: RestoreRevisionRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "edit")
    br = conn.execute(
        "SELECT * FROM branches WHERE id = ? AND document_id = ?",
        (branch_id, document_id),
    ).fetchone()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found.")

    target_rev = conn.execute(
        "SELECT * FROM document_revisions WHERE id = ? AND document_id = ?",
        (payload.target_revision_id, document_id),
    ).fetchone()
    if not target_rev:
        raise HTTPException(status_code=404, detail="Target revision not found.")

    head_rev = conn.execute(
        "SELECT * FROM document_revisions WHERE id = ?",
        (br["head_revision_id"],),
    ).fetchone()

    ts = now_iso()
    new_rev_id = f"rev-{uuid.uuid4().hex[:10]}"
    new_rev_num = head_rev["revision_number"] + 1
    blocks = json.loads(target_rev["content_json"])
    note = payload.change_note or f"Restored text from revision #{target_rev['revision_number']}"

    with transaction(conn, immediate=True):
        conn.execute(
            """
            INSERT INTO document_revisions
            (id, document_id, branch_id, revision_number, parent_revision_id, second_parent_revision_id,
             content_json, content_text, content_hash, change_note, author_id, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_rev_id,
                document_id,
                branch_id,
                new_rev_num,
                br["head_revision_id"],
                target_rev["content_json"],
                target_rev["content_text"],
                target_rev["content_hash"],
                note,
                user["id"],
                ts,
            ),
        )
        conn.execute("UPDATE branches SET head_revision_id = ? WHERE id = ?", (new_rev_id, branch_id))
        _sync_comments_for_revision(conn, document_id, branch_id, blocks)
        invalidate_stale_approvals(conn, document_id, branch_id, "Branch restored to an earlier version.")
        log_audit(
            conn,
            action="REVISION_RESTORED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="revision",
            target_id=new_rev_id,
            metadata={"restored_from": target_rev["id"]},
        )

    await ws_manager.broadcast_room(
        document_id,
        branch_id,
        {
            "type": "doc_updated",
            "document_id": document_id,
            "branch_id": branch_id,
            "revision_id": new_rev_id,
            "revision_number": new_rev_num,
            "author_id": user["id"],
            "author_name": user["name"],
            "blocks": blocks,
            "updated_at": ts,
        },
    )

    return {"status": "restored", "revision_id": new_rev_id, "revision_number": new_rev_num, "blocks": blocks}


@app.post("/api/documents/{document_id}/comments")
async def create_comment(
    document_id: str,
    payload: CommentCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "comment")
    cid = f"cmt-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO comments
            (id, document_id, branch_id, revision_id, block_id, quote_snapshot, body,
             author_id, status, anchor_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', 'VALID', ?, ?)
            """,
            (
                cid,
                document_id,
                payload.branch_id,
                payload.revision_id,
                payload.block_id,
                payload.quote_snapshot,
                payload.body.strip(),
                user["id"],
                ts,
                ts,
            ),
        )
        log_audit(
            conn,
            action="COMMENT_CREATED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="comment",
            target_id=cid,
        )
    await ws_manager.broadcast_room(
        document_id,
        payload.branch_id,
        {"type": "comments_updated", "document_id": document_id, "branch_id": payload.branch_id},
    )
    return {"id": cid, "status": "OPEN", "anchor_status": "VALID"}


@app.patch("/api/comments/{comment_id}")
async def patch_comment(
    comment_id: str,
    payload: CommentPatchRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    cmt = conn.execute("SELECT * FROM comments WHERE id = ?", (comment_id,)).fetchone()
    if not cmt:
        raise HTTPException(status_code=404, detail="Comment not found.")
    ctx = require_document_access(conn, user, cmt["document_id"], "resolve_comment")
    if payload.status not in {"OPEN", "RESOLVED"}:
        raise HTTPException(status_code=400, detail="Invalid comment status.")
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            """
            UPDATE comments
            SET status = ?, resolved_by = ?, resolved_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.status,
                user["id"] if payload.status == "RESOLVED" else None,
                ts if payload.status == "RESOLVED" else None,
                ts,
                comment_id,
            ),
        )
        log_audit(
            conn,
            action=f"COMMENT_{payload.status}",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="comment",
            target_id=comment_id,
        )
    await ws_manager.broadcast_room(
        cmt["document_id"],
        cmt["branch_id"],
        {"type": "comments_updated", "document_id": cmt["document_id"], "branch_id": cmt["branch_id"]},
    )
    return {"id": comment_id, "status": payload.status}


@app.get("/api/matters/{matter_id}/review-table")
def get_review_table(
    matter_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    require_matter_access(conn, user, matter_id, "read")
    rows = conn.execute(
        """
        SELECT rte.*, u.name AS correction_by_name
        FROM review_table_entries rte
        LEFT JOIN users u ON u.id = rte.correction_by
        WHERE rte.matter_id = ?
        ORDER BY CASE rte.field_key
            WHEN 'effective_date' THEN 1
            WHEN 'liability_cap' THEN 2
            WHEN 'notice_period' THEN 3
            ELSE 4 END
        """,
        (matter_id,),
    ).fetchall()
    if not rows:
        with transaction(conn):
            return compute_review_table_for_matter(conn, matter_id)

    result = []
    for r in rows:
        vals = json.loads(r["extracted_values_json"])
        for v in vals:
            doc = conn.execute(
                "SELECT is_archived, encrypted_file_path FROM documents WHERE id = ?",
                (v.get("document_id"),),
            ).fetchone()
            if not doc:
                v["source_status"] = "Source unavailable"
            elif doc["is_archived"]:
                v["source_status"] = "Older version"
            else:
                v["source_status"] = "Active"
        result.append(
            {
                "id": r["id"],
                "matter_id": r["matter_id"],
                "field_key": r["field_key"],
                "field_label": r["field_label"],
                "extracted_values": vals,
                "review_status": r["review_status"],
                "lawyer_correction": r["lawyer_correction"],
                "correction_by": r["correction_by"],
                "correction_by_name": r["correction_by_name"],
                "correction_at": r["correction_at"],
                "updated_at": r["updated_at"],
            }
        )
    return result


@app.post("/api/matters/{matter_id}/review-table/refresh")
def refresh_review_table(
    matter_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    require_matter_access(conn, user, matter_id, "read")
    with transaction(conn):
        compute_review_table_for_matter(conn, matter_id)
    return get_review_table(matter_id, user, conn)


@app.post("/api/matters/{matter_id}/review-table/{field_key}/correction")
def set_review_table_correction(
    matter_id: str,
    field_key: str,
    payload: CorrectionRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    require_matter_access(conn, user, matter_id, "edit")
    ts = now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE review_table_entries
            SET lawyer_correction = ?, correction_by = ?, correction_at = ?, updated_at = ?
            WHERE matter_id = ? AND field_key = ?
            """,
            (payload.correction.strip(), user["id"], ts, ts, matter_id, field_key),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Review table field not found.")
        log_audit(
            conn,
            action="REVIEW_TABLE_CORRECTION",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="review_table",
            target_id=field_key,
            metadata={"correction": payload.correction.strip()},
        )
    return {"status": "saved", "field_key": field_key, "lawyer_correction": payload.correction.strip()}


# ---------------------------------------------------------------------------
# Task 04: Git-style Branches, 3-Way Merge Preview, Approvals & Atomic Merge
# ---------------------------------------------------------------------------


@app.post("/api/documents/{document_id}/branches")
def create_branch(
    document_id: str,
    payload: CreateBranchRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "branch")
    base_rev = conn.execute(
        "SELECT * FROM document_revisions WHERE id = ? AND document_id = ?",
        (payload.base_revision_id, document_id),
    ).fetchone()
    if not base_rev:
        raise HTTPException(status_code=404, detail="Base revision not found.")

    br_id = f"br-{uuid.uuid4().hex[:10]}"
    rev_id = f"rev-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    name = payload.name.strip()

    try:
        with transaction(conn):
            conn.execute(
                """
                INSERT INTO branches (id, document_id, name, base_revision_id, head_revision_id, created_by, created_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                """,
                (br_id, document_id, name, base_rev["id"], user["id"], ts),
            )
            conn.execute(
                """
                INSERT INTO document_revisions
                (id, document_id, branch_id, revision_number, parent_revision_id, second_parent_revision_id,
                 content_json, content_text, content_hash, change_note, author_id, created_at)
                VALUES (?, ?, ?, 1, ?, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rev_id,
                    document_id,
                    br_id,
                    base_rev["id"],
                    base_rev["content_json"],
                    base_rev["content_text"],
                    base_rev["content_hash"],
                    f"Branched '{name}' from revision #{base_rev['revision_number']}",
                    user["id"],
                    ts,
                ),
            )
            conn.execute("UPDATE branches SET head_revision_id = ? WHERE id = ?", (rev_id, br_id))
            log_audit(
                conn,
                action="BRANCH_CREATED",
                user_id=user["id"],
                firm_id=user["firm_id"],
                matter_id=ctx["matter"]["id"],
                target_type="branch",
                target_id=br_id,
                metadata={"name": name, "base_revision_id": base_rev["id"]},
            )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail=f"Branch '{name}' already exists.")

    return {"id": br_id, "name": name, "head_revision_id": rev_id, "base_revision_id": base_rev["id"]}


@app.get("/api/documents/{document_id}/revisions/{revision_id}")
def get_revision_detail(
    document_id: str,
    revision_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    require_document_access(conn, user, document_id, "read")
    rev = conn.execute(
        """
        SELECT r.*, u.name AS author_name
        FROM document_revisions r
        JOIN users u ON u.id = r.author_id
        WHERE r.id = ? AND r.document_id = ?
        """,
        (revision_id, document_id),
    ).fetchone()
    if not rev:
        raise HTTPException(status_code=404, detail="Revision not found.")
    d = dict(rev)
    d["blocks"] = json.loads(rev["content_json"])
    return d


@app.post("/api/documents/{document_id}/review-requests")
def create_review_request(
    document_id: str,
    payload: ReviewCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "request_review")
    sb = conn.execute("SELECT * FROM branches WHERE id = ? AND document_id = ?", (payload.source_branch_id, document_id)).fetchone()
    tb = conn.execute("SELECT * FROM branches WHERE id = ? AND document_id = ?", (payload.target_branch_id, document_id)).fetchone()
    if not sb or not tb or sb["id"] == tb["id"]:
        raise HTTPException(status_code=400, detail="Select two distinct branches on this document.")

    lca_id = find_lca_revision(conn, sb["head_revision_id"], tb["head_revision_id"])
    if not lca_id:
        raise HTTPException(
            status_code=400,
            detail="No common starting version (LCA) found between these branches; cannot safely merge.",
        )

    base_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (lca_id,)).fetchone()
    src_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (sb["head_revision_id"],)).fetchone()
    tgt_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (tb["head_revision_id"],)).fetchone()

    open_comments = conn.execute(
        """
        SELECT c.id, c.block_id, c.body, u.name AS author_name
        FROM comments c
        JOIN users u ON u.id = c.author_id
        WHERE c.document_id = ? AND c.branch_id IN (?, ?) AND c.status = 'OPEN'
        """,
        (document_id, sb["id"], tb["id"]),
    ).fetchall()
    comments_by_block: dict[str, list[dict[str, Any]]] = {}
    for c in open_comments:
        comments_by_block.setdefault(c["block_id"], []).append(dict(c))

    merge_res = compute_three_way_merge(
        json.loads(base_rev["content_json"]),
        json.loads(src_rev["content_json"]),
        json.loads(tgt_rev["content_json"]),
        resolutions={},
        open_comments_by_block=comments_by_block,
    )

    rr_id = f"revreq-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO review_requests
            (id, matter_id, document_id, source_branch_id, target_branch_id,
             source_revision_id, target_revision_id, lca_revision_id, status,
             title, description, requested_by, resolutions_json, preview_blocks_json,
             preview_hash, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'IN_REVIEW', ?, ?, ?, '{}', ?, ?, ?, ?)
            """,
            (
                rr_id,
                ctx["matter"]["id"],
                document_id,
                sb["id"],
                tb["id"],
                sb["head_revision_id"],
                tb["head_revision_id"],
                lca_id,
                payload.title.strip(),
                payload.description.strip(),
                user["id"],
                json.dumps(merge_res["preview_blocks"], ensure_ascii=False),
                merge_res["preview_hash"],
                ts,
                ts,
            ),
        )
        log_audit(
            conn,
            action="REVIEW_REQUESTED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="review_request",
            target_id=rr_id,
        )
    return get_review_request(rr_id, user, conn)


@app.get("/api/review-requests/{review_id}")
def get_review_request(
    review_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    rr = conn.execute(
        """
        SELECT rr.*, sb.name AS source_branch_name, sb.head_revision_id AS current_source_head,
               tb.name AS target_branch_name, tb.head_revision_id AS current_target_head,
               d.title AS document_title, u.name AS requested_by_name
        FROM review_requests rr
        JOIN branches sb ON sb.id = rr.source_branch_id
        JOIN branches tb ON tb.id = rr.target_branch_id
        JOIN documents d ON d.id = rr.document_id
        JOIN users u ON u.id = rr.requested_by
        WHERE rr.id = ?
        """,
        (review_id,),
    ).fetchone()
    if not rr:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, rr["matter_id"], "read")

    is_stale = (
        rr["status"] != "MERGED"
        and (
            rr["current_source_head"] != rr["source_revision_id"]
            or rr["current_target_head"] != rr["target_revision_id"]
        )
    )

    lca_id = rr["lca_revision_id"]
    base_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (lca_id,)).fetchone()
    src_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (rr["source_revision_id"],)).fetchone()
    tgt_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (rr["target_revision_id"],)).fetchone()

    open_comments = conn.execute(
        """
        SELECT c.id, c.block_id, c.body, u.name AS author_name
        FROM comments c
        JOIN users u ON u.id = c.author_id
        WHERE c.document_id = ? AND c.branch_id IN (?, ?) AND c.status = 'OPEN'
        """,
        (rr["document_id"], rr["source_branch_id"], rr["target_branch_id"]),
    ).fetchall()
    comments_by_block: dict[str, list[dict[str, Any]]] = {}
    for c in open_comments:
        comments_by_block.setdefault(c["block_id"], []).append(dict(c))

    resolutions = json.loads(rr["resolutions_json"] or "{}")
    merge_res = compute_three_way_merge(
        json.loads(base_rev["content_json"]) if base_rev else [],
        json.loads(src_rev["content_json"]) if src_rev else [],
        json.loads(tgt_rev["content_json"]) if tgt_rev else [],
        resolutions=resolutions,
        open_comments_by_block=comments_by_block,
    )

    approvals = [
        dict(a)
        for a in conn.execute(
            """
            SELECT a.*, u.name AS approver_name
            FROM approvals a
            JOIN users u ON u.id = a.approver_id
            WHERE a.review_request_id = ?
            ORDER BY a.created_at DESC
            """,
            (review_id,),
        ).fetchall()
    ]

    return {
        "review": dict(rr),
        "is_stale": is_stale,
        "merge_preview": merge_res,
        "approvals": approvals,
    }


@app.post("/api/review-requests/{review_id}/refresh-preview")
def refresh_review_preview(
    review_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    rr = conn.execute("SELECT * FROM review_requests WHERE id = ?", (review_id,)).fetchone()
    if not rr:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, rr["matter_id"], "edit")
    if rr["status"] == "MERGED":
        raise HTTPException(status_code=400, detail="Already merged.")

    sb = conn.execute("SELECT * FROM branches WHERE id = ?", (rr["source_branch_id"],)).fetchone()
    tb = conn.execute("SELECT * FROM branches WHERE id = ?", (rr["target_branch_id"],)).fetchone()
    lca_id = find_lca_revision(conn, sb["head_revision_id"], tb["head_revision_id"])
    if not lca_id:
        raise HTTPException(status_code=400, detail="No common starting version found.")

    base_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (lca_id,)).fetchone()
    src_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (sb["head_revision_id"],)).fetchone()
    tgt_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (tb["head_revision_id"],)).fetchone()

    resolutions = json.loads(rr["resolutions_json"] or "{}")
    merge_res = compute_three_way_merge(
        json.loads(base_rev["content_json"]),
        json.loads(src_rev["content_json"]),
        json.loads(tgt_rev["content_json"]),
        resolutions=resolutions,
    )

    ts = now_iso()
    with transaction(conn):
        conn.execute(
            "UPDATE approvals SET is_valid = 0, invalidated_reason = 'Preview refreshed for newer branch versions.' WHERE review_request_id = ? AND is_valid = 1 AND consumed_at IS NULL",
            (review_id,),
        )
        conn.execute(
            """
            UPDATE review_requests
            SET source_revision_id = ?, target_revision_id = ?, lca_revision_id = ?,
                status = 'IN_REVIEW', preview_blocks_json = ?, preview_hash = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                sb["head_revision_id"],
                tb["head_revision_id"],
                lca_id,
                json.dumps(merge_res["preview_blocks"], ensure_ascii=False),
                merge_res["preview_hash"],
                ts,
                review_id,
            ),
        )
    return get_review_request(review_id, user, conn)


@app.post("/api/review-requests/{review_id}/resolve")
def resolve_review_conflicts(
    review_id: str,
    payload: ReviewResolveRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    rr = conn.execute("SELECT * FROM review_requests WHERE id = ?", (review_id,)).fetchone()
    if not rr:
        raise HTTPException(status_code=403, detail="Access denied.")
    ctx = require_matter_access(conn, user, rr["matter_id"], "edit")
    if rr["status"] == "MERGED":
        raise HTTPException(status_code=400, detail="Review request is already merged.")

    base_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (rr["lca_revision_id"],)).fetchone()
    src_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (rr["source_revision_id"],)).fetchone()
    tgt_rev = conn.execute("SELECT content_json FROM document_revisions WHERE id = ?", (rr["target_revision_id"],)).fetchone()

    merge_res = compute_three_way_merge(
        json.loads(base_rev["content_json"]),
        json.loads(src_rev["content_json"]),
        json.loads(tgt_rev["content_json"]),
        resolutions=payload.resolutions,
    )

    ts = now_iso()
    with transaction(conn):
        if merge_res["preview_hash"] != rr["preview_hash"]:
            conn.execute(
                "UPDATE approvals SET is_valid = 0, invalidated_reason = 'Combined wording changed after approval.' WHERE review_request_id = ? AND is_valid = 1 AND consumed_at IS NULL",
                (review_id,),
            )
        conn.execute(
            """
            UPDATE review_requests
            SET resolutions_json = ?, preview_blocks_json = ?, preview_hash = ?,
                status = CASE WHEN status = 'APPROVED' AND ? != preview_hash THEN 'IN_REVIEW' ELSE status END,
                updated_at = ?
            WHERE id = ?
            """,
            (
                json.dumps(payload.resolutions, ensure_ascii=False),
                json.dumps(merge_res["preview_blocks"], ensure_ascii=False),
                merge_res["preview_hash"],
                merge_res["preview_hash"],
                ts,
                review_id,
            ),
        )
        log_audit(
            conn,
            action="REVIEW_CONFLICTS_RESOLVED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="review_request",
            target_id=review_id,
        )
    return get_review_request(review_id, user, conn)


@app.post("/api/review-requests/{review_id}/approve")
def approve_review_request(
    review_id: str,
    payload: ReviewApproveRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    rr = conn.execute("SELECT * FROM review_requests WHERE id = ?", (review_id,)).fetchone()
    if not rr:
        raise HTTPException(status_code=403, detail="Access denied.")
    ctx = require_matter_access(conn, user, rr["matter_id"], "approve")
    if rr["status"] == "MERGED":
        raise HTTPException(status_code=400, detail="Review request is already merged.")
    if payload.decision not in {"APPROVED", "CHANGES_REQUESTED"}:
        raise HTTPException(status_code=400, detail="Invalid decision.")

    sb = conn.execute("SELECT head_revision_id FROM branches WHERE id = ?", (rr["source_branch_id"],)).fetchone()
    tb = conn.execute("SELECT head_revision_id FROM branches WHERE id = ?", (rr["target_branch_id"],)).fetchone()
    if sb["head_revision_id"] != rr["source_revision_id"] or tb["head_revision_id"] != rr["target_revision_id"]:
        raise HTTPException(
            status_code=409,
            detail="One or both branches changed since this preview was generated. Refresh preview before approving.",
        )

    # Idempotency: if an identical valid approval already exists for the exact versions + preview_hash, return it once
    existing = conn.execute(
        """
        SELECT id FROM approvals
        WHERE review_request_id = ? AND approver_id = ?
          AND source_revision_id = ? AND target_revision_id = ?
          AND preview_hash = ? AND decision = ? AND is_valid = 1
        """,
        (review_id, user["id"], rr["source_revision_id"], rr["target_revision_id"], rr["preview_hash"], payload.decision),
    ).fetchone()
    if existing:
        return {"status": payload.decision, "approval_id": existing["id"], "idempotent_replay": True}

    # Verify no unresolved conflicts remain if approving
    if payload.decision == "APPROVED":
        detail = get_review_request(review_id, user, conn)
        if detail["merge_preview"]["unresolved_count"] > 0:
            raise HTTPException(status_code=400, detail="Resolve all conflicts before approving.")

    app_id = f"apr-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO approvals
            (id, review_request_id, approver_id, source_revision_id, target_revision_id,
             preview_hash, decision, note, is_valid, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                app_id,
                review_id,
                user["id"],
                rr["source_revision_id"],
                rr["target_revision_id"],
                rr["preview_hash"],
                payload.decision,
                payload.note.strip(),
                ts,
            ),
        )
        conn.execute(
            "UPDATE review_requests SET status = ?, updated_at = ? WHERE id = ?",
            (payload.decision, ts, review_id),
        )
        log_audit(
            conn,
            action=f"REVIEW_{payload.decision}",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="review_request",
            target_id=review_id,
            metadata={"approval_id": app_id, "preview_hash": rr["preview_hash"]},
        )
    return {"status": payload.decision, "approval_id": app_id, "idempotent_replay": False}


@app.post("/api/review-requests/{review_id}/merge")
async def merge_review_request(
    review_id: str,
    payload: ReviewMergeRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    rr = conn.execute("SELECT * FROM review_requests WHERE id = ?", (review_id,)).fetchone()
    if not rr:
        raise HTTPException(status_code=403, detail="Access denied.")
    ctx = require_matter_access(conn, user, rr["matter_id"], "merge")

    # Idempotency check: same merge request sent twice must not merge twice
    existing_merge = conn.execute(
        "SELECT * FROM merge_records WHERE idempotency_key = ?",
        (payload.idempotency_key,),
    ).fetchone()
    if existing_merge:
        return {
            "status": "merged",
            "idempotent_replay": True,
            "merged_revision_id": existing_merge["merged_revision_id"],
            "merge_record_id": existing_merge["id"],
        }

    if rr["status"] == "MERGED":
        raise HTTPException(status_code=409, detail="This review request has already been merged.")

    sb = conn.execute("SELECT * FROM branches WHERE id = ?", (rr["source_branch_id"],)).fetchone()
    tb = conn.execute("SELECT * FROM branches WHERE id = ?", (rr["target_branch_id"],)).fetchone()
    if sb["head_revision_id"] != rr["source_revision_id"] or tb["head_revision_id"] != rr["target_revision_id"]:
        raise HTTPException(
            status_code=409,
            detail="A branch changed after preview/approval. Refresh preview and obtain fresh partner approval.",
        )

    approval = conn.execute(
        """
        SELECT * FROM approvals
        WHERE review_request_id = ?
          AND source_revision_id = ?
          AND target_revision_id = ?
          AND preview_hash = ?
          AND decision = 'APPROVED'
          AND is_valid = 1
          AND consumed_at IS NULL
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (review_id, rr["source_revision_id"], rr["target_revision_id"], rr["preview_hash"]),
    ).fetchone()
    if not approval:
        raise HTTPException(
            status_code=403,
            detail="No valid partner approval matches the current branch versions and preview wording.",
        )

    target_head = conn.execute(
        "SELECT revision_number FROM document_revisions WHERE id = ?",
        (tb["head_revision_id"],),
    ).fetchone()

    merged_blocks = json.loads(rr["preview_blocks_json"])
    merged_rev_id = f"rev-{uuid.uuid4().hex[:10]}"
    merge_rec_id = f"mrg-{uuid.uuid4().hex[:10]}"
    ts = now_iso()

    # All-or-nothing atomic SQLite transaction (BEGIN IMMEDIATE)
    with transaction(conn, immediate=True):
        conn.execute(
            """
            INSERT INTO document_revisions
            (id, document_id, branch_id, revision_number, parent_revision_id, second_parent_revision_id,
             content_json, content_text, content_hash, change_note, author_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                merged_rev_id,
                rr["document_id"],
                tb["id"],
                target_head["revision_number"] + 1,
                tb["head_revision_id"],
                sb["head_revision_id"],
                rr["preview_blocks_json"],
                blocks_to_plain_text(merged_blocks),
                rr["preview_hash"],
                f"Merged '{sb['name']}' into '{tb['name']}' (Approval {approval['id']})",
                user["id"],
                ts,
            ),
        )
        conn.execute(
            "UPDATE branches SET head_revision_id = ? WHERE id = ?",
            (merged_rev_id, tb["id"]),
        )
        conn.execute(
            "UPDATE branches SET is_merged = 1 WHERE id = ?",
            (sb["id"],),
        )
        conn.execute(
            "UPDATE review_requests SET status = 'MERGED', updated_at = ? WHERE id = ?",
            (ts, review_id),
        )
        conn.execute(
            "UPDATE approvals SET consumed_at = ? WHERE id = ?",
            (ts, approval["id"]),
        )
        conn.execute(
            """
            INSERT INTO merge_records
            (id, review_request_id, approval_id, document_id, source_branch_id, target_branch_id,
             source_revision_id, target_revision_id, lca_revision_id, merged_revision_id,
             merged_by, idempotency_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                merge_rec_id,
                review_id,
                approval["id"],
                rr["document_id"],
                sb["id"],
                tb["id"],
                rr["source_revision_id"],
                rr["target_revision_id"],
                rr["lca_revision_id"],
                merged_rev_id,
                user["id"],
                payload.idempotency_key,
                ts,
            ),
        )
        _sync_comments_for_revision(conn, rr["document_id"], tb["id"], merged_blocks)
        log_audit(
            conn,
            action="BRANCH_MERGED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="merge_record",
            target_id=merge_rec_id,
            metadata={"merged_revision_id": merged_rev_id, "lca_revision_id": rr["lca_revision_id"]},
        )
        if payload.simulate_crash:
            # Trigger rollback to prove all-or-nothing atomicity
            raise RuntimeError("Simulated mid-merge crash before commit")

    await ws_manager.broadcast_room(
        rr["document_id"],
        tb["id"],
        {
            "type": "doc_updated",
            "document_id": rr["document_id"],
            "branch_id": tb["id"],
            "revision_id": merged_rev_id,
            "revision_number": target_head["revision_number"] + 1,
            "author_id": user["id"],
            "author_name": user["name"],
            "blocks": merged_blocks,
            "updated_at": ts,
        },
    )

    return {
        "status": "merged",
        "idempotent_replay": False,
        "merged_revision_id": merged_rev_id,
        "merge_record_id": merge_rec_id,
    }


# ---------------------------------------------------------------------------
# Task 05: Case Contexts & AI Rewrite Suggestions
# ---------------------------------------------------------------------------


@app.get("/api/matters/{matter_id}/contexts")
def list_case_contexts(
    matter_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    require_matter_access(conn, user, matter_id, "read")
    rows = conn.execute(
        """
        SELECT cc.*, u.name AS created_by_name
        FROM case_contexts cc
        JOIN users u ON u.id = cc.created_by
        WHERE cc.matter_id = ? AND cc.is_deleted = 0
        ORDER BY cc.created_at ASC
        """,
        (matter_id,),
    ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/matters/{matter_id}/contexts")
def create_case_context(
    matter_id: str,
    payload: ContextCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    require_matter_access(conn, user, matter_id, "ai_context_manage")
    cid = f"ctx-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO case_contexts
            (id, matter_id, title, content, source_document_id, source_label, is_deleted, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (cid, matter_id, payload.title.strip(), payload.content.strip(), payload.source_document_id, payload.source_label, user["id"], ts, ts),
        )
        log_audit(conn, action="CASE_CONTEXT_CREATED", user_id=user["id"], firm_id=user["firm_id"], matter_id=matter_id, target_id=cid)
    return {"id": cid, "matter_id": matter_id, "title": payload.title.strip(), "content": payload.content.strip()}


@app.patch("/api/contexts/{context_id}")
def patch_case_context(
    context_id: str,
    payload: ContextPatchRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    row = conn.execute("SELECT * FROM case_contexts WHERE id = ?", (context_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, row["matter_id"], "ai_context_manage")
    ts = now_iso()
    with transaction(conn):
        conn.execute(
            "UPDATE case_contexts SET title = COALESCE(?, title), content = COALESCE(?, content), updated_at = ? WHERE id = ?",
            (payload.title, payload.content, ts, context_id),
        )
        log_audit(conn, action="CASE_CONTEXT_UPDATED", user_id=user["id"], firm_id=user["firm_id"], matter_id=row["matter_id"], target_id=context_id)
    return {"status": "updated", "id": context_id}


@app.delete("/api/contexts/{context_id}")
def delete_case_context(
    context_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    row = conn.execute("SELECT * FROM case_contexts WHERE id = ?", (context_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, row["matter_id"], "ai_context_manage")
    with transaction(conn):
        conn.execute("UPDATE case_contexts SET is_deleted = 1, updated_at = ? WHERE id = ?", (now_iso(), context_id))
        log_audit(conn, action="CASE_CONTEXT_DELETED", user_id=user["id"], firm_id=user["firm_id"], matter_id=row["matter_id"], target_id=context_id)
    return {"status": "deleted", "id": context_id}


@app.get("/api/matters/{matter_id}/ai-requests")
def list_ai_requests(
    matter_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    require_matter_access(conn, user, matter_id, "read")
    rows = conn.execute(
        """
        SELECT ar.*, u.name AS created_by_name, b.name AS branch_name
        FROM ai_requests ar
        JOIN users u ON u.id = ar.created_by
        JOIN branches b ON b.id = ar.branch_id
        WHERE ar.matter_id = ?
        ORDER BY ar.created_at DESC
        """,
        (matter_id,),
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["context_snapshot"] = json.loads(r["context_snapshot_json"] or "[]")
        d["context_warnings"] = check_context_staleness(conn, r["context_snapshot_json"])
        result.append(d)
    return result


@app.post("/api/matters/{matter_id}/ai-requests")
def create_ai_request(
    matter_id: str,
    payload: AIRequestCreate,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    require_matter_access(conn, user, matter_id, "ai_rewrite")
    if payload.provider_mode != "demo":
        log_audit(
            conn,
            action="AI_UNAUTHORISED_PROVIDER_BLOCKED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            metadata={"provider_mode": payload.provider_mode},
        )
        raise HTTPException(
            status_code=403,
            detail=f"Provider '{payload.provider_mode}' is not authorised to receive private case data.",
        )

    br = conn.execute(
        "SELECT * FROM branches WHERE id = ? AND document_id = ?",
        (payload.branch_id, payload.document_id),
    ).fetchone()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found.")

    # Verify all requested contexts belong to THIS matter only (cross-case context isolation)
    ctx_snapshot: list[dict[str, Any]] = []
    for cid in payload.context_ids:
        crow = conn.execute(
            "SELECT id, matter_id, title, content, source_label, is_deleted FROM case_contexts WHERE id = ?",
            (cid,),
        ).fetchone()
        if not crow or crow["matter_id"] != matter_id or crow["is_deleted"]:
            raise HTTPException(status_code=403, detail="Invalid or cross-case context reference blocked.")
        ctx_snapshot.append(
            {
                "id": crow["id"],
                "title": crow["title"],
                "content": crow["content"],
                "source_label": crow["source_label"],
            }
        )

    ai_id = f"ai-{uuid.uuid4().hex[:10]}"
    attempt_id = f"att-1-{uuid.uuid4().hex[:6]}"
    ts = now_iso()

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO ai_requests
            (id, matter_id, document_id, branch_id, input_revision_id, block_id,
             selected_text, instruction, context_snapshot_json, provider_mode,
             attempt_number, active_attempt_id, status, progress, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'QUEUED', 15, ?, ?, ?)
            """,
            (
                ai_id,
                matter_id,
                payload.document_id,
                payload.branch_id,
                br["head_revision_id"],
                payload.block_id,
                payload.selected_text,
                payload.instruction,
                json.dumps(ctx_snapshot, ensure_ascii=False),
                payload.provider_mode,
                attempt_id,
                user["id"],
                ts,
                ts,
            ),
        )
        log_audit(
            conn,
            action="AI_REQUEST_CREATED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="ai_request",
            target_id=ai_id,
        )

    return {
        "id": ai_id,
        "status": "QUEUED",
        "attempt_number": 1,
        "active_attempt_id": attempt_id,
        "input_revision_id": br["head_revision_id"],
    }


@app.post("/api/ai-requests/{ai_id}/deliver")
def deliver_ai_request(
    ai_id: str,
    payload: AIDeliverRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, ar["matter_id"], "read")

    # Guard against cancelled request
    if ar["status"] == "CANCELLED":
        return {"id": ai_id, "status": "CANCELLED", "ignored": True, "reason": "Request was cancelled; reply ignored."}

    # Guard against old attempt reply arriving after retry
    if payload.attempt_id and payload.attempt_id != ar["active_attempt_id"]:
        return {
            "id": ai_id,
            "status": ar["status"],
            "ignored": True,
            "reason": f"Stale attempt '{payload.attempt_id}' ignored; active attempt is '{ar['active_attempt_id']}'.",
        }

    # Guard against duplicate delivery after already completed/waiting
    if ar["status"] in {"COMPLETED", "WAITING_FOR_REVIEW"}:
        return {
            "id": ai_id,
            "status": ar["status"],
            "proposed_text": ar["proposed_text"],
            "duplicate_ignored": True,
        }

    ts = now_iso()
    if payload.simulate_error:
        with transaction(conn):
            conn.execute(
                "UPDATE ai_requests SET status = 'FAILED', progress = 100, error_message = ?, updated_at = ? WHERE id = ?",
                (payload.simulate_error, ts, ai_id),
            )
        return {"id": ai_id, "status": "FAILED", "error_message": payload.simulate_error}

    ctx_items = json.loads(ar["context_snapshot_json"] or "[]")
    proposed = payload.proposed_text_override or generate_demo_rewrite(
        ar["selected_text"], ar["instruction"], ctx_items
    )

    with transaction(conn):
        conn.execute(
            """
            UPDATE ai_requests
            SET status = 'WAITING_FOR_REVIEW', progress = 100, proposed_text = ?, error_message = NULL, updated_at = ?
            WHERE id = ?
            """,
            (proposed, ts, ai_id),
        )
    return {
        "id": ai_id,
        "status": "WAITING_FOR_REVIEW",
        "proposed_text": proposed,
        "context_warnings": check_context_staleness(conn, ar["context_snapshot_json"]),
    }


@app.post("/api/ai-requests/{ai_id}/cancel")
def cancel_ai_request(
    ai_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, ar["matter_id"], "ai_rewrite")
    if ar["status"] == "COMPLETED":
        raise HTTPException(status_code=400, detail="Cannot cancel an already applied suggestion.")
    with transaction(conn):
        conn.execute("UPDATE ai_requests SET status = 'CANCELLED', updated_at = ? WHERE id = ?", (now_iso(), ai_id))
    return {"id": ai_id, "status": "CANCELLED"}


@app.post("/api/ai-requests/{ai_id}/retry")
def retry_ai_request(
    ai_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, ar["matter_id"], "ai_rewrite")
    new_num = ar["attempt_number"] + 1
    new_attempt_id = f"att-{new_num}-{uuid.uuid4().hex[:6]}"
    with transaction(conn):
        conn.execute(
            """
            UPDATE ai_requests
            SET attempt_number = ?, active_attempt_id = ?, status = 'RUNNING', progress = 50,
                error_message = NULL, proposed_text = NULL, updated_at = ?
            WHERE id = ?
            """,
            (new_num, new_attempt_id, now_iso(), ai_id),
        )
    return {"id": ai_id, "status": "RUNNING", "attempt_number": new_num, "active_attempt_id": new_attempt_id}


@app.post("/api/ai-requests/{ai_id}/accept")
async def accept_ai_request(
    ai_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar:
        raise HTTPException(status_code=403, detail="Access denied.")
    # 1. Fresh permission check
    ctx = require_matter_access(conn, user, ar["matter_id"], "edit")

    # 2. State checks
    if ar["status"] == "CANCELLED":
        raise HTTPException(status_code=409, detail="Cannot apply a cancelled AI request.")
    if ar["status"] == "COMPLETED":
        return {"status": "COMPLETED", "idempotent_replay": True, "applied_revision_id": ar["applied_revision_id"]}
    if ar["status"] != "WAITING_FOR_REVIEW" or not ar["proposed_text"]:
        raise HTTPException(status_code=400, detail="AI suggestion is not ready for review.")

    # 3. Context staleness check
    ctx_warnings = check_context_staleness(conn, ar["context_snapshot_json"])
    if ctx_warnings:
        raise HTTPException(
            status_code=409,
            detail={"code": "CONTEXT_CHANGED", "message": "Case context changed after request started.", "warnings": ctx_warnings},
        )

    # 4. Version & selection check (prevents DELAYED_RESULT from overwriting newer text)
    br = conn.execute("SELECT * FROM branches WHERE id = ?", (ar["branch_id"],)).fetchone()
    head_rev = conn.execute("SELECT * FROM document_revisions WHERE id = ?", (br["head_revision_id"],)).fetchone()
    blocks = json.loads(head_rev["content_json"])
    target_block = next((b for b in blocks if b["id"] == ar["block_id"]), None)
    current_blk_txt = block_text(target_block) if target_block else ""

    if br["head_revision_id"] != ar["input_revision_id"] and ar["selected_text"] not in current_blk_txt:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_INPUT_VERSION",
                "message": "The document changed while the AI request was running. Cannot overwrite newer text.",
                "current_text": current_blk_txt,
                "expected_selection": ar["selected_text"],
            },
        )
    if br["head_revision_id"] != ar["input_revision_id"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_INPUT_VERSION",
                "message": "Branch advanced to a newer revision. Please request a fresh AI review on the current draft.",
            },
        )
    if not target_block:
        raise HTTPException(status_code=409, detail="Target paragraph no longer exists.")

    updated_blocks = []
    for b in blocks:
        if b["id"] == ar["block_id"]:
            nb = dict(b)
            full = block_text(b)
            if ar["selected_text"] in full:
                new_full = full.replace(ar["selected_text"], ar["proposed_text"], 1)
            else:
                new_full = ar["proposed_text"]
            nb["runs"] = [{"text": new_full, "bold": False, "italic": False}]
            updated_blocks.append(nb)
        else:
            updated_blocks.append(b)

    ts = now_iso()
    new_rev_id = f"rev-{uuid.uuid4().hex[:10]}"
    new_rev_num = head_rev["revision_number"] + 1
    with transaction(conn, immediate=True):
        conn.execute(
            """
            INSERT INTO document_revisions
            (id, document_id, branch_id, revision_number, parent_revision_id, second_parent_revision_id,
             content_json, content_text, content_hash, change_note, author_id, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_rev_id,
                ar["document_id"],
                ar["branch_id"],
                new_rev_num,
                br["head_revision_id"],
                json.dumps(updated_blocks, ensure_ascii=False),
                blocks_to_plain_text(updated_blocks),
                canonical_blocks_hash(updated_blocks),
                f"Applied AI suggestion ({ai_id})",
                user["id"],
                ts,
            ),
        )
        conn.execute("UPDATE branches SET head_revision_id = ? WHERE id = ?", (new_rev_id, ar["branch_id"]))
        conn.execute(
            "UPDATE ai_requests SET status = 'COMPLETED', applied_revision_id = ?, updated_at = ? WHERE id = ?",
            (new_rev_id, ts, ai_id),
        )
        invalidate_stale_approvals(conn, ar["document_id"], ar["branch_id"], "AI suggestion applied to branch.")
        log_audit(
            conn,
            action="AI_SUGGESTION_ACCEPTED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="ai_request",
            target_id=ai_id,
            metadata={"revision_id": new_rev_id},
        )

    await ws_manager.broadcast_room(
        ar["document_id"],
        ar["branch_id"],
        {
            "type": "doc_updated",
            "document_id": ar["document_id"],
            "branch_id": ar["branch_id"],
            "revision_id": new_rev_id,
            "revision_number": new_rev_num,
            "author_id": user["id"],
            "author_name": user["name"],
            "blocks": updated_blocks,
            "updated_at": ts,
        },
    )
    return {"status": "COMPLETED", "applied_revision_id": new_rev_id, "revision_number": new_rev_num, "blocks": updated_blocks}


@app.post("/api/ai-requests/{ai_id}/reject")
def reject_ai_request(
    ai_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, ar["matter_id"], "edit")
    with transaction(conn):
        conn.execute("UPDATE ai_requests SET status = 'CANCELLED', feedback = COALESCE(feedback, 'Rejected by user'), updated_at = ? WHERE id = ?", (now_iso(), ai_id))
    return {"id": ai_id, "status": "CANCELLED"}


@app.post("/api/ai-requests/{ai_id}/undo")
async def undo_ai_request(
    ai_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar or ar["status"] != "COMPLETED" or not ar["applied_revision_id"]:
        raise HTTPException(status_code=400, detail="Only an applied AI suggestion can be undone.")
    require_matter_access(conn, user, ar["matter_id"], "edit")
    res = await restore_revision(
        ar["document_id"],
        ar["branch_id"],
        RestoreRevisionRequest(target_revision_id=ar["input_revision_id"], change_note=f"Undo AI suggestion ({ai_id})"),
        user,
        conn,
    )
    with transaction(conn):
        conn.execute("UPDATE ai_requests SET undo_revision_id = ?, updated_at = ? WHERE id = ?", (res["revision_id"], now_iso(), ai_id))
    return res


@app.post("/api/ai-requests/{ai_id}/feedback")
def feedback_ai_request(
    ai_id: str,
    payload: AIFeedbackRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    ar = conn.execute("SELECT * FROM ai_requests WHERE id = ?", (ai_id,)).fetchone()
    if not ar:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, ar["matter_id"], "read")
    with transaction(conn):
        conn.execute("UPDATE ai_requests SET feedback = ?, updated_at = ? WHERE id = ?", (payload.feedback.strip(), now_iso(), ai_id))
    return {"id": ai_id, "feedback": payload.feedback.strip()}


# ---------------------------------------------------------------------------
# Extra Features: Partner-Approved Certificate & Expiring View-Only Share Links
# ---------------------------------------------------------------------------


@app.get("/api/documents/{document_id}/approved-certificate")
def get_approved_certificate(
    document_id: str,
    branch_id: Optional[str] = None,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "read")
    doc = ctx["document"]
    if branch_id:
        br = conn.execute("SELECT * FROM branches WHERE id = ? AND document_id = ?", (branch_id, document_id)).fetchone()
    else:
        br = conn.execute("SELECT * FROM branches WHERE document_id = ? AND name = 'main'", (document_id,)).fetchone()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found.")

    head_rev_id = br["head_revision_id"]
    # Check if head_rev_id is a merged revision or directly partner-approved
    cert_row = conn.execute(
        """
        SELECT mr.id AS merge_id, mr.created_at AS approved_at, u.name AS partner_name,
               a.preview_hash, r.revision_number, r.content_json, r.content_hash
        FROM merge_records mr
        JOIN approvals a ON a.id = mr.approval_id
        JOIN users u ON u.id = a.approver_id
        JOIN document_revisions r ON r.id = mr.merged_revision_id
        WHERE mr.merged_revision_id = ?
        ORDER BY mr.created_at DESC LIMIT 1
        """,
        (head_rev_id,),
    ).fetchone()

    if not cert_row:
        cert_row = conn.execute(
            """
            SELECT NULL AS merge_id, a.created_at AS approved_at, u.name AS partner_name,
                   a.preview_hash, r.revision_number, r.content_json, r.content_hash
            FROM review_requests rr
            JOIN approvals a ON a.review_request_id = rr.id
            JOIN users u ON u.id = a.approver_id
            JOIN document_revisions r ON r.id = ?
            WHERE rr.target_branch_id = ? AND rr.target_revision_id = ?
              AND a.decision = 'APPROVED' AND a.is_valid = 1
            ORDER BY a.created_at DESC LIMIT 1
            """,
            (head_rev_id, br["id"], head_rev_id),
        ).fetchone()

    if not cert_row:
        raise HTTPException(
            status_code=403,
            detail="This branch revision has not been approved by a Partner yet. Only partner-approved versions can generate a signed certificate.",
        )

    matter_info = conn.execute(
        """
        SELECT m.name AS matter_name, c.name AS client_name, f.name AS firm_name
        FROM matters m
        JOIN clients c ON c.id = m.client_id
        JOIN firms f ON f.id = m.firm_id
        WHERE m.id = ?
        """,
        (ctx["matter"]["id"],),
    ).fetchone()

    return {
        "document_title": doc["title"],
        "branch_name": br["name"],
        "revision_id": head_rev_id,
        "revision_number": cert_row["revision_number"],
        "content_hash": cert_row["content_hash"],
        "preview_hash": cert_row["preview_hash"],
        "partner_name": cert_row["partner_name"],
        "approved_at": cert_row["approved_at"],
        "matter_name": matter_info["matter_name"],
        "client_name": matter_info["client_name"],
        "firm_name": matter_info["firm_name"],
        "blocks": json.loads(cert_row["content_json"]),
    }


@app.post("/api/documents/{document_id}/share-links")
def create_share_link(
    document_id: str,
    payload: ShareLinkCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    ctx = require_document_access(conn, user, document_id, "approve")
    rev = conn.execute(
        "SELECT id, revision_number FROM document_revisions WHERE id = ? AND document_id = ?",
        (payload.revision_id, document_id),
    ).fetchone()
    if not rev:
        raise HTTPException(status_code=404, detail="Revision not found.")

    raw_token = secrets.token_urlsafe(24)
    link_id = f"shr-{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=max(1, min(720, payload.expires_in_hours)))

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO share_links
            (id, matter_id, document_id, revision_id, label, token_hash, created_by, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                link_id,
                ctx["matter"]["id"],
                document_id,
                rev["id"],
                payload.label.strip() or "Client Review Copy",
                hash_token(raw_token),
                user["id"],
                expires.isoformat(),
                now.isoformat(),
            ),
        )
        log_audit(
            conn,
            action="SHARE_LINK_CREATED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=ctx["matter"]["id"],
            target_type="share_link",
            target_id=link_id,
            metadata={"document_id": document_id, "revision_id": rev["id"], "expires_at": expires.isoformat()},
        )
    return {
        "id": link_id,
        "token": raw_token,
        "label": payload.label.strip() or "Client Review Copy",
        "revision_id": rev["id"],
        "revision_number": rev["revision_number"],
        "expires_at": expires.isoformat(),
    }


@app.get("/api/matters/{matter_id}/share-links")
def list_share_links(
    matter_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    require_matter_access(conn, user, matter_id, "read")
    rows = conn.execute(
        """
        SELECT sl.id, sl.document_id, sl.revision_id, sl.label, sl.expires_at, sl.revoked_at, sl.created_at,
               d.title AS document_title, r.revision_number, u.name AS created_by_name
        FROM share_links sl
        JOIN documents d ON d.id = sl.document_id
        JOIN document_revisions r ON r.id = sl.revision_id
        JOIN users u ON u.id = sl.created_by
        WHERE sl.matter_id = ?
        ORDER BY sl.created_at DESC
        """,
        (matter_id,),
    ).fetchall()
    return [dict(r) for r in rows]


@app.delete("/api/share-links/{link_id}")
def revoke_share_link(
    link_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    row = conn.execute("SELECT * FROM share_links WHERE id = ?", (link_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Access denied.")
    require_matter_access(conn, user, row["matter_id"], "approve")
    with transaction(conn):
        conn.execute("UPDATE share_links SET revoked_at = ? WHERE id = ?", (now_iso(), link_id))
        log_audit(
            conn,
            action="SHARE_LINK_REVOKED",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=row["matter_id"],
            target_type="share_link",
            target_id=link_id,
        )
    return {"id": link_id, "status": "revoked"}


@app.get("/api/share/{token}")
def view_shared_document(
    token: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT sl.*, d.title AS document_title, r.revision_number, r.content_json, r.content_hash,
               m.name AS matter_name, c.name AS client_name, f.name AS firm_name
        FROM share_links sl
        JOIN documents d ON d.id = sl.document_id
        JOIN document_revisions r ON r.id = sl.revision_id
        JOIN matters m ON m.id = sl.matter_id
        JOIN clients c ON c.id = m.client_id
        JOIN firms f ON f.id = m.firm_id
        WHERE sl.token_hash = ?
        """,
        (hash_token(token.strip()),),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Share link is invalid.")
    if row["revoked_at"] is not None:
        raise HTTPException(status_code=403, detail="Share link has been revoked.")
    if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=403, detail="Share link has expired.")

    # Return strictly read-only content for this specific revision (zero internal comments/AI/other docs)
    return {
        "label": row["label"],
        "document_title": row["document_title"],
        "revision_number": row["revision_number"],
        "content_hash": row["content_hash"],
        "matter_name": row["matter_name"],
        "client_name": row["client_name"],
        "firm_name": row["firm_name"],
        "expires_at": row["expires_at"],
        "blocks": json.loads(row["content_json"]),
    }


# ---------------------------------------------------------------------------
# Task 03: Real-time WebSocket Endpoint
# ---------------------------------------------------------------------------


@app.websocket("/ws/documents/{document_id}/branches/{branch_id}")
async def document_websocket(
    websocket: WebSocket,
    document_id: str,
    branch_id: str,
    token: str = Query(""),
) -> None:
    conn = get_connection()
    try:
        user = authenticate_token(conn, token)
        if not user:
            await websocket.close(code=4001, reason="Authentication failed")
            return
        try:
            ctx = require_document_access(conn, user, document_id, "read")
        except HTTPException:
            await websocket.close(code=4003, reason="Access denied")
            return

        matter_id = ctx["matter"]["id"]
        await ws_manager.connect(websocket, document_id, branch_id, matter_id, user)

        while True:
            raw = await websocket.receive_text()
            # Re-verify current access on every incoming frame
            try:
                require_document_access(conn, user, document_id, "read")
            except HTTPException:
                await websocket.send_text(json.dumps({"type": "access_revoked", "matter_id": matter_id}))
                await websocket.close(code=4003, reason="Access revoked")
                break

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            if msg.get("type") == "ping":
                await websocket.send_text(json.dumps({"type": "pong", "ts": msg.get("ts")}))
            elif msg.get("type") == "cursor":
                await ws_manager.broadcast_room(
                    document_id,
                    branch_id,
                    {
                        "type": "cursor",
                        "user_id": user["id"],
                        "user_name": user["name"],
                        "block_id": msg.get("block_id"),
                    },
                )
            elif msg.get("type") == "typing_preview":
                await ws_manager.broadcast_room(
                    document_id,
                    branch_id,
                    {
                        "type": "peer_typing",
                        "user_id": user["id"],
                        "user_name": user["name"],
                        "block_id": msg.get("block_id"),
                        "preview_text": (msg.get("preview_text") or "")[:600],
                    },
                )
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket, document_id, branch_id)
        await ws_manager.broadcast_presence(document_id, branch_id)
        conn.close()
