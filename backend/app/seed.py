import argparse
import hashlib
import json
import mimetypes
import shutil
import uuid
from pathlib import Path

from .config import DB_PATH, FILES_DIR, SAMPLE_DATA_DIR, STORAGE_DIR
from .database import get_connection, init_db, transaction
from .docx_service import (
    blocks_to_plain_text,
    compute_review_table_for_matter,
    extract_pdf_text,
    import_docx_bytes,
)
from .merge_engine import canonical_blocks_hash
from .security import (
    encrypt_matter_bytes,
    generate_matter_dek,
    hash_password,
    log_audit,
    now_iso,
)

# Deterministic local test passwords for all 5 test accounts (documented in README)
DEFAULT_TEST_PASSWORD = "VaidhTest@2026"

# Held back for the Task 02 source-replacement check
HELD_BACK_FILENAMES = {"07_acquisition_agreement_v2.docx"}


def reset_and_seed(sample_dir: Path = SAMPLE_DATA_DIR, db_path: Path = DB_PATH, files_dir: Path = FILES_DIR) -> dict:
    if db_path.exists():
        db_path.unlink()
    for suffix in ("-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()
    if files_dir.exists():
        shutil.rmtree(files_dir)
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    files_dir.mkdir(parents=True, exist_ok=True)

    init_db(db_path)

    seed_data = json.loads((sample_dir / "seed_data.json").read_text(encoding="utf-8"))
    manifest = json.loads((sample_dir / "source_manifest.json").read_text(encoding="utf-8"))

    conn = get_connection(db_path)
    ts = now_iso()
    try:
        with transaction(conn, immediate=True):
            # 1. Firms
            for firm in seed_data["firms"]:
                conn.execute(
                    "INSERT INTO firms (id, name, created_at) VALUES (?, ?, ?)",
                    (firm["id"], firm["name"], ts),
                )

            # 2. Clients
            for client in seed_data["clients"]:
                conn.execute(
                    "INSERT INTO clients (id, firm_id, name, created_at) VALUES (?, ?, ?, ?)",
                    (client["id"], client["firm_id"], client["name"], ts),
                )

            # 3. Users (insert before folders so created_by FK is satisfied)
            pw_hash = hash_password(DEFAULT_TEST_PASSWORD)
            for user in seed_data["users"]:
                conn.execute(
                    """
                    INSERT INTO users (id, firm_id, name, email, password_hash, global_role, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user["id"], user["firm_id"], user["name"], user["email"], pw_hash, user["role"], ts),
                )

            # 4. Matters (with per-matter encrypted DEKs) and root folders
            matter_deks: dict[str, str] = {}
            for matter in seed_data["matters"]:
                dek = generate_matter_dek()
                matter_deks[matter["id"]] = dek
                conn.execute(
                    "INSERT INTO matters (id, firm_id, client_id, name, encrypted_dek, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (matter["id"], matter["firm_id"], matter["client_id"], matter["name"], dek, ts),
                )
                owner_id = "B-MEMBER" if matter["firm_id"] == "FIRM-B" else "A-PARTNER"
                conn.execute(
                    "INSERT INTO folders (id, matter_id, parent_folder_id, name, created_by, created_at) VALUES (?, ?, NULL, ?, ?, ?)",
                    (f"fld-{matter['id'].lower()}-root", matter["id"], "Case Documents", owner_id, ts),
                )

            # 5. Matter memberships
            for mem in seed_data["matter_memberships"]:
                conn.execute(
                    """
                    INSERT INTO matter_memberships (user_id, matter_id, role, added_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (mem["user_id"], mem["matter_id"], mem["role"], ts),
                )

            # 6. Import starting documents from source_manifest.json
            imported_docs = []
            for entry in manifest["logical_source_revisions"]:
                rel_path = entry["files"][0]["path"]
                filename = Path(rel_path).name
                if filename in HELD_BACK_FILENAMES:
                    continue

                file_path = sample_dir / rel_path
                raw_bytes = file_path.read_bytes()
                sha = hashlib.sha256(raw_bytes).hexdigest()
                matter_id = entry["matter_id"]
                dek = matter_deks[matter_id]

                # Encrypt private file on disk
                doc_id = f"doc-{entry['source_id'].lower()}-v{entry['source_revision']}"
                enc_filename = f"{doc_id}.enc"
                (files_dir / enc_filename).write_bytes(encrypt_matter_bytes(dek, raw_bytes))

                ext = file_path.suffix.lower()
                mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
                is_docx = ext == ".docx"
                # Make DOCX files editable (with branches & revisions), PDFs source_file (with extracted text revision for search/review)
                doc_type = "editable" if is_docx else "source_file"
                owner_id = "B-MEMBER" if entry["firm_id"] == "FIRM-B" else "A-PARTNER"
                folder_id = f"fld-{matter_id.lower()}-root"

                conn.execute(
                    """
                    INSERT INTO documents
                    (id, matter_id, folder_id, title, doc_type, mime_type, original_filename,
                     logical_source_id, source_revision, replaces_document_id, is_archived,
                     file_sha256, encrypted_file_path, file_size, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        matter_id,
                        folder_id,
                        filename,
                        doc_type,
                        mime,
                        filename,
                        entry["source_id"],
                        entry["source_revision"],
                        sha,
                        enc_filename,
                        len(raw_bytes),
                        owner_id,
                        ts,
                        ts,
                    ),
                )

                if is_docx:
                    blocks = import_docx_bytes(raw_bytes)
                else:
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

                plain_text = blocks_to_plain_text(blocks)
                c_hash = canonical_blocks_hash(blocks)
                branch_id = f"br-{doc_id}-main"
                rev_id = f"rev-{doc_id}-1"

                conn.execute(
                    """
                    INSERT INTO branches (id, document_id, name, base_revision_id, head_revision_id, created_by, created_at)
                    VALUES (?, ?, 'main', NULL, NULL, ?, ?)
                    """,
                    (branch_id, doc_id, owner_id, ts),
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
                        plain_text,
                        c_hash,
                        f"Initial import of {filename}",
                        owner_id,
                        ts,
                    ),
                )
                conn.execute(
                    "UPDATE branches SET base_revision_id = ?, head_revision_id = ? WHERE id = ?",
                    (rev_id, rev_id, branch_id),
                )
                imported_docs.append(doc_id)

            # 7. Seed case-specific AI contexts (kept strictly isolated per matter)
            conn.execute(
                """
                INSERT INTO case_contexts (id, matter_id, title, content, source_document_id, source_label, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ctx-sahyadri-1",
                    "A-ACQ-001",
                    "Client Instruction (18 June 2027)",
                    "Preserve the confidentiality clause. Partner Maya Sen must approve the final liability cap. Keep English and Hindi text.",
                    "doc-src-client-note-v1",
                    "03_bilingual_client_note.docx",
                    "A-PARTNER",
                    ts,
                    ts,
                ),
            )
            conn.execute(
                """
                INSERT INTO case_contexts (id, matter_id, title, content, source_document_id, source_label, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ctx-malabar-1",
                    "B-MATTER-001",
                    "Malabar Private Ceiling",
                    "Internal price-review ceiling: INR 2,10,000 per batch (Iyer & Menon confidential).",
                    "doc-src-malabar-agreement-v1",
                    "09_malabar_supplier_agreement.docx",
                    "B-MEMBER",
                    ts,
                    ts,
                ),
            )

            # 8. Compute Review Table for A-ACQ-001
            compute_review_table_for_matter(conn, "A-ACQ-001")

            log_audit(
                conn,
                action="SYSTEM_SEED_RESET",
                metadata={"imported_documents": imported_docs},
            )

        return {
            "status": "ok",
            "imported_documents": len(imported_docs),
            "db_path": str(db_path),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reset and seed the Vaidh Legal Workspace database.")
    parser.parse_args()
    result = reset_and_seed()
    print(json.dumps(result, indent=2))
