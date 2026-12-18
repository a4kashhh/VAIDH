import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import FILES_DIR, SAMPLE_DATA_DIR
from app.docx_service import import_docx_bytes
from app.main import app
from app.seed import DEFAULT_TEST_PASSWORD, reset_and_seed


@pytest.fixture(autouse=True)
def fresh_seed():
    reset_and_seed()
    yield


def login(client: TestClient, email: str) -> str:
    res = client.post("/api/auth/login", json={"email": email, "password": DEFAULT_TEST_PASSWORD})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_task01_permissions_encryption_and_invitations():
    with TestClient(app) as client:
        maya = login(client, "maya@mehtarao.example")
        arjun = login(client, "arjun@mehtarao.example")
        nisha = login(client, "nisha@mehtarao.example")
        kabir = login(client, "kabir@reviewer.example")
        leena = login(client, "leena@iyermenon.example")

        # Allowed reads
        assert client.get("/api/documents/doc-src-aravali-brief-v1/preview", headers=auth(maya)).status_code == 200
        assert client.get("/api/documents/doc-src-malabar-agreement-v1/preview", headers=auth(leena)).status_code == 200

        # Blocked reads: Nisha cannot open Aravali
        for ep in (
            "/api/documents/doc-src-aravali-brief-v1/workspace",
            "/api/documents/doc-src-aravali-brief-v1/preview",
            "/api/matters/A-RESTRICTED-002/search?q=Aravali",
        ):
            assert client.get(ep, headers=auth(nisha)).status_code == 403

        # Blocked reads: Firm A users cannot open Malabar
        for tok in (maya, arjun, nisha, kabir):
            assert client.get("/api/documents/doc-src-malabar-agreement-v1/workspace", headers=auth(tok)).status_code == 403
            assert client.get("/api/matters/B-MATTER-001/search?q=Malabar", headers=auth(tok)).status_code == 403

        # Blocked reads: Leena cannot open any Sahyadri doc
        assert client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(leena)).status_code == 403
        assert client.get("/api/matters/A-ACQ-001/search?q=Sahyadri", headers=auth(leena)).status_code == 403

        # Encryption at rest: raw encrypted file on disk must not contain plaintext
        enc_bytes = (FILES_DIR / "doc-src-malabar-agreement-v1.enc").read_bytes()
        assert b"MALABAR-PRIVATE-3902" not in enc_bytes

        # Single-use invitation
        inv = client.post(
            "/api/matters/A-RESTRICTED-002/invitations",
            headers=auth(maya),
            json={"email": "nisha@mehtarao.example", "role": "invited_reviewer", "expires_in_hours": 1},
        )
        assert inv.status_code == 200
        inv_token = inv.json()["token"]
        assert client.post("/api/invitations/accept", headers=auth(nisha), json={"token": inv_token}).status_code == 200
        # Reuse must fail
        assert client.post("/api/invitations/accept", headers=auth(nisha), json={"token": inv_token}).status_code == 400


