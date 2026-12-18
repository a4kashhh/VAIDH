import json
import re
import sqlite3
from typing import Any

import httpx

from .config import GROQ_API_KEY, GROQ_MODEL


def generate_groq_rewrite(
    selected_text: str,
    instruction: str,
    context_items: list[dict[str, Any]],
) -> str | None:
    """
    Calls Groq's OpenAI-compatible chat completions API if GROQ_API_KEY is set.
    Returns None if unconfigured or on network/API failure so Demo Mode fallback works.
    """
    if not GROQ_API_KEY:
        return None

    context_block = "\n".join(
        f"- {c.get('title', 'Context')}: {c.get('content', '')}"
        for c in context_items
    )
    system_prompt = (
        "You are a careful legal drafting assistant. Rewrite ONLY the selected clause "
        "according to the user's instruction and case context. Preserve exact numbers, dates, "
        "and Hindi/English wording unless instructed to change them. Return ONLY the rewritten "
        "clause text with no quotes or extra commentary."
    )
    user_prompt = (
        f"Selected clause:\n{selected_text}\n\n"
        f"Instruction:\n{instruction}\n"
        + (f"\nCase context:\n{context_block}\n" if context_block else "")
    )

    try:
        resp = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                "max_tokens": 300,
            },
            timeout=15.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            content = data["choices"][0]["message"]["content"].strip()
            if content:
                return content
    except Exception:
        return None
    return None


def generate_demo_rewrite(selected_text: str, instruction: str, context_items: list[dict[str, Any]]) -> str:
    """
    Uses Groq API when GROQ_API_KEY is configured; otherwise falls back to
    deterministic, zero-API-key Demo AI rewriter.
    """
    groq_result = generate_groq_rewrite(selected_text, instruction, context_items)
    if groq_result:
        return groq_result

    text = selected_text.strip()
    inst_lower = instruction.lower()

    # Exact example from ai_cases.json
    if "aggregate liability under this agreement shall not exceed inr 3,000,000" in text.lower():
        return "The Seller’s total liability under this agreement is limited to INR 3,000,000."

    if "4,000,000" in inst_lower and "inr" in text.lower():
        return re.sub(r"INR\s*[\d,]+", "INR 4,000,000", text)

    if "clearer" in inst_lower or "plain" in inst_lower or "simplify" in inst_lower:
        cleaned = (
            text.replace("shall not exceed", "is limited to")
            .replace("aggregate liability", "total liability")
            .replace("authorised adviser", "authorized advisor")
            .replace("shall protect", "must protect")
        )
        if cleaned != text:
            return cleaned
        return f"{text.rstrip('.')} (clarified per instruction)."

    if "notice" in inst_lower:
        return f"{text.rstrip('.')} Subject to prior written notice as agreed by the parties."

    ctx_note = f" [Aligned with {context_items[0]['title']}]" if context_items else ""
    return f"{text.rstrip('.')} — revised for clarity.{ctx_note}"


def check_context_staleness(conn: sqlite3.Connection, context_snapshot_json: str) -> list[str]:
    """
    Checks whether any case context used when the AI request started
    has since been deleted or modified.
    """
    snapshot = json.loads(context_snapshot_json or "[]")
    changes: list[str] = []
    for item in snapshot:
        cid = item.get("id")
        if not cid:
            continue
        row = conn.execute(
            "SELECT title, content, is_deleted FROM case_contexts WHERE id = ?",
            (cid,),
        ).fetchone()
        if not row or row["is_deleted"]:
            changes.append(f"Context '{item.get('title', cid)}' was deleted.")
        elif row["content"] != item.get("content"):
            changes.append(f"Context '{row['title']}' was modified after request started.")
    return changes
