"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Award,
  Bold,
  Check,
  Download,
  Eye,
  FileDiff,
  FileText,
  GitBranch,
  History,
  Italic,
  MessageSquare,
  Plus,
  Printer,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { API_BASE, apiFetch, getStoredToken } from "@/lib/api";
import { computeWordDiff } from "@/lib/diff";
import {
  BranchItem,
  CommentItem,
  DocBlock,
  DocumentItem,
  RevisionItem,
} from "@/types/workspace";

interface PeerTypingInfo {
  user_id: string;
  user_name: string;
  block_id: string;
  preview_text: string;
}

interface EditorPanelProps {
  matterId: string;
  document: DocumentItem;
  allDocuments: DocumentItem[];
  branches: BranchItem[];
  activeBranch: BranchItem | null;
  blocks: DocBlock[];
  revisions: RevisionItem[];
  comments: CommentItem[];
  permissions: string[];
  headRevisionId: string;
  syncStatus: "saved" | "saving" | "offline" | "error";
  conflictState: any | null;
  sourcePreviewDocId: string | null;
  peerTyping: PeerTypingInfo | null;
  redlineOpen: boolean;
  onToggleRedline: (open: boolean) => void;
  onSelectSourcePreview: (docId: string | null) => void;
  onSwitchBranch: (branchId: string) => void;
  onBlocksChange: (blocks: DocBlock[], editedIds: string[], changeNote?: string) => void;
  onTypingPreview: (blockId: string, previewText: string) => void;
  onSaveVersion: (note: string) => void;
  onRestoreRevision: (revId: string) => void;
  onResolveConcurrentConflict: (choice: "mine" | "server" | "merge_custom", customBlocks?: DocBlock[]) => void;
  onAddComment: (blockId: string, quote: string, body: string) => void;
  onToggleComment: (commentId: string, nextStatus: "OPEN" | "RESOLVED") => void;
  onRunInlineAI: (blockId: string, selectedText: string, instruction: string) => Promise<any>;
  onAcceptInlineAI: (aiId: string) => Promise<void>;
  onRejectInlineAI: (aiId: string) => Promise<void>;
  onNotify: (type: "info" | "error" | "success", text: string) => void;
}

function getInitials(name: string): string {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");
}