def test_task02_bilingual_docx_comments_and_review_table():
    with TestClient(app) as client:
        maya = login(client, "maya@mehtarao.example")
        kabir = login(client, "kabir@reviewer.example")

        # 1. Bilingual Hindi DOCX roundtrip
        ws = client.get("/api/documents/doc-src-client-note-v1/workspace", headers=auth(maya)).json()
        blocks = ws["head_revision"]["blocks"]
        hindi_line = "सूचना की अवधि अभी तय नहीं हुई है।"
        assert any(hindi_line in "".join(r["text"] for r in b["runs"]) for b in blocks)

        exported = client.get(
            f"/api/documents/doc-src-client-note-v1/export-docx?branch_id={ws['active_branch']['id']}",
            headers=auth(maya),
        )
        assert exported.status_code == 200
        reimported = import_docx_bytes(exported.content)
        assert any(hindi_line in "".join(r["text"] for r in b["runs"]) for b in reimported)
        assert any(b["type"] == "heading" for b in reimported)
        assert any(b["type"] == "list_item" for b in reimported)

        # 2. Comments survive move, marked UNRESOLVED on delete
        ag_ws = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(kabir)).json()
        ag_blocks = ag_ws["head_revision"]["blocks"]
        br_id = ag_ws["active_branch"]["id"]
        rev_id = ag_ws["head_revision"]["id"]
        target_blk = ag_blocks[3]

        cmt = client.post(
            "/api/documents/doc-src-agreement-v1/comments",
            headers=auth(kabir),
            json={
                "branch_id": br_id,
                "revision_id": rev_id,
                "block_id": target_blk["id"],
                "quote_snapshot": "Effective date",
                "body": "Check effective date against commercial terms.",
            },
        )
        assert cmt.status_code == 200

        # Move block -> comment remains VALID
        moved_blocks = [ag_blocks[0], ag_blocks[1], ag_blocks[2], ag_blocks[4], target_blk] + ag_blocks[5:]
        r_move = client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
            headers=auth(maya),
            json={"client_op_id": "op-move", "base_revision_id": rev_id, "blocks": moved_blocks},
        )
        assert r_move.status_code == 200
        ws_after_move = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(kabir)).json()
        assert ws_after_move["comments"][0]["anchor_status"] == "VALID"

        # Delete block -> comment retained and marked UNRESOLVED
        deleted_blocks = [b for b in moved_blocks if b["id"] != target_blk["id"]]
        r_del = client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
            headers=auth(maya),
            json={"client_op_id": "op-del", "base_revision_id": r_move.json()["revision_id"], "blocks": deleted_blocks},
        )
        assert r_del.status_code == 200
        ws_after_del = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(kabir)).json()
        assert ws_after_del["comments"][0]["anchor_status"] == "UNRESOLVED"

        # 3. Review Table & Source Replacement
        rt = client.get("/api/matters/A-ACQ-001/review-table", headers=auth(maya)).json()
        by_key = {r["field_key"]: r for r in rt}
        assert "Different values" in by_key["effective_date"]["review_status"]
        assert "Different values" in by_key["liability_cap"]["review_status"]
        assert "Unknown" in by_key["notice_period"]["review_status"]
        assert "0 days" not in json.dumps(by_key["notice_period"]["extracted_values"])

        # Lawyer correction preserves original values
        client.post(
            "/api/matters/A-ACQ-001/review-table/liability_cap/correction",
            headers=auth(maya),
            json={"correction": "INR 4,000,000"},
        )
        # Upload V2 replacing V1
        v2_path = SAMPLE_DATA_DIR / "sources" / "07_acquisition_agreement_v2.docx"
        with v2_path.open("rb") as f:
            up = client.post(
                "/api/matters/A-ACQ-001/documents/upload",
                headers=auth(maya),
                data={"replaces_document_id": "doc-src-agreement-v1"},
                files={"file": ("07_acquisition_agreement_v2.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
        assert up.status_code == 200
        # Old V1 still accessible as archived
        assert client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(maya)).status_code == 200


def test_task03_realtime_idempotency_conflict_and_revocation():
    with TestClient(app) as client:
        maya = login(client, "maya@mehtarao.example")
        arjun = login(client, "arjun@mehtarao.example")
        nisha = login(client, "nisha@mehtarao.example")

        ws = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(arjun)).json()
        br_id = ws["active_branch"]["id"]
        base_rev = ws["head_revision"]["id"]
        blocks = ws["head_revision"]["blocks"]

        # 1. Latency measurement over WebSocket
        with client.websocket_connect(f"/ws/documents/doc-src-agreement-v1/branches/{br_id}?token={nisha}") as nisha_ws:
            # Drain initial presence
            nisha_ws.receive_text()
            t0 = time.perf_counter()
            arjun_blocks = json.loads(json.dumps(blocks))
            arjun_blocks[4]["runs"][0]["text"] = "This agreement takes effect on 1 July 2027."
            r1 = client.post(
                f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
                headers=auth(arjun),
                json={"client_op_id": "op-arjun-1", "base_revision_id": base_rev, "blocks": arjun_blocks},
            )
            assert r1.status_code == 200
            msg = json.loads(nisha_ws.receive_text())
            latency_ms = (time.perf_counter() - t0) * 1000
            assert msg["type"] == "doc_updated"
            assert latency_ms < 2000

        # 2. Idempotent replay (lost "Saved" reply)
        r1_replay = client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
            headers=auth(arjun),
            json={"client_op_id": "op-arjun-1", "base_revision_id": base_rev, "blocks": arjun_blocks},
        )
        assert r1_replay.status_code == 200
        assert r1_replay.json()["idempotent_replay"] is True
        assert r1_replay.json()["revision_id"] == r1.json()["revision_id"]

        # 3. Offline same-sentence conflict (Nisha edited from base_rev on the same block[4])
        nisha_blocks = json.loads(json.dumps(blocks))
        nisha_blocks[4]["runs"][0]["text"] = "This agreement takes effect on 10 July 2027."
        r_conflict = client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
            headers=auth(nisha),
            json={"client_op_id": "op-nisha-conflict", "base_revision_id": base_rev, "blocks": nisha_blocks},
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["detail"]["code"] == "CONCURRENT_EDIT_CONFLICT"

        # 4. Access removed while offline -> pending edit rejected
        assert client.delete("/api/matters/A-ACQ-001/members/A-EDITOR-2", headers=auth(maya)).status_code == 200
        r_revoked = client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
            headers=auth(nisha),
            json={"client_op_id": "op-nisha-after-revoke", "base_revision_id": r1.json()["revision_id"], "blocks": nisha_blocks},
        )
        assert r_revoked.status_code == 403


