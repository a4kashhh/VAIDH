<div align="center">

# VAIDH

**Case-Isolated Collaborative Legal Workspace, 3-Way Clause Merge Engine & Guarded AI Studio**

[![Next.js](https://img.shields.io/badge/Next.js-15-000000?style=flat-square&logo=nextdotjs)](https://nextjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Python%203.11%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLite WAL](https://img.shields.io/badge/SQLite-WAL%20%2B%20ACID-003B57?style=flat-square&logo=sqlite&logoColor=white)](https://sqlite.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-18181B?style=flat-square)](LICENSE)

</div>

---

## Overview

**VAIDH** is a full-stack collaborative document workspace engineered for high-trust legal drafting. It solves the hardest reliability and confidentiality challenges in legal document collaboration: strict firm-and-matter isolation, conflict-safe real-time editing across offline drops, Git-style clause-level branching with partner-bound approvals, and guarded AI rewrites that never silently overwrite newer human edits.

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js 15 + TypeScript<br/>Editorial Editor, Live Preview, Redline Diff, Cmd+K"]
    API["FastAPI Backend<br/>Server-Side RBAC & Idempotent Endpoints"]
    WS["WebSocket Hub<br/>Presence, Live Typing, Instant Revocation"]
    DB[("SQLite (WAL Mode)<br/>Immutable Revisions + BEGIN IMMEDIATE Merges")]
    VAULT["Encrypted Matter Vault<br/>Per-Matter Fernet DEKs"]
    AI["AI Service<br/>Groq API / Zero-Key Demo Mode"]

    UI <-->|HTTPS + Bearer| API
    UI <-->|WS + Token Auth| WS
    API --> DB
    API --> VAULT
    API --> AI
    API --> WS
```

---

## Core Engineering Highlights

### 1. Zero-Leak Multi-Tenant Isolation & Encrypted Storage
- **Server-Side Permission Enforcement:** Every read, write, search, preview, download, and WebSocket frame validates both `firm_id` and `matter_memberships` (`partner`, `editor`, `invited_reviewer`). Denied cross-firm or cross-case requests return uniform `403` responses without revealing file existence or titles.
- **Per-Matter Encrypted Vault:** Uploaded `.docx` and `.pdf` documents are encrypted at rest with per-matter `Fernet` Data Encryption Keys (DEKs) wrapped by a master key.
- **Instant Access Revocation:** Removing a member immediately drops active WebSocket tabs with close code `4003`, rejects reconnecting offline edits, and blocks subsequent reads.
- **Single-Use Expiring Invitations & View-Only Share Links:** Supports cryptographically hashed single-use case invitations and revocable, expiring read-only client share links (`/?share=<token>`) that strip internal comments and AI instructions.

### 2. Evidence-Linked Document Studio & Bilingual DOCX Support
- **Live Split-Screen Drafting:** Clean block-structured legal editor paired with a real-time **Live Preview** pane and side-by-side **Reference File** viewer.
- **DOCX Import/Export Fidelity:** Preserves headings, bold/italic runs, bullet/numbered lists, and UTF-8 Hindi text across round-trip Word import/export via `python-docx`.
- **Resilient Paragraph Comments:** Anchored to immutable `block_id`s + `quote_snapshot`s so comments follow moved clauses and transition cleanly to `UNRESOLVED` if their paragraph is deleted.
- **Automated Evidence Review Table:** Extracts *Effective Date*, *Liability Cap*, and *Notice Period* (`Unknown` rather than `0 days` when absent) across source files, preserves lawyer corrections separately from partner approvals, and retains `Older version` links when source drafts are replaced.

### 3. Conflict-Safe Real-Time Collaboration & Recovery
- **Live Presence & Keystroke Relay:** Shows active collaborators and live clause-level typing indicators over WebSockets (measured edit-to-peer WebSocket latency: **`4.20 ms`**).
- **Idempotent Saves (`client_op_id`):** Retrying an edit after a dropped acknowledgment or server restart never creates duplicate revisions.
- **Offline Conflict Preservation:** Disjoint block edits merge automatically on reconnect; competing edits on the same clause from an older `base_revision_id` trigger `409 CONCURRENT_EDIT_CONFLICT` with both texts preserved for explicit resolution.

### 4. Git-Style Revision DAG, 3-Way Clause Merge & Bound Approvals
- **Immutable Version History:** Every save, restore, AI accept, and merge produces a new immutable revision row recording author, change note, parent revision(s), and canonical `content_hash`.
- **LCA 3-Way Clause Merge:** Traverses `parent_revision_id` and `second_parent_revision_id` via BFS to locate the Lowest Common Ancestor, auto-merges non-conflicting clauses, and surfaces conflicting clauses alongside open comments.
- **Strict Partner Approval Binding:** Partner approvals (`APPROVED`) are cryptographically bound to `(source_revision_id, target_revision_id, preview_hash)`. Any subsequent branch edit or resolution change invalidates earlier approvals automatically.
- **All-or-Nothing Atomic Merges:** Merges execute inside SQLite `BEGIN IMMEDIATE` transactions updating revisions, branch heads, review status, approval consumption, merge records, and audit logs atomically.
- **Partner-Signed Verification Certificate:** Generates a printable execution certificate (`Signed PDF`) exclusively for partner-approved revisions.

### 5. Guarded AI Suggestions & Private Context Isolation
- **Groq + Demo Mode Fallback:** Supports Groq (`openai/gpt-oss-120b`) when `GROQ_API_KEY` is configured, and falls back seamlessly to a deterministic zero-key Demo Mode so the full lifecycle runs offline or without API keys.
- **Inline Word Redline Popover & Job Lifecycle:** Supports `QUEUED`, `RUNNING`, `WAITING_FOR_REVIEW`, `COMPLETED`, `FAILED`, and `CANCELLED` states with attempt IDs, retry, cancel, reject, undo, and feedback.
- **Runtime Safety Guards:** Re-validates permissions, input revision, selection match, attempt identity, cancellation state, and private per-case context integrity before any AI reply can modify a draft.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **Frontend** | Next.js 15 (App Router), React 19, TypeScript, Lucide Icons, Google Fonts (`Poppins`, `Newsreader`, `JetBrains Mono`) |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, WebSockets, `cryptography` (Fernet), `python-docx`, `pypdf`, `httpx` |
| **Database** | SQLite (WAL mode, foreign keys enforced, `BEGIN IMMEDIATE` transactions) |
| **Auth (Optional)** | Local PBKDF2-HMAC-SHA256 + Session Tokens, plus optional Firebase Google Sign-In |
| **AI (Optional)** | Groq API (`openai/gpt-oss-120b`) with built-in deterministic Demo Mode fallback |
| **Testing** | `pytest` + FastAPI `TestClient` |

---

## Getting Started

### Prerequisites
- Python **3.11+**
- Node.js **20+** & npm **10+**

### 1. Backend Setup & Seed Data
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.seed               # Initializes SQLite DB & encrypts demo documents
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:3000** in your browser (or two separate browser profiles to test live multi-user collaboration). Press **`Cmd + K`** (macOS) or **`Ctrl + K`** (Windows/Linux) anywhere inside the workspace to open the Command Palette.

### 3. Optional Environment Variables
Copy `.env.example` to `backend/.env` or `frontend/.env.local` if you want to enable optional Groq AI or Firebase Google Sign-In. By default, **VAIDH runs 100% locally with zero API keys required**.

---

## Live Deployment (Vercel + Render / Docker)

Because VAIDH uses stateful WebSockets and SQLite WAL persistence, deploy the **Frontend on Vercel** and the **Backend on Render** (or Railway / Fly.io using `Dockerfile`):

1. **Backend (Render Blueprint):**
   - Connect your GitHub repository to Render (`https://render.com`) using the included [`render.yaml`](render.yaml).
   - The backend automatically seeds demo firms, users, and encrypted sample documents on first boot when the database is empty.
   - Note your live backend URL (e.g. `https://vaidh-backend.onrender.com`).
2. **Frontend (Vercel):**
   - Import the repository in Vercel (`https://vercel.com/new`) and set **Root Directory** to `frontend`.
   - Set environment variables:
     - `NEXT_PUBLIC_API_URL=https://vaidh-backend.onrender.com`
     - `NEXT_PUBLIC_WS_URL=wss://vaidh-backend.onrender.com`
   - Deploy—Vercel preview & production domains are pre-authorized in backend CORS settings.

---

## Demo Accounts

All local demo accounts use the password **`VaidhTest@2026`**:

| Name | Email | Firm | Case Role | Accessible Cases |
| --- | --- | --- | --- | --- |
| **Maya Sen** | `maya@mehtarao.example` | Mehta & Rao Legal | `partner` | `A-ACQ-001`, `A-RESTRICTED-002` |
| **Arjun Rao** | `arjun@mehtarao.example` | Mehta & Rao Legal | `editor` | `A-ACQ-001`, `A-RESTRICTED-002` |
| **Nisha Verma** | `nisha@mehtarao.example` | Mehta & Rao Legal | `editor` | `A-ACQ-001` only |
| **Kabir Das** | `kabir@reviewer.example` | Mehta & Rao Legal | `invited_reviewer` | `A-ACQ-001` only |
| **Leena Shah** | `leena@iyermenon.example` | Iyer & Menon Associates | `partner` | `B-MATTER-001` only |

---

## Running Tests

```bash
cd backend
.venv/bin/python -m pytest -v
```

The end-to-end test suite in `backend/tests/test_end_to_end.py` verifies:
- Cross-firm and cross-case access denials, encrypted disk storage, and single-use invitation links.
- Bilingual English/Hindi DOCX round-trip preservation, comment anchoring across moves/deletes, and Review Table source replacement.
- WebSocket live sync, `client_op_id` save idempotency, offline conflict detection, and instant access revocation.
- Git-style 3-way clause merging, approval invalidation on branch edits, and `BEGIN IMMEDIATE` crash rollback atomicity.
- Full AI rewrite safety matrix (delayed replies, duplicate deliveries, cancellations, stale retry attempts, removed access, changed context, and blocked unauthorized providers).
- Partner-signed execution certificates, expiring client share links, and live WebSocket typing relay.

---

## Copyright & License

Copyright © 2026 **Akash Kumar Pandey** (**VAIDH**). All rights reserved.

Released under the **MIT License**. See [`LICENSE`](LICENSE) for full terms.