export default function EditorPanel({
  document: doc,
  allDocuments,
  branches,
  activeBranch,
  blocks,
  revisions,
  comments,
  permissions,
  headRevisionId,
  conflictState,
  sourcePreviewDocId,
  peerTyping,
  redlineOpen,
  onToggleRedline,
  onSelectSourcePreview,
  onSwitchBranch,
  onBlocksChange,
  onTypingPreview,
  onSaveVersion,
  onRestoreRevision,
  onResolveConcurrentConflict,
  onAddComment,
  onToggleComment,
  onRunInlineAI,
  onAcceptInlineAI,
  onRejectInlineAI,
  onNotify,
}: EditorPanelProps) {
  const canEdit = permissions.includes("edit") && doc.doc_type === "editable";
  const canComment = permissions.includes("comment");
  const canResolve = permissions.includes("resolve_comment");

  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
  const [hoveredBlockId, setHoveredBlockId] = useState<string | null>(null);
  const [commentText, setCommentText] = useState("");
  const [versionNote, setVersionNote] = useState("");
  const [showSaveBar, setShowSaveBar] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [rightMode, setRightMode] = useState<"live_preview" | "reference">("live_preview");

  // Redline Compare state
  const [compareRevId, setCompareRevId] = useState<string>("");
  const [compareBlocks, setCompareBlocks] = useState<DocBlock[]>([]);

  // Inline AI Rewrite state
  const [inlineAIBlockId, setInlineAIBlockId] = useState<string | null>(null);
  const [inlineAIInstruction, setInlineAIInstruction] = useState(
    "Make this clause clearer without changing key figures."
  );
  const [inlineAILoading, setInlineAILoading] = useState(false);
  const [inlineAIResult, setInlineAIResult] = useState<{
    aiId: string;
    originalText: string;
    proposedText: string;
  } | null>(null);

  // Partner Certificate Modal state
  const [certificateData, setCertificateData] = useState<any | null>(null);

  useEffect(() => {
    if (sourcePreviewDocId) {
      setRightMode("reference");
    }
  }, [sourcePreviewDocId]);

  // Default comparison revision to earliest revision in branch
  useEffect(() => {
    if (revisions.length > 0) {
      const oldest = revisions[revisions.length - 1];
      setCompareRevId(oldest.id);
    } else {
      setCompareRevId("");
    }
  }, [doc.id, activeBranch?.id, revisions.length]);

  useEffect(() => {
    if (!redlineOpen || !compareRevId) return;
    apiFetch(`/api/documents/${doc.id}/revisions/${compareRevId}`)
      .then((res) => setCompareBlocks(res.blocks || []))
      .catch(() => setCompareBlocks([]));
  }, [redlineOpen, compareRevId, doc.id]);

  const selectedSourceDoc = allDocuments.find((d) => d.id === sourcePreviewDocId) || null;
  const activeRightMode = rightMode;
  const totalWords = blocks
    .map((b) => b.runs.map((r) => r.text).join(" "))
    .join(" ")
    .trim()
    .split(/\s+/)
    .filter(Boolean).length;
  const token = getStoredToken();

  const blockText = (b: DocBlock) => b.runs.map((r) => r.text).join("");

  const updateBlockText = (idx: number, newText: string) => {
    const target = blocks[idx];
    const bold = target.runs[0]?.bold ?? false;
    const italic = target.runs[0]?.italic ?? false;
    const next = blocks.map((b, i) =>
      i === idx ? { ...b, runs: [{ text: newText, bold, italic }] } : b
    );
    onBlocksChange(next, [target.id]);
    onTypingPreview(target.id, newText);
  };

  const toggleBlockStyle = (idx: number, styleKey: "bold" | "italic") => {
    const target = blocks[idx];
    const nextVal = !(target.runs[0]?.[styleKey] ?? false);
    const next = blocks.map((b, i) =>
      i === idx
        ? {
            ...b,
            runs: b.runs.map((r) => ({ ...r, [styleKey]: nextVal })),
          }
        : b
    );
    onBlocksChange(next, [target.id], `Toggle ${styleKey}`);
  };

  const changeBlockType = (
    idx: number,
    newType: "heading" | "paragraph" | "list_item",
    listType: "bullet" | "number" | null = null
  ) => {
    const target = blocks[idx];
    const next = blocks.map((b, i) =>
      i === idx
        ? {
            ...b,
            type: newType,
            level: newType === "heading" ? 2 : 0,
            list_type: listType,
          }
        : b
    );
    onBlocksChange(next, [target.id], `Format as ${newType}`);
  };

  const moveBlock = (idx: number, dir: -1 | 1) => {
    const targetIdx = idx + dir;
    if (targetIdx < 0 || targetIdx >= blocks.length) return;
    const next = [...blocks];
    const [moved] = next.splice(idx, 1);
    next.splice(targetIdx, 0, moved);
    onBlocksChange(next, [moved.id], "Reordered paragraph");
  };

  const deleteBlock = (idx: number) => {
    const removed = blocks[idx];
    const next = blocks.filter((_, i) => i !== idx);
    onBlocksChange(next, [removed.id], "Deleted paragraph");
  };

  const addBlock = () => {
    const newId = `blk-${Math.random().toString(16).slice(2, 12)}`;
    const next: DocBlock[] = [
      ...blocks,
      {
        id: newId,
        type: "paragraph",
        level: 0,
        list_type: null,
        runs: [{ text: "Write your clause here...", bold: false, italic: false }],
      },
    ];
    onBlocksChange(next, [newId], "Added paragraph");
    setSelectedBlockId(newId);
  };

  const openApprovedCertificate = async () => {
    try {
      const q = activeBranch ? `?branch_id=${encodeURIComponent(activeBranch.id)}` : "";
      const cert = await apiFetch(`/api/documents/${doc.id}/approved-certificate${q}`);
      setCertificateData(cert);
    } catch (e: any) {
      onNotify("error", e.message || "Only partner-approved versions can generate a signed certificate.");
    }
  };

  const exportUrl = `${API_BASE}/api/documents/${doc.id}/export-docx?branch_id=${
    activeBranch?.id || ""
  }&token=${encodeURIComponent(token)}`;

  const downloadOriginalUrl = `${API_BASE}/api/documents/${doc.id}/download?token=${encodeURIComponent(
    token
  )}`;

  const compareMap = new Map(compareBlocks.map((b) => [b.id, blockText(b)]));

  return (
    <div className="editor-grid">
      {/* Main Document Paper Sheet */}
      <div className="paper-sheet" style={{ padding: "32px 40px" }}>
        {/* Clean Document Header */}
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 12,
            justifyContent: "space-between",
            alignItems: "center",
            paddingBottom: 18,
            borderBottom: "1px solid var(--border)",
            marginBottom: 22,
          }}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <h2
                className="font-serif-editorial"
                style={{ margin: 0, fontSize: 23, fontWeight: 500, letterSpacing: "-0.02em" }}
              >
                {doc.title.replace(/\.(docx|pdf)$/i, "").replace(/_/g, " ")}
              </h2>
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 500,
                  padding: "2px 9px",
                  borderRadius: 999,
                  background: doc.is_archived ? "#fef3c7" : "var(--surface-muted)",
                  color: doc.is_archived ? "#92400e" : "var(--ink-secondary)",
                  border: "1px solid var(--border)",
                }}
              >
                {doc.is_archived ? "Older Version" : `Version ${revisions[0]?.revision_number ?? 1}`}
              </span>
            </div>
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 4 }}>
              {doc.doc_type === "editable" ? "Editable Draft" : "Reference PDF"} · Click any paragraph to edit, comment, or ask AI
            </div>
          </div>

          <div style={{ display: "flex", gap: 7, alignItems: "center", flexWrap: "wrap" }}>
            {branches.length > 0 && (
              <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
                <GitBranch
                  size={13}
                  style={{ position: "absolute", left: 10, color: "var(--ink-muted)", pointerEvents: "none" }}
                />
                <select
                  value={activeBranch?.id || ""}
                  onChange={(e) => onSwitchBranch(e.target.value)}
                  style={{
                    padding: "6px 10px 6px 28px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                    fontWeight: 500,
                  }}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name} {b.is_merged ? "(merged)" : ""}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {canEdit && (
              <button
                onClick={() => setShowSaveBar((s) => !s)}
                className="btn-primary"
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  padding: "6px 12px",
                  fontSize: 12,
                }}
              >
                <Save size={13} /> Save Checkpoint
              </button>
            )}

            {doc.doc_type === "editable" && (
              <button
                onClick={() => onToggleRedline(!redlineOpen)}
                className={redlineOpen ? "btn-primary" : "btn-secondary"}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  padding: "6px 11px",
                  fontSize: 12,
                }}
              >
                <FileDiff size={13} /> Redline
              </button>
            )}

            <button
              onClick={() => setShowHistory((s) => !s)}
              className="btn-secondary"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "6px 11px",
                fontSize: 12,
                background: showHistory ? "var(--surface-muted)" : "var(--surface)",
              }}
            >
              <History size={13} /> History ({revisions.length})
            </button>

            {doc.doc_type === "editable" && (
              <button
                onClick={openApprovedCertificate}
                className="btn-secondary"
                title="Export Partner-Signed PDF Certificate"
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  padding: "6px 11px",
                  fontSize: 12,
                }}
              >
                <Award size={13} /> Signed PDF
              </button>
            )}

            <a
              href={doc.doc_type === "editable" ? exportUrl : downloadOriginalUrl}
              className="btn-secondary"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "6px 11px",
                textDecoration: "none",
                fontSize: 12,
              }}
            >
              <Download size={13} /> {doc.doc_type === "editable" ? "Word" : "Download"}
            </a>
          </div>
        </div>

        {/* Save Checkpoint Popover Bar */}
        {showSaveBar && canEdit && (
          <div
            style={{
              display: "flex",
              gap: 8,
              marginBottom: 16,
              padding: 10,
              background: "var(--bg)",
              borderRadius: 10,
              border: "1px solid var(--border)",
            }}
          >
            <input
              type="text"
              placeholder="What did you change? (e.g., Updated liability cap to INR 4,000,000)"
              value={versionNote}
              onChange={(e) => setVersionNote(e.target.value)}
              style={{
                flex: 1,
                padding: "7px 11px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--surface)",
                fontSize: 13,
              }}
            />
            <button
              onClick={() => {
                onSaveVersion(versionNote || "Saved checkpoint");
                setVersionNote("");
                setShowSaveBar(false);
              }}
              className="btn-primary"
              style={{ padding: "7px 14px", fontSize: 12, whiteSpace: "nowrap" }}
            >
              Save Version
            </button>
          </div>
        )}

        {/* Visual Word-by-Word Redline Diff Bar */}
        {redlineOpen && doc.doc_type === "editable" && (
          <div
            style={{
              background: "var(--bg)",
              border: "1px solid var(--border)",
              borderRadius: 10,
              padding: 12,
              marginBottom: 16,
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 10,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
              <FileDiff size={14} />
              <strong>Redline Comparison</strong>
              <span style={{ color: "var(--ink-muted)" }}>Comparing current draft against:</span>
              <select
                value={compareRevId}
                onChange={(e) => setCompareRevId(e.target.value)}
                style={{
                  padding: "4px 8px",
                  borderRadius: 6,
                  border: "1px solid var(--border)",
                  background: "var(--surface)",
                  fontSize: 12,
                }}
              >
                {revisions.map((r) => (
                  <option key={r.id} value={r.id}>
                    v{r.revision_number} — {r.change_note}
                  </option>
                ))}
              </select>
            </div>
            <div style={{ display: "flex", gap: 10, fontSize: 11 }}>
              <span style={{ background: "#dcfce7", color: "#166534", padding: "2px 7px", borderRadius: 4 }}>
                Added
              </span>
              <span
                style={{
                  background: "#fee2e2",
                  color: "#991b1b",
                  padding: "2px 7px",
                  borderRadius: 4,
                  textDecoration: "line-through",
                }}
              >
                Removed
              </span>
            </div>
          </div>
        )}

        {/* Concurrent Offline Conflict Banner */}
        {conflictState && (
          <div
            style={{
              background: "#fffbeb",
              border: "1px solid #fde68a",
              borderRadius: 12,
              padding: 14,
              marginBottom: 16,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600, fontSize: 13, color: "#92400e" }}>
              <AlertTriangle size={15} /> Two People Edited This Clause Offline
            </div>
            <p style={{ fontSize: 12, color: "#78350f", margin: "6px 0 10px" }}>
              Choose which version to keep so no one&apos;s work is lost:
            </p>
            {conflictState.conflicts?.map((c: any) => (
              <div
                key={c.block_id}
                style={{
                  background: "#ffffff",
                  border: "1px solid #fde68a",
                  borderRadius: 8,
                  padding: 10,
                  marginBottom: 8,
                  fontSize: 12,
                }}
              >
                <div><strong>Your offline edit:</strong> {c.source_text}</div>
                <div style={{ marginTop: 4 }}><strong>Latest saved copy:</strong> {c.target_text}</div>
              </div>
            ))}
            <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
              <button
                onClick={() => onResolveConcurrentConflict("mine")}
                className="btn-primary"
                style={{ padding: "6px 12px", fontSize: 12 }}
              >
                Keep My Edit
              </button>
              <button
                onClick={() => onResolveConcurrentConflict("server")}
                className="btn-secondary"
                style={{ padding: "6px 12px", fontSize: 12 }}
              >
                Use Latest Saved Copy
              </button>
            </div>
          </div>
        )}

        {/* Revision History Drawer */}
        {showHistory && (
          <div
            style={{
              background: "var(--bg)",
              border: "1px solid var(--border)",
              borderRadius: 12,
              padding: 12,
              marginBottom: 16,
              maxHeight: 220,
              overflowY: "auto",
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8 }}>
              Saved Versions ({activeBranch?.name})
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {revisions.map((r) => (
                <div
                  key={r.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "8px 10px",
                    background: "var(--surface)",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                >
                  <div>
                    <span style={{ fontWeight: 600 }}>v{r.revision_number}</span>
                    <span style={{ color: "var(--ink-muted)" }}> · {r.change_note}</span>
                    <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
                      {r.author_name} · {new Date(r.created_at).toLocaleTimeString()}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      onClick={() => {
                        setCompareRevId(r.id);
                        onToggleRedline(true);
                      }}
                      className="btn-secondary"
                      style={{ padding: "4px 8px", fontSize: 11 }}
                    >
                      Diff
                    </button>
                    {canEdit && r.id !== headRevisionId && (
                      <button
                        onClick={() => onRestoreRevision(r.id)}
                        className="btn-secondary"
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 4,
                          padding: "4px 8px",
                          fontSize: 11,
                        }}
                      >
                        <RotateCcw size={12} /> Restore
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* PDF Inline Preview if source_file */}
        {doc.doc_type === "source_file" && doc.mime_type === "application/pdf" ? (
          <iframe
            src={`${API_BASE}/api/documents/${doc.id}/preview?token=${encodeURIComponent(token)}`}
            style={{ width: "100%", height: 560, border: "1px solid var(--border)", borderRadius: 10 }}
            title={doc.title}
          />
        ) : redlineOpen ? (
          /* Visual Word-by-Word Redline View */
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {blocks.map((blk, idx) => {
              const currText = blockText(blk);
              const oldText = compareMap.get(blk.id) ?? "";
              const tokens = computeWordDiff(oldText, currText);

              return (
                <div
                  key={blk.id}
                  style={{
                    padding: "10px 14px",
                    borderRadius: 10,
                    border: "1px solid var(--border)",
                    background: "var(--surface)",
                  }}
                >
                  <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
                    <span
                      style={{
                        fontFamily: "var(--font-mono), monospace",
                        fontSize: 10,
                        color: "var(--ink-muted)",
                        minWidth: 18,
                        paddingTop: 4,
                      }}
                    >
                      {String(idx + 1).padStart(2, "0")}
                    </span>
                    <div
                      style={{
                        fontSize: blk.type === "heading" ? 17 : 14,
                        fontWeight: blk.type === "heading" ? 600 : 400,
                        lineHeight: 1.7,
                      }}
                    >
                      {tokens.map((tok, ti) => {
                        if (tok.type === "insert") {
                          return (
                            <span
                              key={ti}
                              style={{
                                background: "#dcfce7",
                                color: "#166534",
                                textDecoration: "underline",
                                padding: "1px 2px",
                                borderRadius: 3,
                              }}
                            >
                              {tok.text}
                            </span>
                          );
                        }
                        if (tok.type === "delete") {
                          return (
                            <span
                              key={ti}
                              style={{
                                background: "#fee2e2",
                                color: "#991b1b",
                                textDecoration: "line-through",
                                padding: "1px 2px",
                                borderRadius: 3,
                              }}
                            >
                              {tok.text}
                            </span>
                          );
                        }
                        return <span key={ti}>{tok.text}</span>;
                      })}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          /* Clean, Notion-like Document Flow */
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {blocks.map((blk, idx) => {
              const txt = blockText(blk);
              const isSelected = selectedBlockId === blk.id;
              const isHovered = hoveredBlockId === blk.id;
              const blockComments = comments.filter((c) => c.block_id === blk.id);
              const isBold = blk.runs[0]?.bold ?? false;
              const isItalic = blk.runs[0]?.italic ?? false;
              const showTools = isSelected || isHovered;
              const isPeerTypingHere = peerTyping && peerTyping.block_id === blk.id;

              return (
                <div
                  key={blk.id}
                  onClick={() => setSelectedBlockId(blk.id)}
                  onMouseEnter={() => setHoveredBlockId(blk.id)}
                  onMouseLeave={() => setHoveredBlockId(null)}
                  style={{
                    borderRadius: 10,
                    padding: showTools ? "10px 12px" : "6px 12px",
                    background: isPeerTypingHere
                      ? "#f0fdf4"
                      : isSelected
                      ? "#fafafa"
                      : isHovered
                      ? "var(--bg)"
                      : "transparent",
                    border: isPeerTypingHere
                      ? "1px solid #86efac"
                      : isSelected
                      ? "1px solid #a1a1aa"
                      : isHovered
                      ? "1px solid var(--border)"
                      : "1px solid transparent",
                    transition: "all 150ms ease",
                  }}
                >
                  {(showTools || blockComments.length > 0 || isPeerTypingHere) && (
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        marginBottom: 6,
                        gap: 8,
                        flexWrap: "wrap",
                        minHeight: 24,
                      }}
                    >
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        {showTools && (
                          <span style={{ color: "var(--ink-muted)", fontSize: 11, fontWeight: 500 }}>
                            {blk.type === "heading"
                              ? `Heading ${blk.level || 1}`
                              : blk.type === "list_item"
                              ? blk.list_type === "bullet"
                                ? "Bullet"
                                : "Numbered"
                              : "Paragraph"}
                          </span>
                        )}
                        {isPeerTypingHere && (
                          <span
                            style={{
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 5,
                              background: "#dcfce7",
                              color: "#166534",
                              padding: "1px 8px",
                              borderRadius: 999,
                              fontSize: 11,
                              fontWeight: 600,
                            }}
                          >
                            <span className="pulse-dot" /> {peerTyping.user_name} is editing...
                          </span>
                        )}
                        {blockComments.length > 0 && (
                          <span
                            style={{
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 4,
                              background: "#fef3c7",
                              color: "#92400e",
                              padding: "1px 8px",
                              borderRadius: 999,
                              fontSize: 11,
                              fontWeight: 600,
                            }}
                          >
                            <MessageSquare size={10} /> {blockComments.length}
                          </span>
                        )}
                      </div>

                      {canEdit && showTools && (
                        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
                          <button
                            title="Bold"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleBlockStyle(idx, "bold");
                            }}
                            style={{
                              padding: "3px 6px",
                              borderRadius: 6,
                              border: "1px solid var(--border)",
                              background: isBold ? "var(--primary)" : "var(--surface)",
                              color: isBold ? "#fff" : "var(--ink)",
                            }}
                          >
                            <Bold size={12} />
                          </button>
                          <button
                            title="Italic"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleBlockStyle(idx, "italic");
                            }}
                            style={{
                              padding: "3px 6px",
                              borderRadius: 6,
                              border: "1px solid var(--border)",
                              background: isItalic ? "var(--primary)" : "var(--surface)",
                              color: isItalic ? "#fff" : "var(--ink)",
                            }}
                          >
                            <Italic size={12} />
                          </button>
                          <select
                            value={
                              blk.type === "list_item"
                                ? `list_${blk.list_type || "bullet"}`
                                : blk.type
                            }
                            onChange={(e) => {
                              const v = e.target.value;
                              if (v === "list_bullet") changeBlockType(idx, "list_item", "bullet");
                              else if (v === "list_number") changeBlockType(idx, "list_item", "number");
                              else changeBlockType(idx, v as "heading" | "paragraph", null);
                            }}
                            style={{
                              fontSize: 11,
                              border: "1px solid var(--border)",
                              borderRadius: 6,
                              padding: "2px 6px",
                              background: "var(--surface)",
                            }}
                          >
                            <option value="paragraph">Text</option>
                            <option value="heading">Heading</option>
                            <option value="list_bullet">Bullet</option>
                            <option value="list_number">Numbered</option>
                          </select>
                          <button
                            title="Move Up"
                            onClick={(e) => {
                              e.stopPropagation();
                              moveBlock(idx, -1);
                            }}
                            className="btn-secondary"
                            style={{ padding: "3px 5px", borderRadius: 6 }}
                          >
                            <ArrowUp size={12} />
                          </button>
                          <button
                            title="Move Down"
                            onClick={(e) => {
                              e.stopPropagation();
                              moveBlock(idx, 1);
                            }}
                            className="btn-secondary"
                            style={{ padding: "3px 5px", borderRadius: 6 }}
                          >
                            <ArrowDown size={12} />
                          </button>
                          {permissions.includes("ai_rewrite") && (
                            <button
                              title="Inline AI Rewrite"
                              onClick={(e) => {
                                e.stopPropagation();
                                setInlineAIBlockId(inlineAIBlockId === blk.id ? null : blk.id);
                                setInlineAIResult(null);
                              }}
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 4,
                                padding: "3px 8px",
                                borderRadius: 6,
                                border: "1px solid var(--border)",
                                background: "var(--surface-muted)",
                                color: "var(--ink)",
                                fontSize: 11,
                                fontWeight: 500,
                              }}
                            >
                              <Sparkles size={11} /> Ask AI
                            </button>
                          )}
                          <button
                            title="Delete"
                            onClick={(e) => {
                              e.stopPropagation();
                              deleteBlock(idx);
                            }}
                            style={{
                              padding: "3px 5px",
                              borderRadius: 6,
                              border: "1px solid #fecaca",
                              background: "#fef2f2",
                              color: "#dc2626",
                            }}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
                    <span
                      style={{
                        fontFamily: "var(--font-mono), monospace",
                        fontSize: 10,
                        color: isSelected ? "var(--primary)" : "#cbd5e1",
                        minWidth: 18,
                        paddingTop: blk.type === "heading" ? 5 : 4,
                        userSelect: "none",
                        fontWeight: 600,
                      }}
                    >
                      {String(idx + 1).padStart(2, "0")}
                    </span>
                    {blk.type === "list_item" && (
                      <span style={{ color: "var(--ink-muted)", fontWeight: 600, fontSize: 14, paddingTop: 2 }}>
                        {blk.list_type === "bullet" ? "•" : `${idx + 1}.`}
                      </span>
                    )}
                    {canEdit ? (
                      <textarea
                        value={isPeerTypingHere ? peerTyping.preview_text : txt}
                        onChange={(e) => updateBlockText(idx, e.target.value)}
                        rows={Math.max(1, Math.ceil((isPeerTypingHere ? peerTyping.preview_text : txt).length / 72))}
                        style={{
                          width: "100%",
                          border: "none",
                          outline: "none",
                          boxShadow: "none",
                          resize: "none",
                          background: "transparent",
                          fontSize: blk.type === "heading" ? 17 : 14,
                          fontWeight: blk.type === "heading" || isBold ? 600 : 400,
                          fontStyle: isItalic ? "italic" : "normal",
                          lineHeight: 1.65,
                          color: "var(--ink)",
                          padding: 0,
                        }}
                      />
                    ) : (
                      <div
                        style={{
                          fontSize: blk.type === "heading" ? 17 : 14,
                          fontWeight: blk.type === "heading" || isBold ? 600 : 400,
                          fontStyle: isItalic ? "italic" : "normal",
                          lineHeight: 1.65,
                        }}
                      >
                        {isPeerTypingHere ? peerTyping.preview_text : txt}
                      </div>
                    )}
                  </div>

                  {/* Inline AI Rewrite Diff Popover */}
                  {inlineAIBlockId === blk.id && (
                    <div
                      onClick={(e) => e.stopPropagation()}
                      style={{
                        marginTop: 10,
                        marginLeft: 28,
                        padding: 12,
                        borderRadius: 10,
                        background: "var(--bg)",
                        border: "1px solid var(--border)",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                        <span style={{ fontSize: 12, fontWeight: 600, display: "flex", alignItems: "center", gap: 5 }}>
                          <Sparkles size={13} /> Inline AI Rewrite
                        </span>
                        <button
                          onClick={() => {
                            setInlineAIBlockId(null);
                            setInlineAIResult(null);
                          }}
                          style={{ background: "none", border: "none", color: "var(--ink-muted)" }}
                        >
                          <X size={14} />
                        </button>
                      </div>

                      <div style={{ display: "flex", gap: 6 }}>
                        <input
                          type="text"
                          value={inlineAIInstruction}
                          onChange={(e) => setInlineAIInstruction(e.target.value)}
                          placeholder="How should AI rewrite this clause?"
                          style={{
                            flex: 1,
                            padding: "6px 10px",
                            borderRadius: 8,
                            border: "1px solid var(--border)",
                            background: "var(--surface)",
                            fontSize: 12,
                          }}
                        />
                        <button
                          disabled={inlineAILoading}
                          onClick={async () => {
                            setInlineAILoading(true);
                            try {
                              const res = await onRunInlineAI(blk.id, txt, inlineAIInstruction);
                              setInlineAIResult({
                                aiId: res.aiId,
                                originalText: txt,
                                proposedText: res.proposedText,
                              });
                            } finally {
                              setInlineAILoading(false);
                            }
                          }}
                          className="btn-primary"
                          style={{ padding: "6px 12px", fontSize: 12, whiteSpace: "nowrap" }}
                        >
                          {inlineAILoading ? "Rewriting..." : "Generate"}
                        </button>
                      </div>

                      {inlineAIResult && (
                        <div
                          style={{
                            marginTop: 10,
                            padding: 10,
                            borderRadius: 8,
                            background: "var(--surface)",
                            border: "1px solid var(--border)",
                            fontSize: 13,
                            lineHeight: 1.6,
                          }}
                        >
                          <div style={{ fontSize: 11, color: "var(--ink-muted)", marginBottom: 4 }}>
                            Redline diff (Original vs Proposed):
                          </div>
                          <div>
                            {computeWordDiff(inlineAIResult.originalText, inlineAIResult.proposedText).map((tok, ti) =>
                              tok.type === "insert" ? (
                                <span
                                  key={ti}
                                  style={{ background: "#dcfce7", color: "#166534", padding: "1px 2px", borderRadius: 3 }}
                                >
                                  {tok.text}
                                </span>
                              ) : tok.type === "delete" ? (
                                <span
                                  key={ti}
                                  style={{
                                    background: "#fee2e2",
                                    color: "#991b1b",
                                    textDecoration: "line-through",
                                    padding: "1px 2px",
                                    borderRadius: 3,
                                  }}
                                >
                                  {tok.text}
                                </span>
                              ) : (
                                <span key={ti}>{tok.text}</span>
                              )
                            )}
                          </div>
                          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                            <button
                              onClick={async () => {
                                await onAcceptInlineAI(inlineAIResult.aiId);
                                setInlineAIBlockId(null);
                                setInlineAIResult(null);
                              }}
                              className="btn-primary"
                              style={{ padding: "5px 11px", fontSize: 11 }}
                            >
                              Accept &amp; Save Revision
                            </button>
                            <button
                              onClick={async () => {
                                await onRejectInlineAI(inlineAIResult.aiId);
                                setInlineAIBlockId(null);
                                setInlineAIResult(null);
                              }}
                              className="btn-secondary"
                              style={{ padding: "5px 11px", fontSize: 11 }}
                            >
                              Reject
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}

            {canEdit && (
              <button
                onClick={addBlock}
                className="btn-secondary"
                style={{
                  marginTop: 8,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 6,
                  padding: 10,
                  borderStyle: "dashed",
                  borderRadius: 10,
                  fontSize: 13,
                  color: "var(--ink-muted)",
                }}
              >
                <Plus size={14} /> Add Paragraph
              </button>
            )}
          </div>
        )}
      </div>

      {/* Right Sidebar: Live Formatted Preview / Reference File & Comments */}
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {/* Live Preview & Reference File Switcher Card */}
        <div className="card" style={{ padding: 16 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              paddingBottom: 10,
              borderBottom: "1px solid var(--border)",
              marginBottom: 12,
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", gap: 4, background: "var(--surface-muted)", padding: 3, borderRadius: 8 }}>
              <button
                onClick={() => setRightMode("live_preview")}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  padding: "4px 9px",
                  borderRadius: 6,
                  border: "none",
                  background: activeRightMode === "live_preview" ? "var(--surface)" : "transparent",
                  color: activeRightMode === "live_preview" ? "var(--ink)" : "var(--ink-muted)",
                  fontSize: 12,
                  fontWeight: 600,
                  boxShadow: activeRightMode === "live_preview" ? "var(--shadow-sm)" : "none",
                }}
              >
                <Eye size={13} /> Live Preview
              </button>
              <button
                onClick={() => setRightMode("reference")}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  padding: "4px 9px",
                  borderRadius: 6,
                  border: "none",
                  background: activeRightMode === "reference" ? "var(--surface)" : "transparent",
                  color: activeRightMode === "reference" ? "var(--ink)" : "var(--ink-muted)",
                  fontSize: 12,
                  fontWeight: 600,
                  boxShadow: activeRightMode === "reference" ? "var(--shadow-sm)" : "none",
                }}
              >
                <FileText size={13} /> Reference File
              </button>
            </div>

            {activeRightMode === "live_preview" ? (
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  fontSize: 10,
                  fontWeight: 600,
                  color: "#15803d",
                  background: "#f0fdf4",
                  border: "1px solid #bbf7d0",
                  padding: "2px 8px",
                  borderRadius: 999,
                }}
              >
                <span className="pulse-dot" /> {totalWords} words
              </span>
            ) : (
              <select
                value={sourcePreviewDocId || ""}
                onChange={(e) => {
                  onSelectSourcePreview(e.target.value || null);
                  setRightMode("reference");
                }}
                style={{
                  maxWidth: 165,
                  padding: "4px 8px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  fontSize: 11,
                }}
              >
                <option value="">Choose a file...</option>
                {allDocuments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title} {d.is_archived ? "(Older)" : ""}
                  </option>
                ))}
              </select>
            )}
          </div>

          {activeRightMode === "live_preview" ? (
            <div
              style={{
                background: "#fcfcfb",
                border: "1px solid var(--border)",
                borderRadius: 12,
                padding: "26px 28px",
                minHeight: 520,
                maxHeight: 680,
                overflowY: "auto",
              }}
            >
              <div
                className="font-serif-editorial"
                style={{
                  fontSize: 21,
                  fontWeight: 500,
                  paddingBottom: 12,
                  borderBottom: "1px solid var(--border)",
                  marginBottom: 16,
                  color: "var(--ink)",
                }}
              >
                {doc.title.replace(/\.(docx|pdf)$/i, "").replace(/_/g, " ")}
              </div>

              {blocks.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                  Start typing in the editor on the left to see live formatted output here.
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  {(() => {
                    let numIdx = 0;
                    return blocks.map((blk) => {
                      const isActive = selectedBlockId === blk.id;
                      const isPeerHere = peerTyping && peerTyping.block_id === blk.id;
                      if (blk.type === "list_item" && blk.list_type === "number") {
                        numIdx += 1;
                      } else {
                        numIdx = 0;
                      }
                      const renderedRuns = isPeerHere ? (
                        <span>{peerTyping.preview_text}</span>
                      ) : (
                        blk.runs.map((r, rIdx) => (
                          <span
                            key={rIdx}
                            style={{
                              fontWeight: blk.type === "heading" || r.bold ? 600 : 400,
                              fontStyle: r.italic ? "italic" : "normal",
                            }}
                          >
                            {r.text}
                          </span>
                        ))
                      );

                      return (
                        <div
                          key={blk.id}
                          style={{
                            paddingLeft: isActive || isPeerHere ? 12 : 0,
                            borderLeft: isPeerHere
                              ? "2.5px solid #16a34a"
                              : isActive
                              ? "2.5px solid var(--ink)"
                              : "2.5px solid transparent",
                            transition: "all 120ms ease",
                            fontSize: blk.type === "heading" ? 16 : 14,
                            lineHeight: 1.7,
                            color: "var(--ink)",
                          }}
                        >
                          {blk.type === "list_item" ? (
                            <div style={{ display: "flex", gap: 8, paddingLeft: 8 }}>
                              <span style={{ color: "var(--ink-muted)", fontWeight: 600 }}>
                                {blk.list_type === "bullet" ? "•" : `${numIdx}.`}
                              </span>
                              <div>{renderedRuns}</div>
                            </div>
                          ) : (
                            renderedRuns
                          )}
                        </div>
                      );
                    });
                  })()}
                </div>
              )}
            </div>
          ) : selectedSourceDoc ? (
            selectedSourceDoc.mime_type === "application/pdf" ? (
              <iframe
                src={`${API_BASE}/api/documents/${selectedSourceDoc.id}/preview?token=${encodeURIComponent(token)}`}
                style={{ width: "100%", height: 520, border: "1px solid var(--border)", borderRadius: 10 }}
                title={selectedSourceDoc.title}
              />
            ) : (
              <div style={{ fontSize: 12, color: "var(--ink-muted)", lineHeight: 1.5 }}>
                <div style={{ fontWeight: 600, color: "var(--ink)" }}>{selectedSourceDoc.title}</div>
                <div>
                  Version {selectedSourceDoc.source_revision}
                  {selectedSourceDoc.is_archived ? " · Older Version" : ""}
                </div>
                <a
                  href={`${API_BASE}/api/documents/${selectedSourceDoc.id}/download?token=${encodeURIComponent(token)}`}
                  className="btn-secondary"
                  style={{
                    marginTop: 10,
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    padding: "6px 10px",
                    textDecoration: "none",
                    fontSize: 12,
                  }}
                >
                  <Download size={12} /> Download File
                </a>
              </div>
            )
          ) : (
            <div style={{ fontSize: 12, color: "var(--ink-muted)", lineHeight: 1.55 }}>
              Pick a client note or PDF above to view it side-by-side while editing.
            </div>
          )}
        </div>

        {/* Comments Card */}
        <div className="card" style={{ padding: 16 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              paddingBottom: 10,
              borderBottom: "1px solid var(--border)",
              marginBottom: 12,
            }}
          >
            <div style={{ fontWeight: 600, fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
              <MessageSquare size={15} color="#52525b" /> Comments
            </div>
            <span
              style={{
                fontSize: 11,
                fontWeight: 600,
                padding: "2px 8px",
                borderRadius: 999,
                background: "var(--surface-muted)",
                color: "var(--ink-muted)",
              }}
            >
              {comments.length}
            </span>
          </div>

          {canComment && (
            <div style={{ marginBottom: 12 }}>
              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginBottom: 6 }}>
                {selectedBlockId
                  ? "Replying to selected paragraph"
                  : "Click any paragraph on the left to add a comment"}
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  type="text"
                  placeholder="Write a comment..."
                  value={commentText}
                  onChange={(e) => setCommentText(e.target.value)}
                  disabled={!selectedBlockId}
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
                  disabled={!selectedBlockId || !commentText.trim()}
                  onClick={() => {
                    const blk = blocks.find((b) => b.id === selectedBlockId);
                    if (!blk) return;
                    onAddComment(blk.id, blockText(blk).slice(0, 140), commentText);
                    setCommentText("");
                  }}
                  className="btn-primary"
                  style={{ padding: "7px 12px", fontSize: 12 }}
                >
                  Post
                </button>
              </div>
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 360, overflowY: "auto" }}>
            {comments.length === 0 && (
              <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                No comments yet. Select a paragraph to start a discussion.
              </div>
            )}
            {comments.map((c) => (
              <div
                key={c.id}
                style={{
                  border: c.anchor_status === "UNRESOLVED" ? "1px solid #fcd34d" : "1px solid var(--border)",
                  background: c.status === "RESOLVED" ? "var(--bg)" : "var(--surface)",
                  borderRadius: 10,
                  padding: 10,
                  fontSize: 12,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 5, gap: 6 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span className="avatar-circle">{getInitials(c.author_name)}</span>
                    <span style={{ fontWeight: 600 }}>{c.author_name}</span>
                  </div>
                  <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                    {c.anchor_status === "UNRESOLVED" && (
                      <span
                        style={{
                          background: "#fef3c7",
                          color: "#92400e",
                          padding: "2px 6px",
                          borderRadius: 999,
                          fontSize: 10,
                          fontWeight: 600,
                        }}
                      >
                        Paragraph deleted
                      </span>
                    )}
                    <span
                      style={{
                        background: c.status === "RESOLVED" ? "#dcfce7" : "var(--surface-muted)",
                        color: c.status === "RESOLVED" ? "#166534" : "var(--ink)",
                        padding: "2px 7px",
                        borderRadius: 999,
                        fontSize: 10,
                        fontWeight: 600,
                      }}
                    >
                      {c.status === "RESOLVED" ? "Resolved" : "Open"}
                    </span>
                  </div>
                </div>
                <div style={{ fontSize: 11, color: "var(--ink-muted)", fontStyle: "italic", marginBottom: 4 }}>
                  “{c.quote_snapshot}”
                </div>
                <div style={{ lineHeight: 1.5 }}>{c.body}</div>
                {canResolve && (
                  <button
                    onClick={() => onToggleComment(c.id, c.status === "OPEN" ? "RESOLVED" : "OPEN")}
                    className="btn-secondary"
                    style={{
                      marginTop: 8,
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 4,
                      padding: "4px 8px",
                      borderRadius: 6,
                      fontSize: 11,
                    }}
                  >
                    <Check size={11} /> {c.status === "OPEN" ? "Mark Resolved" : "Reopen"}
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Partner-Approved Certificate Print Modal */}
      {certificateData && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(9, 9, 11, 0.45)",
            backdropFilter: "blur(3px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 90,
            padding: 20,
          }}
        >
          <div className="paper-sheet" style={{ width: "100%", maxWidth: 680, maxHeight: "88vh", overflowY: "auto", padding: 32 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  fontSize: 11,
                  fontWeight: 600,
                  padding: "4px 10px",
                  borderRadius: 999,
                  background: "#dcfce7",
                  color: "#166534",
                }}
              >
                <Award size={13} /> Partner-Approved Execution Certificate
              </span>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  onClick={() => window.print()}
                  className="btn-primary"
                  style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 12px", fontSize: 12 }}
                >
                  <Printer size={13} /> Print / Save PDF
                </button>
                <button
                  onClick={() => setCertificateData(null)}
                  className="btn-secondary"
                  style={{ padding: "6px 10px", fontSize: 12 }}
                >
                  Close
                </button>
              </div>
            </div>

            <div style={{ border: "1px solid var(--border)", borderRadius: 10, padding: 14, background: "var(--bg)", fontSize: 12, marginBottom: 18 }}>
              <div><strong>Firm:</strong> {certificateData.firm_name} · <strong>Client:</strong> {certificateData.client_name}</div>
              <div style={{ marginTop: 4 }}><strong>Document:</strong> {certificateData.document_title} (Branch <code>{certificateData.branch_name}</code> · v{certificateData.revision_number})</div>
              <div style={{ marginTop: 4 }}><strong>Approved By:</strong> {certificateData.partner_name} on {new Date(certificateData.approved_at).toLocaleString()}</div>
              <div style={{ marginTop: 4 }}><strong>Verification Hash:</strong> <code>{certificateData.content_hash}</code></div>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {certificateData.blocks.map((blk: DocBlock) => (
                <div
                  key={blk.id}
                  style={{
                    fontSize: blk.type === "heading" ? 16 : 13.5,
                    fontWeight: blk.type === "heading" ? 600 : 400,
                    lineHeight: 1.65,
                  }}
                >
                  {blk.runs.map((r, i) => (
                    <span key={i} style={{ fontWeight: r.bold ? 600 : undefined, fontStyle: r.italic ? "italic" : undefined }}>
                      {r.text}
                    </span>
                  ))}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