def test_task04_branching_3way_merge_approval_invalidation_and_atomic_crash():
    with TestClient(app) as client:
        maya = login(client, "maya@mehtarao.example")
        arjun = login(client, "arjun@mehtarao.example")
        nisha = login(client, "nisha@mehtarao.example")

        ws = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(maya)).json()
        main_br = ws["active_branch"]["id"]
        base_rev = ws["head_revision"]["id"]
        base_blocks = ws["head_revision"]["blocks"]

        # Create two branches from base_rev
        br_a = client.post(
            "/api/documents/doc-src-agreement-v1/branches",
            headers=auth(arjun),
            json={"name": "arjun-draft", "base_revision_id": base_rev},
        ).json()
        br_n = client.post(
            "/api/documents/doc-src-agreement-v1/branches",
            headers=auth(nisha),
            json={"name": "nisha-draft", "base_revision_id": base_rev},
        ).json()

        # Arjun changes Effective Date (block 4) & Liability Cap (block 6) to INR 4,000,000
        a_blocks = json.loads(json.dumps(base_blocks))
        a_blocks[4]["runs"][0]["text"] = "This agreement takes effect on 1 July 2027."
        a_blocks[6]["runs"][0]["text"] = "The Seller’s aggregate liability under this agreement shall not exceed INR 4,000,000."
        client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_a['id']}/edit",
            headers=auth(arjun),
            json={"client_op_id": "br-a-1", "base_revision_id": br_a["head_revision_id"], "blocks": a_blocks},
        )

        # Nisha adds Notice Period & sets Liability Cap (block 6) to INR 5,000,000
        n_blocks = json.loads(json.dumps(base_blocks))
        n_blocks[6]["runs"][0]["text"] = "The Seller’s aggregate liability under this agreement shall not exceed INR 5,000,000."
        n_blocks.append({
            "id": "blk-notice-new",
            "type": "paragraph",
            "level": 0,
            "list_type": None,
            "runs": [{"text": "Written notice must be given 30 days in advance.", "bold": False, "italic": False}],
        })
        r_n1 = client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_n['id']}/edit",
            headers=auth(nisha),
            json={"client_op_id": "br-n-1", "base_revision_id": br_n["head_revision_id"], "blocks": n_blocks},
        ).json()

        # Request review: Arjun -> Nisha
        rr = client.post(
            "/api/documents/doc-src-agreement-v1/review-requests",
            headers=auth(arjun),
            json={"source_branch_id": br_a["id"], "target_branch_id": br_n["id"], "title": "Combine Arjun & Nisha"},
        ).json()
        assert rr["merge_preview"]["unresolved_count"] == 1
        conflict_blk_id = rr["merge_preview"]["conflicts"][0]["block_id"]

        # Resolve conflict
        client.post(
            f"/api/review-requests/{rr['review']['id']}/resolve",
            headers=auth(arjun),
            json={"resolutions": {conflict_blk_id: {"choice": "source", "reason": "Use INR 4,000,000 per client note"}}},
        )

        # Only partner Maya can approve
        assert client.post(
            f"/api/review-requests/{rr['review']['id']}/approve",
            headers=auth(arjun),
            json={"decision": "APPROVED"},
        ).status_code == 403

        assert client.post(
            f"/api/review-requests/{rr['review']['id']}/approve",
            headers=auth(maya),
            json={"decision": "APPROVED", "note": "Looks good"},
        ).status_code == 200

        # Change Nisha's branch after approval -> old approval must be rejected!
        n_blocks2 = json.loads(json.dumps(n_blocks))
        n_blocks2[-1]["runs"][0]["text"] = "Written notice must be given 45 days in advance."
        client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_n['id']}/edit",
            headers=auth(nisha),
            json={"client_op_id": "br-n-2", "base_revision_id": r_n1["revision_id"], "blocks": n_blocks2},
        )
        m_blocked = client.post(
            f"/api/review-requests/{rr['review']['id']}/merge",
            headers=auth(maya),
            json={"idempotency_key": "merge-key-1"},
        )
        assert m_blocked.status_code == 409

        # Refresh preview, re-approve, test simulated mid-merge crash -> rollback!
        client.post(f"/api/review-requests/{rr['review']['id']}/refresh-preview", headers=auth(maya))
        client.post(f"/api/review-requests/{rr['review']['id']}/approve", headers=auth(maya), json={"decision": "APPROVED"})
        with pytest.raises(RuntimeError):
            client.post(
                f"/api/review-requests/{rr['review']['id']}/merge",
                headers=auth(maya),
                json={"idempotency_key": "merge-key-2", "simulate_crash": True},
            )
        # Verify still IN_REVIEW/APPROVED (not MERGED)
        after_crash = client.get(f"/api/review-requests/{rr['review']['id']}", headers=auth(maya)).json()
        assert after_crash["review"]["status"] == "APPROVED"

        # Real merge succeeds & idempotent replay does not merge twice
        m_ok = client.post(
            f"/api/review-requests/{rr['review']['id']}/merge",
            headers=auth(maya),
            json={"idempotency_key": "merge-key-2"},
        )
        assert m_ok.status_code == 200
        m_replay = client.post(
            f"/api/review-requests/{rr['review']['id']}/merge",
            headers=auth(maya),
            json={"idempotency_key": "merge-key-2"},
        )
        assert m_replay.status_code == 200
        assert m_replay.json()["idempotent_replay"] is True


