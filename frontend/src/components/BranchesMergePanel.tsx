"use client";

import React, { useState } from "react";
import { AlertCircle, CheckCircle2, GitBranch, GitMerge, RefreshCw, ShieldAlert } from "lucide-react";
import { BranchItem, DocumentItem, RevisionItem } from "@/types/workspace";

interface BranchesMergePanelProps {
  document: DocumentItem;
  branches: BranchItem[];
  revisions: RevisionItem[];
  reviewRequests: any[];
  selectedReviewDetail: any | null;
  permissions: string[];
  onCreateBranch: (name: string, baseRevisionId: string) => void;
  onCreateReviewRequest: (sourceBranchId: string, targetBranchId: string, title: string, desc: string) => void;
  onSelectReview: (reviewId: string) => void;
  onRefreshPreview: (reviewId: string) => void;
  onResolveConflicts: (reviewId: string, resolutions: Record<string, any>) => void;
  onApproveReview: (reviewId: string, decision: "APPROVED" | "CHANGES_REQUESTED", note: string) => void;
  onMergeReview: (reviewId: string, simulateCrash: boolean) => void;
}

export default function BranchesMergePanel({
  document: doc,
  branches,
  revisions,
  reviewRequests,
  selectedReviewDetail,
  permissions,
  onCreateBranch,
  onCreateReviewRequest,
  onSelectReview,
  onRefreshPreview,
  onResolveConflicts,
  onApproveReview,
  onMergeReview,
}: BranchesMergePanelProps) {
  const canBranch = permissions.includes("branch");
  const canRequestReview = permissions.includes("request_review");
  const canApprove = permissions.includes("approve");
  const canMerge = permissions.includes("merge");
  const canEdit = permissions.includes("edit");

  const [newBranchName, setNewBranchName] = useState("");
  const [baseRevId, setBaseRevId] = useState(revisions[0]?.id || "");
  const [srcBranchId, setSrcBranchId] = useState(branches[1]?.id || branches[0]?.id || "");
  const [tgtBranchId, setTgtBranchId] = useState(branches[0]?.id || "");
  const [reviewTitle, setReviewTitle] = useState("Merge draft changes");
  const [approvalNote, setApprovalNote] = useState("");
  const [localResolutions, setLocalResolutions] = useState<Record<string, any>>({});

  const docReviews = reviewRequests.filter((r) => r.document_id === doc.id);

  return (
    <div className="two-col-grid">
      {/* Left Column: Branches & Review Requests */}
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="card" style={{ padding: 18 }}>
          <div style={{ fontWeight: 600, fontSize: 15, display: "flex", alignItems: "center", gap: 7, marginBottom: 12 }}>
            <GitBranch size={16} color="#71717a" /> Branches on {doc.title}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 14 }}>
            {branches.map((b) => (
              <div
                key={b.id}
                style={{
                  padding: "9px 11px",
                  borderRadius: 8,
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  fontSize: 12,
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                }}
              >
                <div>
                  <span style={{ fontWeight: 600 }}>{b.name}</span>{" "}
                  <span style={{ color: "var(--ink-muted)" }}>· {b.created_by_name}</span>
                </div>
                <span style={{ fontFamily: "monospace", fontSize: 11, color: "var(--ink-muted)" }}>
                  {b.head_revision_id?.slice(0, 12)} {b.is_merged ? "· merged" : ""}
                </span>
              </div>
            ))}
          </div>

          {canBranch && (
            <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8 }}>Create Branch from Saved Version</div>
              <input
                type="text"
                placeholder="Branch name (e.g. arjun-payment-terms)"
                value={newBranchName}
                onChange={(e) => setNewBranchName(e.target.value)}
                style={{
                  width: "100%",
                  padding: "7px 10px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  fontSize: 12,
                  marginBottom: 8,
                }}
              />
              <select
                value={baseRevId || revisions[0]?.id || ""}
                onChange={(e) => setBaseRevId(e.target.value)}
                style={{
                  width: "100%",
                  padding: "7px 10px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  fontSize: 12,
                  marginBottom: 8,
                }}
              >
                {revisions.map((r) => (
                  <option key={r.id} value={r.id}>
                    Rev #{r.revision_number} — {r.change_note}
                  </option>
                ))}
              </select>
              <button
                onClick={() => {
                  if (!newBranchName.trim()) return;
                  onCreateBranch(newBranchName, baseRevId || revisions[0]?.id);
                  setNewBranchName("");
                }}
                className="btn-primary"
                style={{ width: "100%", padding: "8px 12px", fontSize: 12 }}
              >
                Create Branch
              </button>
            </div>
          )}
        </div>

        {canRequestReview && branches.length >= 2 && (
          <div className="card" style={{ padding: 18 }}>
            <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 10 }}>Request Review &amp; 3-Way Merge</div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 8 }}>
              <div>
                <label style={{ fontSize: 11, color: "var(--ink-muted)", display: "block", marginBottom: 4 }}>
                  Source Branch
                </label>
                <select
                  value={srcBranchId}
                  onChange={(e) => setSrcBranchId(e.target.value)}
                  style={{
                    width: "100%",
                    padding: "6px 8px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                  }}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>{b.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label style={{ fontSize: 11, color: "var(--ink-muted)", display: "block", marginBottom: 4 }}>
                  Target Branch
                </label>
                <select
                  value={tgtBranchId}
                  onChange={(e) => setTgtBranchId(e.target.value)}
                  style={{
                    width: "100%",
                    padding: "6px 8px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                  }}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>{b.name}</option>
                  ))}
                </select>
              </div>
            </div>
            <input
              type="text"
              value={reviewTitle}
              onChange={(e) => setReviewTitle(e.target.value)}
              placeholder="Review title"
              style={{
                width: "100%",
                padding: "7px 10px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                fontSize: 12,
                marginBottom: 8,
              }}
            />
            <button
              onClick={() => onCreateReviewRequest(srcBranchId, tgtBranchId, reviewTitle, "")}
              className="btn-primary"
              style={{ width: "100%", padding: "8px 12px", fontSize: 12 }}
            >
              Generate 3-Way Preview &amp; Request Review
            </button>
          </div>
        )}

        <div className="card" style={{ padding: 18 }}>
          <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 10 }}>
            Review Requests ({docReviews.length})
          </div>
          {docReviews.length === 0 && (
            <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>No review requests yet.</div>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {docReviews.map((rr) => {
              const active = selectedReviewDetail?.review?.id === rr.id;
              return (
                <button
                  key={rr.id}
                  onClick={() => onSelectReview(rr.id)}
                  style={{
                    textAlign: "left",
                    padding: "9px 11px",
                    borderRadius: 8,
                    border: active ? "1.5px solid var(--primary)" : "1px solid var(--border)",
                    background: active ? "var(--bg)" : "var(--surface)",
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 600 }}>
                    <span>{rr.title}</span>
                    <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>{rr.status}</span>
                  </div>
                  <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
                    {rr.source_branch_name} → {rr.target_branch_name}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Right Column: 3-Way Merge Preview, Conflict Resolution, Approval & Atomic Merge */}
      <div className="card" style={{ padding: 24 }}>
        {!selectedReviewDetail ? (
          <div style={{ fontSize: 13, color: "var(--ink-muted)", lineHeight: 1.6 }}>
            Select a review request on the left (or create one) to inspect the 3-way clause diff, resolve conflicts, approve, and execute an atomic merge.
          </div>
        ) : (
          <div>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "flex-start",
                paddingBottom: 14,
                borderBottom: "1px solid var(--border)",
                marginBottom: 14,
                gap: 12,
              }}
            >
              <div>
                <h3 style={{ margin: 0, fontSize: 17, fontWeight: 600 }}>{selectedReviewDetail.review.title}</h3>
                <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 4 }}>
                  {selectedReviewDetail.review.source_branch_name} ({selectedReviewDetail.review.source_revision_id.slice(0, 12)}) →{" "}
                  {selectedReviewDetail.review.target_branch_name} ({selectedReviewDetail.review.target_revision_id.slice(0, 12)}) ·{" "}
                  LCA: <code>{selectedReviewDetail.review.lca_revision_id?.slice(0, 12)}</code>
                </div>
              </div>
              <span
                style={{
                  padding: "4px 10px",
                  borderRadius: 999,
                  fontSize: 11,
                  fontWeight: 600,
                  background:
                    selectedReviewDetail.review.status === "MERGED"
                      ? "#dcfce7"
                      : selectedReviewDetail.review.status === "APPROVED"
                      ? "#dbeafe"
                      : "#fef3c7",
                  color:
                    selectedReviewDetail.review.status === "MERGED"
                      ? "#166534"
                      : selectedReviewDetail.review.status === "APPROVED"
                      ? "#1e40af"
                      : "#92400e",
                }}
              >
                {selectedReviewDetail.review.status}
              </span>
            </div>

            {selectedReviewDetail.is_stale && (
              <div
                style={{
                  background: "#fef2f2",
                  border: "1px solid #fecaca",
                  borderRadius: 10,
                  padding: 12,
                  marginBottom: 14,
                  fontSize: 12,
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 6, color: "#991b1b", fontWeight: 600 }}>
                  <ShieldAlert size={16} /> Branch changed after this preview/approval. Old approval is rejected.
                </div>
                <button
                  onClick={() => onRefreshPreview(selectedReviewDetail.review.id)}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    padding: "6px 10px",
                    borderRadius: 8,
                    border: "none",
                    background: "#dc2626",
                    color: "#fff",
                    fontSize: 11,
                    fontWeight: 600,
                  }}
                >
                  <RefreshCw size={12} /> Refresh Preview
                </button>
              </div>
            )}

            {selectedReviewDetail.merge_preview.conflicts.length > 0 && (
              <div style={{ marginBottom: 16 }}>
                <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>
                  Clause Conflicts ({selectedReviewDetail.merge_preview.unresolved_count} unresolved)
                </div>
                {selectedReviewDetail.merge_preview.conflicts.map((c: any) => (
                  <div
                    key={c.block_id}
                    style={{
                      border: c.resolved ? "1px solid #bbf7d0" : "1px solid #fde68a",
                      background: c.resolved ? "#f0fdf4" : "#fffbeb",
                      borderRadius: 10,
                      padding: 12,
                      marginBottom: 8,
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontFamily: "monospace", fontSize: 11, color: "var(--ink-muted)" }}>
                      Clause {c.block_id} {c.resolved ? "· Resolved" : "· Needs Resolution"}
                    </div>
                    {c.base_text && <div style={{ marginTop: 4 }}><strong>Starting copy:</strong> {c.base_text}</div>}
                    <div style={{ marginTop: 4 }}><strong>Source branch:</strong> {c.source_text}</div>
                    <div style={{ marginTop: 4 }}><strong>Target branch:</strong> {c.target_text}</div>
                    {c.open_comments?.length > 0 && (
                      <div style={{ marginTop: 4, color: "#92400e" }}>
                        Open comments: {c.open_comments.map((cm: any) => `${cm.author_name}: "${cm.body}"`).join(" | ")}
                      </div>
                    )}

                    {canEdit && selectedReviewDetail.review.status !== "MERGED" && (
                      <div style={{ display: "flex", gap: 6, marginTop: 10, flexWrap: "wrap" }}>
                        <button
                          onClick={() =>
                            setLocalResolutions((prev) => ({
                              ...prev,
                              [c.block_id]: { choice: "source", reason: "Accepted source proposal" },
                            }))
                          }
                          className={localResolutions[c.block_id]?.choice === "source" ? "btn-primary" : "btn-secondary"}
                          style={{ padding: "5px 9px", fontSize: 11 }}
                        >
                          Use Source
                        </button>
                        <button
                          onClick={() =>
                            setLocalResolutions((prev) => ({
                              ...prev,
                              [c.block_id]: { choice: "target", reason: "Kept target wording" },
                            }))
                          }
                          className={localResolutions[c.block_id]?.choice === "target" ? "btn-primary" : "btn-secondary"}
                          style={{ padding: "5px 9px", fontSize: 11 }}
                        >
                          Use Target
                        </button>
                        <input
                          type="text"
                          placeholder="Or enter custom wording..."
                          value={localResolutions[c.block_id]?.custom_text || ""}
                          onChange={(e) =>
                            setLocalResolutions((prev) => ({
                              ...prev,
                              [c.block_id]: {
                                choice: "custom",
                                custom_text: e.target.value,
                                reason: "Custom resolution",
                              },
                            }))
                          }
                          style={{
                            flex: 1,
                            padding: "5px 9px",
                            borderRadius: 8,
                            border: "1px solid var(--border)",
                            background: "var(--surface)",
                            fontSize: 11,
                          }}
                        />
                      </div>
                    )}
                  </div>
                ))}

                {canEdit && selectedReviewDetail.review.status !== "MERGED" && (
                  <button
                    onClick={() => onResolveConflicts(selectedReviewDetail.review.id, localResolutions)}
                    className="btn-primary"
                    style={{ padding: "7px 14px", fontSize: 12 }}
                  >
                    Save Resolutions &amp; Recompute Preview Hash
                  </button>
                )}
              </div>
            )}

            <div style={{ marginBottom: 16 }}>
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Combined Draft Preview · Hash <code>{selectedReviewDetail.merge_preview.preview_hash.slice(0, 12)}</code>
              </div>
              <pre
                style={{
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  borderRadius: 10,
                  padding: 14,
                  fontSize: 12,
                  whiteSpace: "pre-wrap",
                  maxHeight: 210,
                  overflowY: "auto",
                  margin: 0,
                  lineHeight: 1.55,
                }}
              >
                {selectedReviewDetail.merge_preview.preview_text}
              </pre>
            </div>

            {selectedReviewDetail.review.status !== "MERGED" && (
              <div
                style={{
                  borderTop: "1px solid var(--border)",
                  paddingTop: 14,
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                {canApprove ? (
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <input
                      type="text"
                      placeholder="Partner approval / change request note..."
                      value={approvalNote}
                      onChange={(e) => setApprovalNote(e.target.value)}
                      style={{
                        flex: 1,
                        padding: "7px 10px",
                        borderRadius: 8,
                        border: "1px solid var(--border)",
                        background: "var(--bg)",
                        fontSize: 12,
                      }}
                    />
                    <button
                      onClick={() => onApproveReview(selectedReviewDetail.review.id, "APPROVED", approvalNote)}
                      className="btn-primary"
                      style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "7px 12px", fontSize: 12 }}
                    >
                      <CheckCircle2 size={14} /> Partner Approve
                    </button>
                    <button
                      onClick={() =>
                        onApproveReview(selectedReviewDetail.review.id, "CHANGES_REQUESTED", approvalNote)
                      }
                      className="btn-secondary"
                      style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "7px 12px", fontSize: 12 }}
                    >
                      <AlertCircle size={14} /> Request Changes
                    </button>
                  </div>
                ) : (
                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    Only a Partner with current case access may approve and merge.
                  </div>
                )}

                {canMerge && (
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <button
                      onClick={() => onMergeReview(selectedReviewDetail.review.id, false)}
                      className="btn-primary"
                      style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "8px 14px", fontSize: 13 }}
                    >
                      <GitMerge size={15} /> Execute Atomic Merge
                    </button>
                    <button
                      onClick={() => onMergeReview(selectedReviewDetail.review.id, true)}
                      className="btn-secondary"
                      style={{
                        padding: "8px 12px",
                        fontSize: 12,
                        color: "#dc2626",
                        borderColor: "#fecaca",
                      }}
                    >
                      Test Mid-Merge Crash (Rollback)
                    </button>
                  </div>
                )}
              </div>
            )}

            {selectedReviewDetail.approvals?.length > 0 && (
              <div style={{ marginTop: 16, borderTop: "1px solid var(--border)", paddingTop: 12 }}>
                <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Approval History</div>
                {selectedReviewDetail.approvals.map((a: any) => (
                  <div key={a.id} style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 4 }}>
                    <strong style={{ color: "var(--ink)" }}>{a.approver_name}</strong>: {a.decision} —{" "}
                    {a.is_valid ? (
                      <span style={{ color: "var(--emerald)", fontWeight: 600 }}>Valid</span>
                    ) : (
                      <span style={{ color: "var(--crimson)", fontWeight: 600 }}>
                        Invalidated ({a.invalidated_reason})
                      </span>
                    )}{" "}
                    · Preview {a.preview_hash.slice(0, 8)}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
