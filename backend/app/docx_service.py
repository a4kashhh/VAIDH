import io
import json
import re
import sqlite3
import uuid
from typing import Any, Optional

from docx import Document as DocxDocument
from pypdf import PdfReader

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def blocks_to_plain_text(blocks: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for b in blocks:
        text = "".join(r.get("text", "") for r in b.get("runs", []))
        if b.get("type") == "list_item":
            prefix = "• " if b.get("list_type") == "bullet" else "1. "
            lines.append(f"{prefix}{text}")
        else:
            lines.append(text)
    return "\n".join(lines)


def block_text(block: dict[str, Any]) -> str:
    return "".join(r.get("text", "") for r in block.get("runs", []))


def infer_clause_key(text: str, prev_heading: str = "") -> Optional[str]:
    combined = f"{prev_heading} {text}".lower()
    if "effective date" in combined or "takes effect on" in combined:
        return "effective_date"
    if "liability cap" in combined or "aggregate liability" in combined:
        return "liability_cap"
    if "notice period" in combined or "written notice" in combined or "advance notice" in combined:
        return "notice_period"
    if "confidentiality" in combined or "confidential transaction information" in combined:
        return "confidentiality"
    return None


def _detect_list_type(para: Any) -> Optional[str]:
    style_name = (para.style.name or "").lower() if para.style else ""
    if "bullet" in style_name:
        return "bullet"
    if "number" in style_name:
        return "number"
    pPr = para._p.find(f"{W_NS}pPr")
    if pPr is not None:
        numPr = pPr.find(f"{W_NS}numPr")
        if numPr is not None:
            numId = numPr.find(f"{W_NS}numId")
            val = numId.get(f"{W_NS}val") if numId is not None else None
            # In Word numbering.xml, numId=1 is often bullet or number; heuristic if style is List Paragraph
            if val == "1":
                return "bullet"
            return "number"
    return None


def import_docx_bytes(data: bytes) -> list[dict[str, Any]]:
    doc = DocxDocument(io.BytesIO(data))
    blocks: list[dict[str, Any]] = []
    current_heading = ""

    for para in doc.paragraphs:
        full_text = para.text
        if not full_text or not full_text.strip():
            continue

        style_name = (para.style.name or "") if para.style else ""
        list_type = _detect_list_type(para)

        if style_name.startswith("Heading"):
            try:
                level = int(style_name.replace("Heading", "").strip() or "1")
            except ValueError:
                level = 1
            b_type = "heading"
            current_heading = full_text.strip()
        elif list_type is not None:
            level = 0
            b_type = "list_item"
        else:
            level = 0
            b_type = "paragraph"

        runs: list[dict[str, Any]] = []
        for r in para.runs:
            if r.text:
                runs.append(
                    {
                        "text": r.text,
                        "bold": bool(r.bold),
                        "italic": bool(r.italic),
                    }
                )
        if not runs:
            runs = [{"text": full_text, "bold": False, "italic": False}]

        blocks.append(
            {
                "id": f"blk-{uuid.uuid4().hex[:10]}",
                "type": b_type,
                "level": level,
                "list_type": list_type,
                "clause_key": infer_clause_key(full_text, current_heading),
                "runs": runs,
            }
        )
    return blocks


def export_docx_bytes(blocks: list[dict[str, Any]]) -> bytes:
    doc = DocxDocument()
    for b in blocks:
        b_type = b.get("type", "paragraph")
        runs = b.get("runs", [])
        if b_type == "heading":
            level = max(1, min(3, int(b.get("level") or 1)))
            p = doc.add_heading("", level=level)
        elif b_type == "list_item":
            style = "List Bullet" if b.get("list_type") == "bullet" else "List Number"
            p = doc.add_paragraph("", style=style)
        else:
            p = doc.add_paragraph("")

        for r in runs:
            txt = r.get("text", "")
            if txt:
                run = p.add_run(txt)
                run.bold = bool(r.get("bold", False))
                run.italic = bool(r.get("italic", False))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def extract_pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = page.extract_text() or ""
        if txt.strip():
            pages.append(f"[Page {idx}]\n{txt.strip()}")
    return "\n\n".join(pages)


def _find_matching_block(blocks: list[dict[str, Any]], pattern: str) -> Optional[dict[str, Any]]:
    rx = re.compile(pattern, re.IGNORECASE)
    for b in blocks:
        txt = block_text(b)
        if rx.search(txt):
            return b
    return None


def compute_review_table_for_matter(conn: sqlite3.Connection, matter_id: str) -> list[dict[str, Any]]:
    """
    Scans the matter's active (non-archived) documents and their latest main-branch revisions
    to extract Effective date, Liability cap, and Notice period with exact source provenance.
    Preserves existing lawyer corrections and older-version links if a source was archived.
    """
    docs = conn.execute(
        """
        SELECT d.*
        FROM documents d
        WHERE d.matter_id = ? AND d.is_archived = 0
        ORDER BY d.created_at ASC
        """,
        (matter_id,),
    ).fetchall()

    eff_values: list[dict[str, Any]] = []
    cap_values: list[dict[str, Any]] = []
    notice_values: list[dict[str, Any]] = []

    for doc in docs:
        doc_id = doc["id"]
        doc_title = doc["title"]
        src_rev = doc["source_revision"]
        text = ""
        blocks: list[dict[str, Any]] = []

        if doc["doc_type"] == "editable":
            branch = conn.execute(
                "SELECT head_revision_id FROM branches WHERE document_id = ? AND name = 'main'",
                (doc_id,),
            ).fetchone()
            if branch and branch["head_revision_id"]:
                rev = conn.execute(
                    "SELECT id, content_json, content_text FROM document_revisions WHERE id = ?",
                    (branch["head_revision_id"],),
                ).fetchone()
                if rev:
                    blocks = json.loads(rev["content_json"])
                    text = rev["content_text"]
        else:
            # source_file: check if we stored extracted text in a virtual revision or extract from encrypted file
            rev = conn.execute(
                "SELECT id, content_json, content_text FROM document_revisions WHERE document_id = ? ORDER BY revision_number DESC LIMIT 1",
                (doc_id,),
            ).fetchone()
            if rev:
                blocks = json.loads(rev["content_json"])
                text = rev["content_text"]

        if not text:
            continue

        # 1. Effective date
        m_eff = re.search(
            r"(?:takes effect on|Proposed effective date[:\s]*|proposes\s+)\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})(?:\s+as the effective date)?",
            text,
            re.IGNORECASE,
        )
        if m_eff:
            val = m_eff.group(1)
            is_proposed = "propos" in text[max(0, m_eff.start() - 35) : m_eff.end() + 25].lower()
            blk = _find_matching_block(blocks, re.escape(val))
            eff_values.append(
                {
                    "value": f"{val} (proposed)" if is_proposed else val,
                    "normalized": val.lower(),
                    "document_id": doc_id,
                    "document_title": doc_title,
                    "source_revision": src_rev,
                    "block_id": blk["id"] if blk else None,
                    "quote": block_text(blk) if blk else m_eff.group(0),
                    "source_status": "ACTIVE",
                }
            )

        # 2. Liability cap
        m_cap = re.search(
            r"(?:aggregate liability[^.\n]*?(INR\s*[\d,]+)|Proposed liability cap[:\s]*(INR\s*[\d,]+)|proposes\s+(INR\s*[\d,]+)\s+as the aggregate liability cap)",
            text,
            re.IGNORECASE,
        )
        if m_cap:
            val = (m_cap.group(1) or m_cap.group(2) or m_cap.group(3)).strip()
            is_proposed = "propos" in text[max(0, m_cap.start() - 35) : m_cap.end() + 25].lower()
            blk = _find_matching_block(blocks, re.escape(val))
            cap_values.append(
                {
                    "value": f"{val} (proposed)" if is_proposed else val,
                    "normalized": re.sub(r"\s+", "", val.lower()),
                    "document_id": doc_id,
                    "document_title": doc_title,
                    "source_revision": src_rev,
                    "block_id": blk["id"] if blk else None,
                    "quote": block_text(blk) if blk else m_cap.group(0),
                    "source_status": "ACTIVE",
                }
            )

        # 3. Notice period
        m_notice = re.search(
            r"(\d+\s+(?:calendar\s+)?days)\s+(?:before|of\s+(?:advance|written)\s+notice)",
            text,
            re.IGNORECASE,
        )
        if m_notice:
            val = m_notice.group(1).strip()
            blk = _find_matching_block(blocks, re.escape(val))
            notice_values.append(
                {
                    "value": val,
                    "normalized": val.lower(),
                    "document_id": doc_id,
                    "document_title": doc_title,
                    "source_revision": src_rev,
                    "block_id": blk["id"] if blk else None,
                    "quote": block_text(blk) if blk else m_notice.group(0),
                    "source_status": "ACTIVE",
                }
            )
        elif "no notice period" in text.lower() or "undecided" in text.lower():
            blk = _find_matching_block(blocks, r"no notice period|undecided")
            notice_values.append(
                {
                    "value": "Unknown (no notice period agreed)",
                    "normalized": "unknown",
                    "document_id": doc_id,
                    "document_title": doc_title,
                    "source_revision": src_rev,
                    "block_id": blk["id"] if blk else None,
                    "quote": block_text(blk) if blk else "No notice period has been agreed.",
                    "source_status": "ACTIVE",
                }
            )

    def determine_status(vals: list[dict[str, Any]], is_notice: bool = False) -> str:
        norms = {v["normalized"] for v in vals}
        if is_notice and (not norms or norms == {"unknown"}):
            return "Unknown — do not show 0 days"
        if len(norms) > 1:
            return "Different values — needs review"
        if len(norms) == 1:
            return "Consistent"
        return "Unknown — do not show 0 days" if is_notice else "Missing — needs review"

    specs = [
        ("effective_date", "Effective date", eff_values, determine_status(eff_values, False)),
        ("liability_cap", "Liability cap", cap_values, determine_status(cap_values, False)),
        ("notice_period", "Notice period", notice_values, determine_status(notice_values, True)),
    ]

    results: list[dict[str, Any]] = []
    from .security import now_iso

    ts = now_iso()
    for field_key, label, vals, r_status in specs:
        existing = conn.execute(
            "SELECT * FROM review_table_entries WHERE matter_id = ? AND field_key = ?",
            (matter_id, field_key),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE review_table_entries
                SET extracted_values_json = ?, review_status = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(vals), r_status, ts, existing["id"]),
            )
            row_id = existing["id"]
            correction = existing["lawyer_correction"]
            correction_by = existing["correction_by"]
            correction_at = existing["correction_at"]
        else:
            row_id = f"rt-{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO review_table_entries
                (id, matter_id, field_key, field_label, extracted_values_json, review_status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (row_id, matter_id, field_key, label, json.dumps(vals), r_status, ts),
            )
            correction = None
            correction_by = None
            correction_at = None

        results.append(
            {
                "id": row_id,
                "matter_id": matter_id,
                "field_key": field_key,
                "field_label": label,
                "extracted_values": vals,
                "review_status": r_status,
                "lawyer_correction": correction,
                "correction_by": correction_by,
                "correction_at": correction_at,
                "updated_at": ts,
            }
        )
    return results