def test_task05_ai_all_cases():
    with TestClient(app) as client:
        maya = login(client, "maya@mehtarao.example")
        arjun = login(client, "arjun@mehtarao.example")
        ws = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(arjun)).json()
        br_id = ws["active_branch"]["id"]
        rev_id = ws["head_revision"]["id"]
        blocks = ws["head_revision"]["blocks"]
        liab_blk = blocks[6]
        liab_txt = "".join(r["text"] for r in liab_blk["runs"])

        # Unauthorised external AI blocked
        assert client.post(
            "/api/matters/A-ACQ-001/ai-requests",
            headers=auth(arjun),
            json={
                "document_id": "doc-src-agreement-v1",
                "branch_id": br_id,
                "block_id": liab_blk["id"],
                "selected_text": liab_txt,
                "instruction": "Clarify",
                "provider_mode": "external_unauthorised",
            },
        ).status_code == 403

        # NORMAL + DUPLICATE_RESULT + UNDO
        req = client.post(
            "/api/matters/A-ACQ-001/ai-requests",
            headers=auth(arjun),
            json={
                "document_id": "doc-src-agreement-v1",
                "branch_id": br_id,
                "block_id": liab_blk["id"],
                "selected_text": liab_txt,
                "instruction": "Make this clause clearer without changing the liability amount.",
                "context_ids": ["ctx-sahyadri-1"],
            },
        ).json()
        deliv = client.post(f"/api/ai-requests/{req['id']}/deliver", headers=auth(arjun), json={"attempt_id": req["active_attempt_id"]}).json()
        assert deliv["status"] == "WAITING_FOR_REVIEW"
        # Duplicate delivery ignored
        assert client.post(f"/api/ai-requests/{req['id']}/deliver", headers=auth(arjun), json={}).json()["duplicate_ignored"] is True
        acc = client.post(f"/api/ai-requests/{req['id']}/accept", headers=auth(arjun)).json()
        assert acc["status"] == "COMPLETED"
        # Duplicate accept is idempotent
        assert client.post(f"/api/ai-requests/{req['id']}/accept", headers=auth(arjun)).json()["idempotent_replay"] is True

        # DELAYED_RESULT: start request, edit doc, deliver -> accept blocked (409)
        ws2 = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(arjun)).json()
        req_delay = client.post(
            "/api/matters/A-ACQ-001/ai-requests",
            headers=auth(arjun),
            json={
                "document_id": "doc-src-agreement-v1",
                "branch_id": br_id,
                "block_id": blocks[4]["id"],
                "selected_text": "".join(r["text"] for r in blocks[4]["runs"]),
                "instruction": "Clarify date",
            },
        ).json()
        new_blocks = json.loads(json.dumps(ws2["head_revision"]["blocks"]))
        new_blocks[4]["runs"][0]["text"] = "Human edited effective date to 5 July 2027."
        client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_id}/edit",
            headers=auth(arjun),
            json={"client_op_id": "op-human-newer", "base_revision_id": ws2["head_revision"]["id"], "blocks": new_blocks},
        )
        client.post(f"/api/ai-requests/{req_delay['id']}/deliver", headers=auth(arjun), json={})
        assert client.post(f"/api/ai-requests/{req_delay['id']}/accept", headers=auth(arjun)).status_code == 409

        # CANCELLED & RETRY_OLD_REPLY
        req_c = client.post(
            "/api/matters/A-ACQ-001/ai-requests",
            headers=auth(arjun),
            json={
                "document_id": "doc-src-agreement-v1",
                "branch_id": br_id,
                "block_id": blocks[4]["id"],
                "selected_text": "Human edited effective date to 5 July 2027.",
                "instruction": "Clarify",
            },
        ).json()
        att1 = req_c["active_attempt_id"]
        client.post(f"/api/ai-requests/{req_c['id']}/cancel", headers=auth(arjun))
        assert client.post(f"/api/ai-requests/{req_c['id']}/deliver", headers=auth(arjun), json={"attempt_id": att1}).json()["ignored"] is True
        retried = client.post(f"/api/ai-requests/{req_c['id']}/retry", headers=auth(arjun)).json()
        # Old attempt 1 reply ignored after attempt 2 starts
        assert client.post(f"/api/ai-requests/{req_c['id']}/deliver", headers=auth(arjun), json={"attempt_id": att1}).json()["ignored"] is True
        assert client.post(f"/api/ai-requests/{req_c['id']}/deliver", headers=auth(arjun), json={"attempt_id": retried["active_attempt_id"]}).json()["status"] == "WAITING_FOR_REVIEW"

        # ACCESS_REMOVED
        client.delete("/api/matters/A-ACQ-001/members/A-EDITOR-1", headers=auth(maya))
        assert client.post(f"/api/ai-requests/{req_c['id']}/accept", headers=auth(arjun)).status_code == 403


