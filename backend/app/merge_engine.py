import hashlib
import json
import sqlite3
import uuid
from collections import deque
from typing import Any, Optional

from .docx_service import block_text, blocks_to_plain_text


def canonical_blocks_hash(blocks: list[dict[str, Any]]) -> str:
    payload = json.dumps(blocks, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def find_lca_revision(
    conn: sqlite3.Connection,
    rev_a_id: str,
    rev_b_id: str,
) -> Optional[str]:
    """
    BFS over the revision DAG (parent_revision_id + second_parent_revision_id)
    to find the nearest common ancestor of rev_a_id and rev_b_id.
    """
    def ancestors_with_dist(start_id: str) -> dict[str, int]:
        dist: dict[str, int] = {}
        q: deque[tuple[str, int]] = deque([(start_id, 0)])
        while q:
            rid, d = q.popleft()
            if rid in dist:
                continue
            dist[rid] = d
            row = conn.execute(
                "SELECT parent_revision_id, second_parent_revision_id FROM document_revisions WHERE id = ?",
                (rid,),
            ).fetchone()
            if row:
                if row["parent_revision_id"]:
                    q.append((row["parent_revision_id"], d + 1))
                if row["second_parent_revision_id"]:
                    q.append((row["second_parent_revision_id"], d + 1))
        return dist

    anc_a = ancestors_with_dist(rev_a_id)
    anc_b = ancestors_with_dist(rev_b_id)
    common = set(anc_a.keys()) & set(anc_b.keys())
    if not common:
        return None
    return min(common, key=lambda r: anc_a[r] + anc_b[r])


def _block_signature(block: dict[str, Any]) -> str:
    return json.dumps(
        {
            "type": block.get("type"),
            "level": block.get("level"),
            "list_type": block.get("list_type"),
            "text": block_text(block),
            "runs": block.get("runs", []),
        },
        sort_keys=True,
        ensure_ascii=False,
    )


def compute_three_way_merge(
    base_blocks: list[dict[str, Any]],
    source_blocks: list[dict[str, Any]],
    target_blocks: list[dict[str, Any]],
    resolutions: Optional[dict[str, dict[str, Any]]] = None,
    open_comments_by_block: Optional[dict[str, list[dict[str, Any]]]] = None,
) -> dict[str, Any]:
    """
    Performs a clause/block-level 3-way merge using block IDs.
    Returns merged preview blocks, conflict items, auto-merged summary, and preview_hash.
    """
    resolutions = resolutions or {}
    open_comments_by_block = open_comments_by_block or {}

    base_map = {b["id"]: b for b in base_blocks}
    source_map = {b["id"]: b for b in source_blocks}
    target_map = {b["id"]: b for b in target_blocks}

    # Build ordered list of block IDs: start with target order, then insert new source-only blocks
    ordered_ids: list[str] = []
    seen: set[str] = set()

    for b in target_blocks:
        if b["id"] not in seen:
            ordered_ids.append(b["id"])
            seen.add(b["id"])

    for idx, b in enumerate(source_blocks):
        if b["id"] not in seen:
            # Try to place after previous source block if present in ordered_ids
            inserted = False
            if idx > 0:
                prev_id = source_blocks[idx - 1]["id"]
                if prev_id in ordered_ids:
                    pos = ordered_ids.index(prev_id) + 1
                    ordered_ids.insert(pos, b["id"])
                    inserted = True
            if not inserted:
                ordered_ids.append(b["id"])
            seen.add(b["id"])

    # Also include any base blocks deleted on one side if the other side modified them
    for b in base_blocks:
        if b["id"] not in seen:
            ordered_ids.append(b["id"])
            seen.add(b["id"])

    merged_blocks: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    changes_summary: list[dict[str, Any]] = []

    for bid in ordered_ids:
        b_base = base_map.get(bid)
        b_src = source_map.get(bid)
        b_tgt = target_map.get(bid)

        s_base = _block_signature(b_base) if b_base else None
        s_src = _block_signature(b_src) if b_src else None
        s_tgt = _block_signature(b_tgt) if b_tgt else None

        comments = open_comments_by_block.get(bid, [])

        if s_src == s_tgt:
            # Both unchanged or made identical change (or both deleted)
            if b_src is not None:
                merged_blocks.append(b_src)
            continue

        if s_src == s_base and s_tgt != s_base:
            # Only target changed
            if b_tgt is not None:
                merged_blocks.append(b_tgt)
            changes_summary.append({"block_id": bid, "action": "KEPT_TARGET", "text": block_text(b_tgt) if b_tgt else "[Deleted]"})
            continue

        if s_tgt == s_base and s_src != s_base:
            # Only source changed
            if b_src is not None:
                merged_blocks.append(b_src)
            changes_summary.append({"block_id": bid, "action": "KEPT_SOURCE", "text": block_text(b_src) if b_src else "[Deleted]"})
            continue

        # Conflict: both sides changed differently (or one modified and one deleted)
        res = resolutions.get(bid)
        conflict_entry = {
            "block_id": bid,
            "base_text": block_text(b_base) if b_base else None,
            "source_text": block_text(b_src) if b_src else "[Deleted on source]",
            "target_text": block_text(b_tgt) if b_tgt else "[Deleted on target]",
            "open_comments": comments,
            "resolved": False,
            "resolution": res,
        }

        if res and res.get("choice") in ("source", "target", "custom"):
            choice = res["choice"]
            if choice == "source":
                if b_src is not None:
                    merged_blocks.append(b_src)
                conflict_entry["resolved"] = True
            elif choice == "target":
                if b_tgt is not None:
                    merged_blocks.append(b_tgt)
                conflict_entry["resolved"] = True
            elif choice == "custom":
                custom_text = (res.get("custom_text") or "").strip()
                template = b_src or b_tgt or b_base or {"type": "paragraph", "level": 0, "list_type": None, "clause_key": None}
                if custom_text:
                    merged_blocks.append(
                        {
                            "id": bid,
                            "type": template.get("type", "paragraph"),
                            "level": template.get("level", 0),
                            "list_type": template.get("list_type"),
                            "clause_key": template.get("clause_key"),
                            "runs": [{"text": custom_text, "bold": False, "italic": False}],
                        }
                    )
                    conflict_entry["resolved"] = True
        else:
            # Unresolved conflict: keep target block in preview as placeholder until resolved
            if b_tgt is not None:
                merged_blocks.append(b_tgt)
            elif b_src is not None:
                merged_blocks.append(b_src)

        conflicts.append(conflict_entry)

    unresolved_count = sum(1 for c in conflicts if not c["resolved"])
    p_hash = canonical_blocks_hash(merged_blocks)
    return {
        "preview_blocks": merged_blocks,
        "preview_text": blocks_to_plain_text(merged_blocks),
        "preview_hash": p_hash,
        "conflicts": conflicts,
        "unresolved_count": unresolved_count,
        "changes_summary": changes_summary,
    }


def invalidate_stale_approvals(
    conn: sqlite3.Connection,
    document_id: str,
    branch_id: str,
    reason: str,
) -> None:
    """
    Whenever a branch advances to a new revision, invalidate any open/unused
    approvals that referenced that branch so old approvals can never merge new edits.
    """
    reviews = conn.execute(
        """
        SELECT id FROM review_requests
        WHERE document_id = ?
          AND (source_branch_id = ? OR target_branch_id = ?)
          AND status IN ('DRAFT', 'IN_REVIEW', 'APPROVED')
        """,
        (document_id, branch_id, branch_id),
    ).fetchall()
    for r in reviews:
        conn.execute(
            """
            UPDATE approvals
            SET is_valid = 0, invalidated_reason = ?
            WHERE review_request_id = ? AND is_valid = 1 AND consumed_at IS NULL
            """,
            (reason, r["id"]),
        )
        conn.execute(
            """
            UPDATE review_requests
            SET status = CASE WHEN status = 'APPROVED' THEN 'IN_REVIEW' ELSE status END
            WHERE id = ?
            """,
            (r["id"],),
        )
