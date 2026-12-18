import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request, status

from .config import MASTER_KEY_PATH, STORAGE_DIR
from .database import get_connection

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "partner": {
        "read",
        "download",
        "upload",
        "folder_manage",
        "edit",
        "comment",
        "resolve_comment",
        "branch",
        "request_review",
        "approve",
        "merge",
        "manage_members",
        "invite",
        "ai_rewrite",
        "ai_context_manage",
    },
    "editor": {
        "read",
        "download",
        "upload",
        "folder_manage",
        "edit",
        "comment",
        "resolve_comment",
        "branch",
        "request_review",
        "ai_rewrite",
        "ai_context_manage",
    },
    "invited_reviewer": {
        "read",
        "download",
        "comment",
        "resolve_comment",
    },
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000)
    return f"{salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def get_master_fernet() -> Fernet:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    env_key = os.getenv("VAIDH_MASTER_KEY")
    if env_key:
        return Fernet(env_key.encode("utf-8"))
    if MASTER_KEY_PATH.exists():
        key = MASTER_KEY_PATH.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        MASTER_KEY_PATH.write_bytes(key)
        try:
            os.chmod(MASTER_KEY_PATH, 0o600)
        except OSError:
            pass
    return Fernet(key)


def generate_matter_dek() -> str:
    dek = Fernet.generate_key()
    return get_master_fernet().encrypt(dek).decode("utf-8")


def unwrap_matter_fernet(encrypted_dek: str) -> Fernet:
    dek = get_master_fernet().decrypt(encrypted_dek.encode("utf-8"))
    return Fernet(dek)


def encrypt_matter_bytes(encrypted_dek: str, plaintext: bytes) -> bytes:
    return unwrap_matter_fernet(encrypted_dek).encrypt(plaintext)


def decrypt_matter_bytes(encrypted_dek: str, ciphertext: bytes) -> bytes:
    return unwrap_matter_fernet(encrypted_dek).decrypt(ciphertext)


def log_audit(
    conn: sqlite3.Connection,
    action: str,
    user_id: Optional[str] = None,
    firm_id: Optional[str] = None,
    matter_id: Optional[str] = None,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (id, firm_id, matter_id, user_id, action, target_type, target_id, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            firm_id,
            matter_id,
            user_id,
            action,
            target_type,
            target_id,
            json.dumps(metadata or {}),
            now_iso(),
        ),
    )


def get_db() -> sqlite3.Connection:
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def authenticate_token(conn: sqlite3.Connection, token: str) -> Optional[dict[str, Any]]:
    if not token:
        return None
    row = conn.execute(
        """
        SELECT s.id AS session_id, s.expires_at, s.revoked_at,
               u.id, u.firm_id, u.name, u.email, u.global_role, f.name AS firm_name
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        JOIN firms f ON f.id = u.firm_id
        WHERE s.token_hash = ?
        """,
        (hash_token(token),),
    ).fetchone()
    if not row:
        return None
    if row["revoked_at"] is not None:
        return None
    if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        return None
    return dict(row)


def extract_bearer_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    token_q = request.query_params.get("token")
    if token_q:
        return token_q.strip()
    return None


def get_current_user(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    token = extract_bearer_token(request)
    user = authenticate_token(conn, token or "")
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required or session expired.",
        )
    return user


def require_matter_access(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    matter_id: str,
    required_permission: str = "read",
) -> dict[str, Any]:
    matter = conn.execute(
        "SELECT id, firm_id, client_id, name, encrypted_dek FROM matters WHERE id = ?",
        (matter_id,),
    ).fetchone()
    if not matter:
        # Generic 403/404 without leaking private info
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    # Enforce firm membership AND explicit matter membership
    if matter["firm_id"] != user["firm_id"]:
        log_audit(
            conn,
            action="ACCESS_DENIED_CROSS_FIRM",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="matter",
            target_id=matter_id,
            metadata={"required_permission": required_permission},
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    membership = conn.execute(
        "SELECT role FROM matter_memberships WHERE user_id = ? AND matter_id = ?",
        (user["id"], matter_id),
    ).fetchone()
    if not membership:
        log_audit(
            conn,
            action="ACCESS_DENIED_NO_MATTER_MEMBERSHIP",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="matter",
            target_id=matter_id,
            metadata={"required_permission": required_permission},
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    role = membership["role"]
    allowed = ROLE_PERMISSIONS.get(role, set())
    if required_permission not in allowed:
        log_audit(
            conn,
            action="ACCESS_DENIED_INSUFFICIENT_ROLE",
            user_id=user["id"],
            firm_id=user["firm_id"],
            matter_id=matter_id,
            target_type="matter",
            target_id=matter_id,
            metadata={"role": role, "required_permission": required_permission},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role}' cannot perform '{required_permission}'.",
        )

    return {
        "matter": dict(matter),
        "role": role,
        "permissions": sorted(allowed),
    }


def require_document_access(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    document_id: str,
    required_permission: str = "read",
) -> dict[str, Any]:
    doc = conn.execute(
        "SELECT * FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if not doc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    ctx = require_matter_access(conn, user, doc["matter_id"], required_permission)
    ctx["document"] = dict(doc)
    return ctx


def create_session(conn: sqlite3.Connection, user_id: str, ttl_hours: int = 72) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=ttl_hours)
    conn.execute(
        """
        INSERT INTO sessions (id, user_id, token_hash, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            user_id,
            hash_token(raw_token),
            now.isoformat(),
            expires.isoformat(),
        ),
    )
    return raw_token