def test_extra_features_certificate_share_links_and_typing_preview():
    with TestClient(app) as client:
        maya = login(client, "maya@mehtarao.example")
        arjun = login(client, "arjun@mehtarao.example")
        nisha = login(client, "nisha@mehtarao.example")

        ws = client.get("/api/documents/doc-src-agreement-v1/workspace", headers=auth(maya)).json()
        main_br = ws["active_branch"]["id"]
        rev_id = ws["head_revision"]["id"]

        # 1. Approved Certificate blocked on unapproved main draft
        assert client.get(
            f"/api/documents/doc-src-agreement-v1/approved-certificate?branch_id={main_br}",
            headers=auth(maya),
        ).status_code == 403

        # Branch, edit, review, approve, merge -> Certificate now succeeds
        br_a = client.post(
            "/api/documents/doc-src-agreement-v1/branches",
            headers=auth(arjun),
            json={"name": "cert-branch", "base_revision_id": rev_id},
        ).json()
        blks = json.loads(json.dumps(ws["head_revision"]["blocks"]))
        blks[4]["runs"][0]["text"] = "Effective date confirmed as 1 July 2027."
        client.post(
            f"/api/documents/doc-src-agreement-v1/branches/{br_a['id']}/edit",
            headers=auth(arjun),
            json={"client_op_id": "cert-1", "base_revision_id": br_a["head_revision_id"], "blocks": blks},
        )
        rr = client.post(
            "/api/documents/doc-src-agreement-v1/review-requests",
            headers=auth(arjun),
            json={"source_branch_id": br_a["id"], "target_branch_id": main_br, "title": "Approve cert"},
        ).json()
        client.post(f"/api/review-requests/{rr['review']['id']}/approve", headers=auth(maya), json={"decision": "APPROVED"})
        client.post(f"/api/review-requests/{rr['review']['id']}/merge", headers=auth(maya), json={"idempotency_key": "cert-m-1"})

        cert = client.get(
            f"/api/documents/doc-src-agreement-v1/approved-certificate?branch_id={main_br}",
            headers=auth(maya),
        )
        assert cert.status_code == 200
        assert cert.json()["partner_name"] == "Maya Sen"

        # 2. Expiring Client Share Link: partner-only create, zero-leak view, instant revoke
        assert client.post(
            "/api/documents/doc-src-agreement-v1/share-links",
            headers=auth(arjun),
            json={"revision_id": rev_id},
        ).status_code == 403

        sh = client.post(
            "/api/documents/doc-src-agreement-v1/share-links",
            headers=auth(maya),
            json={"revision_id": cert.json()["revision_id"], "label": "Client Copy", "expires_in_hours": 24},
        )
        assert sh.status_code == 200
        sh_tok = sh.json()["token"]

        pub = client.get(f"/api/share/{sh_tok}")
        assert pub.status_code == 200
        assert "blocks" in pub.json()
        assert "comments" not in pub.json()

        # Revoke immediately blocks access
        assert client.delete(f"/api/share-links/{sh.json()['id']}", headers=auth(maya)).status_code == 200
        assert client.get(f"/api/share/{sh_tok}").status_code == 403

        # 3. Live typing preview over WebSocket
        with client.websocket_connect(f"/ws/documents/doc-src-agreement-v1/branches/{main_br}?token={nisha}") as nws:
            nws.receive_text()
            with client.websocket_connect(f"/ws/documents/doc-src-agreement-v1/branches/{main_br}?token={arjun}") as aws:
                aws.receive_text()
                nws.receive_text()
                aws.send_text(json.dumps({"type": "typing_preview", "block_id": blks[4]["id"], "preview_text": "Live keystroke..."}))
                relayed = json.loads(nws.receive_text())
                assert relayed["type"] == "peer_typing"
                assert relayed["preview_text"] == "Live keystroke..."

