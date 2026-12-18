"use client";

import React, { useState } from "react";
import { Check, Play, RotateCcw, ShieldOff, Sparkles, Trash2, X } from "lucide-react";

interface AISuggestionsPanelProps {
  contexts: any[];
  aiRequests: any[];
  permissions: string[];
  onCreateContext: (title: string, content: string) => void;
  onDeleteContext: (contextId: string) => void;
  onDeliverAI: (aiId: string, attemptId: string, simulateError?: string) => void;
  onCancelAI: (aiId: string) => void;
  onRetryAI: (aiId: string) => void;
  onAcceptAI: (aiId: string) => void;
  onRejectAI: (aiId: string) => void;
  onUndoAI: (aiId: string) => void;
  onTestUnauthorisedProvider: () => void;
}

export default function AISuggestionsPanel({
  contexts,
  aiRequests,
  permissions,
  onCreateContext,
  onDeleteContext,
  onDeliverAI,
  onCancelAI,
  onRetryAI,
  onAcceptAI,
  onRejectAI,
  onUndoAI,
  onTestUnauthorisedProvider,
}: AISuggestionsPanelProps) {
  const canManageContext = permissions.includes("ai_context_manage");
  const canEdit = permissions.includes("edit");
  const [ctxTitle, setCtxTitle] = useState("");
  const [ctxContent, setCtxContent] = useState("");

  return (
    <div className="two-col-grid">
      {/* Left: Private Case Context */}
      <div className="card" style={{ padding: 18 }}>
        <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 4 }}>Private Case Context &amp; Instructions</div>
        <p style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 0, marginBottom: 14 }}>
          Stored strictly per case. Only authorised Demo AI mode may receive this context.
        </p>

        <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 14 }}>
          {contexts.map((c) => (
            <div
              key={c.id}
              style={{
                background: "var(--bg)",
                border: "1px solid var(--border)",
                borderRadius: 10,
                padding: 11,
                fontSize: 12,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>{c.title}</strong>
                {canManageContext && (
                  <button
                    onClick={() => onDeleteContext(c.id)}
                    title="Delete Context"
                    style={{ border: "none", background: "none", color: "#dc2626", padding: 2 }}
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
              <div style={{ marginTop: 4, lineHeight: 1.45 }}>{c.content}</div>
              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 4 }}>
                Source: {c.source_label}
              </div>
            </div>
          ))}
        </div>

        {canManageContext && (
          <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8 }}>Add Case Instruction</div>
            <input
              type="text"
              placeholder="Title (e.g. Client liability instruction)"
              value={ctxTitle}
              onChange={(e) => setCtxTitle(e.target.value)}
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
            <textarea
              placeholder="Instruction text..."
              value={ctxContent}
              onChange={(e) => setCtxContent(e.target.value)}
              rows={3}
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
              onClick={() => {
                if (!ctxTitle.trim() || !ctxContent.trim()) return;
                onCreateContext(ctxTitle, ctxContent);
                setCtxTitle("");
                setCtxContent("");
              }}
              className="btn-primary"
              style={{ width: "100%", padding: "8px 12px", fontSize: 12 }}
            >
              Save Case Context
            </button>
          </div>
        )}

        <div style={{ borderTop: "1px solid var(--border)", marginTop: 14, paddingTop: 12 }}>
          <button
            onClick={onTestUnauthorisedProvider}
            className="btn-secondary"
            style={{
              width: "100%",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 6,
              padding: "8px 12px",
              fontSize: 12,
              color: "#dc2626",
              borderColor: "#fecaca",
            }}
          >
            <ShieldOff size={14} /> Test Unauthorised External AI Block
          </button>
        </div>
      </div>

      {/* Right: AI Rewrite Proposals */}
      <div className="card" style={{ padding: 20 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            paddingBottom: 12,
            borderBottom: "1px solid var(--border)",
            marginBottom: 14,
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          <div style={{ fontWeight: 600, fontSize: 15, display: "flex", alignItems: "center", gap: 7 }}>
            <Sparkles size={16} color="#71717a" /> AI Rewrite Proposals (Demo Mode)
          </div>
          <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
            Trigger from any paragraph&apos;s “AI” button in the Editor
          </span>
        </div>

        {aiRequests.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
            No AI rewrite requests yet. Open the Editor tab and click the <strong>AI</strong> button on any clause.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {aiRequests.map((ar) => (
              <div
                key={ar.id}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 10,
                  padding: 14,
                  background: "var(--bg)",
                  fontSize: 12,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                  <div>
                    <strong>{ar.id}</strong> · Branch <code>{ar.branch_name}</code> · Attempt #{ar.attempt_number}
                  </div>
                  <span
                    style={{
                      padding: "2px 8px",
                      borderRadius: 999,
                      fontSize: 11,
                      fontWeight: 600,
                      background:
                        ar.status === "COMPLETED"
                          ? "#dcfce7"
                          : ar.status === "FAILED" || ar.status === "CANCELLED"
                          ? "#fee2e2"
                          : "#dbeafe",
                      color:
                        ar.status === "COMPLETED"
                          ? "#166534"
                          : ar.status === "FAILED" || ar.status === "CANCELLED"
                          ? "#991b1b"
                          : "#1e40af",
                    }}
                  >
                    {ar.status} ({ar.progress}%)
                  </span>
                </div>

                <div style={{ marginBottom: 4 }}><strong>Instruction:</strong> {ar.instruction}</div>
                <div style={{ marginBottom: 4, color: "var(--ink-muted)" }}>
                  <strong style={{ color: "var(--ink)" }}>Original:</strong> {ar.selected_text}
                </div>
                {ar.proposed_text && (
                  <div
                    style={{
                      background: "var(--surface)",
                      border: "1px solid var(--border)",
                      borderRadius: 8,
                      padding: 10,
                      marginTop: 8,
                      marginBottom: 8,
                    }}
                  >
                    <strong>Proposed rewrite:</strong> {ar.proposed_text}
                  </div>
                )}
                {ar.error_message && (
                  <div style={{ color: "#dc2626", marginTop: 4 }}>
                    <strong>Error:</strong> {ar.error_message}
                  </div>
                )}
                {ar.context_warnings?.length > 0 && (
                  <div style={{ color: "#b45309", marginTop: 4, fontWeight: 600 }}>
                    Context warning: {ar.context_warnings.join(" ")}
                  </div>
                )}

                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 }}>
                  {(ar.status === "QUEUED" || ar.status === "RUNNING") && (
                    <>
                      <button
                        onClick={() => onDeliverAI(ar.id, ar.active_attempt_id)}
                        className="btn-primary"
                        style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "5px 10px", fontSize: 11 }}
                      >
                        <Play size={11} /> Deliver Demo Reply
                      </button>
                      <button
                        onClick={() => onDeliverAI(ar.id, ar.active_attempt_id, "Simulated AI timeout")}
                        className="btn-secondary"
                        style={{ padding: "5px 10px", fontSize: 11, color: "#dc2626", borderColor: "#fecaca" }}
                      >
                        Simulate Failure
                      </button>
                      <button
                        onClick={() => onCancelAI(ar.id)}
                        className="btn-secondary"
                        style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "5px 10px", fontSize: 11 }}
                      >
                        <X size={11} /> Cancel
                      </button>
                    </>
                  )}

                  {ar.status === "WAITING_FOR_REVIEW" && canEdit && (
                    <>
                      <button
                        onClick={() => onAcceptAI(ar.id)}
                        className="btn-primary"
                        style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "5px 11px", fontSize: 11 }}
                      >
                        <Check size={11} /> Accept &amp; Create Revision
                      </button>
                      <button
                        onClick={() => onRejectAI(ar.id)}
                        className="btn-secondary"
                        style={{ padding: "5px 10px", fontSize: 11 }}
                      >
                        Reject
                      </button>
                    </>
                  )}

                  {(ar.status === "FAILED" || ar.status === "CANCELLED") && (
                    <button
                      onClick={() => onRetryAI(ar.id)}
                      className="btn-secondary"
                      style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "5px 10px", fontSize: 11 }}
                    >
                      <RotateCcw size={11} /> Retry (New Attempt)
                    </button>
                  )}

                  {ar.status === "COMPLETED" && canEdit && !ar.undo_revision_id && (
                    <button
                      onClick={() => onUndoAI(ar.id)}
                      className="btn-secondary"
                      style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "5px 10px", fontSize: 11 }}
                    >
                      <RotateCcw size={11} /> Undo Applied AI Edit
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
