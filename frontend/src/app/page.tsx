"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ChevronRight,
  FileText,
  FolderPlus,
  GitBranch,
  LogOut,
  Menu,
  Search,
  Sparkles,
  Table2,
  Upload,
  Users,
  X,
} from "lucide-react";
import AISuggestionsPanel from "@/components/AISuggestionsPanel";
import BranchesMergePanel from "@/components/BranchesMergePanel";
import CommandPalette from "@/components/CommandPalette";
import EditorPanel from "@/components/EditorPanel";
import ReviewTablePanel from "@/components/ReviewTablePanel";
import TeamAccessPanel from "@/components/TeamAccessPanel";
import { apiFetch, getStoredToken, setStoredToken, WS_BASE } from "@/lib/api";
import { signInWithGoogleFirebase } from "@/lib/firebase";
import {
  DocBlock,
  DocumentItem,
  MatterSummary,
  UserInfo,
} from "@/types/workspace";

type TabKey = "editor" | "review_table" | "branches" | "ai" | "team";

export default function WorkspacePage() {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [matters, setMatters] = useState<MatterSummary[]>([]);
  const [testAccounts, setTestAccounts] = useState<any[]>([]);
  const [loginEmail, setLoginEmail] = useState("maya@mehtarao.example");
  const [loginPassword, setLoginPassword] = useState("VaidhTest@2026");

  const [activeMatterId, setActiveMatterId] = useState<string>("");
  const [matterOverview, setMatterOverview] = useState<any | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey>("editor");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [selectedDocId, setSelectedDocId] = useState<string>("");
  const [selectedBranchId, setSelectedBranchId] = useState<string>("");
  const [docWorkspace, setDocWorkspace] = useState<any | null>(null);
  const [blocks, setBlocks] = useState<DocBlock[]>([]);
  const [headRevisionId, setHeadRevisionId] = useState<string>("");
  const [sourcePreviewDocId, setSourcePreviewDocId] = useState<string | null>(null);

  const [reviewTable, setReviewTable] = useState<any[]>([]);
  const [selectedReviewDetail, setSelectedReviewDetail] = useState<any | null>(null);
  const [contexts, setContexts] = useState<any[]>([]);
  const [aiRequests, setAiRequests] = useState<any[]>([]);

  // Real-time & Offline state (Task 03)
  const [isOffline, setIsOffline] = useState(false);
  const [syncStatus, setSyncStatus] = useState<"saved" | "saving" | "offline" | "error">("saved");
  const [onlineUsers, setOnlineUsers] = useState<{ user_id: string; name: string }[]>([]);
  const [pendingOfflineEdit, setPendingOfflineEdit] = useState<{
    documentId: string;
    branchId: string;
    baseRevisionId: string;
    blocks: DocBlock[];
    editedIds: string[];
    changeNote: string;
    clientOpId: string;
  } | null>(null);
  const [conflictState, setConflictState] = useState<any | null>(null);

  // UI Helpers
  const [banner, setBanner] = useState<{ type: "info" | "error" | "success"; text: string } | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<any[] | null>(null);
  const [newFolderName, setNewFolderName] = useState("");
  const [replaceDocId, setReplaceDocId] = useState<string>("");
  const [showAddFileModal, setShowAddFileModal] = useState(false);
  const [latestInviteToken, setLatestInviteToken] = useState<string | null>(null);
  const [shareLinks, setShareLinks] = useState<any[]>([]);
  const [latestShareToken, setLatestShareToken] = useState<string | null>(null);

  // Extra features: Command Palette, Redline, Live Typing, Client Share View
  const [cmdOpen, setCmdOpen] = useState(false);
  const [redlineOpen, setRedlineOpen] = useState(false);
  const [peerTyping, setPeerTyping] = useState<{
    user_id: string;
    user_name: string;
    block_id: string;
    preview_text: string;
  } | null>(null);
  const [shareViewToken, setShareViewToken] = useState<string | null>(null);
  const [shareViewData, setShareViewData] = useState<any | null>(null);
  const [shareViewError, setShareViewError] = useState<string | null>(null);

  // AI Modal
  const [aiModal, setAiModal] = useState<{ blockId: string; selectedText: string } | null>(null);
  const [aiInstruction, setAiInstruction] = useState("Make this clause clearer without changing the liability amount.");
  const [aiSelectedCtxIds, setAiSelectedCtxIds] = useState<string[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const editTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const peerTypingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const notify = (type: "info" | "error" | "success", text: string) => {
    setBanner({ type, text });
  };

  useEffect(() => {
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const st = params.get("share");
      if (st) {
        setShareViewToken(st);
        apiFetch(`/api/share/${encodeURIComponent(st)}`)
          .then(setShareViewData)
          .catch((e: any) => setShareViewError(e.message || "Share link invalid or expired."));
        return;
      }
    }

    apiFetch("/api/auth/test-accounts")
      .then(setTestAccounts)
      .catch(() => {});

    const tok = getStoredToken();
    if (tok) {
      apiFetch("/api/auth/me")
        .then((res) => {
          setUser(res.user);
          setMatters(res.matters);
          if (res.matters.length > 0) setActiveMatterId(res.matters[0].id);
        })
        .catch(() => setStoredToken(""));
    }
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const loadMatter = useCallback(async (matterId: string) => {
    if (!matterId) return;
    try {
      const [ov, rt, ctxs, ais, sls] = await Promise.all([
        apiFetch(`/api/matters/${matterId}`),
        apiFetch(`/api/matters/${matterId}/review-table`),
        apiFetch(`/api/matters/${matterId}/contexts`),
        apiFetch(`/api/matters/${matterId}/ai-requests`),
        apiFetch(`/api/matters/${matterId}/share-links`),
      ]);
      setMatterOverview(ov);
      setReviewTable(rt);
      setContexts(ctxs);
      setAiRequests(ais);
      setShareLinks(sls);
      setSearchResults(null);
      setSelectedReviewDetail(null);

      const docs: DocumentItem[] = ov.documents || [];
      if (docs.length > 0) {
        const firstEditable = docs.find((d) => d.doc_type === "editable" && !d.is_archived) || docs[0];
        setSelectedDocId(firstEditable.id);
        setSelectedBranchId("");
      } else {
        setSelectedDocId("");
        setDocWorkspace(null);
      }
    } catch (e: any) {
      notify("error", e.message || "Failed to load case.");
    }
  }, []);

  useEffect(() => {
    if (activeMatterId && user) {
      loadMatter(activeMatterId);
    }
  }, [activeMatterId, user, loadMatter]);

  const loadDocumentWorkspace = useCallback(async (docId: string, branchId?: string) => {
    if (!docId) return;
    try {
      const q = branchId ? `?branch_id=${encodeURIComponent(branchId)}` : "";
      const wsData = await apiFetch(`/api/documents/${docId}/workspace${q}`);
      setDocWorkspace(wsData);
      if (wsData.active_branch) {
        setSelectedBranchId(wsData.active_branch.id);
      }
      if (wsData.head_revision) {
        setBlocks(wsData.head_revision.blocks || []);
        setHeadRevisionId(wsData.head_revision.id);
      } else {
        setBlocks([]);
        setHeadRevisionId("");
      }
      setOnlineUsers(wsData.online_users || []);
      setConflictState(null);
    } catch (e: any) {
      notify("error", e.message || "Cannot open document.");
    }
  }, []);

  useEffect(() => {
    if (selectedDocId && user) {
      loadDocumentWorkspace(selectedDocId, selectedBranchId || undefined);
    }
  }, [selectedDocId, selectedBranchId, user, loadDocumentWorkspace]);

  // WebSocket Connection
  useEffect(() => {
    if (!user || !selectedDocId || !selectedBranchId || isOffline) {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      return;
    }

    const token = getStoredToken();
    const url = `${WS_BASE}/ws/documents/${selectedDocId}/branches/${selectedBranchId}?token=${encodeURIComponent(token)}`;
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === "presence") {
          setOnlineUsers(msg.online_users || []);
        } else if (msg.type === "peer_typing") {
          if (msg.user_id !== user.id) {
            setPeerTyping({
              user_id: msg.user_id,
              user_name: msg.user_name,
              block_id: msg.block_id,
              preview_text: msg.preview_text,
            });
            if (peerTypingTimerRef.current) clearTimeout(peerTypingTimerRef.current);
            peerTypingTimerRef.current = setTimeout(() => setPeerTyping(null), 2000);
          }
        } else if (msg.type === "doc_updated") {
          if (msg.author_id !== user.id) {
            setPeerTyping(null);
            setBlocks(msg.blocks || []);
            setHeadRevisionId(msg.revision_id);
            notify("info", `${msg.author_name} updated the draft (Rev #${msg.revision_number}).`);
          }
        } else if (msg.type === "comments_updated") {
          loadDocumentWorkspace(selectedDocId, selectedBranchId);
        } else if (msg.type === "access_revoked") {
          notify("error", "Access revoked by Partner! Unsent edits cannot be saved and reads are blocked.");
          setMatterOverview(null);
          setDocWorkspace(null);
          apiFetch("/api/auth/me").then((r) => {
            setMatters(r.matters);
            setActiveMatterId(r.matters[0]?.id || "");
          });
        }
      } catch {
        // ignore
      }
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [user, selectedDocId, selectedBranchId, isOffline, loadDocumentWorkspace]);

  const flushPendingOfflineEdit = useCallback(async () => {
    if (!pendingOfflineEdit) {
      setSyncStatus("saved");
      return;
    }
    setSyncStatus("saving");
    try {
      const res = await apiFetch(
        `/api/documents/${pendingOfflineEdit.documentId}/branches/${pendingOfflineEdit.branchId}/edit`,
        {
          method: "POST",
          body: JSON.stringify({
            client_op_id: pendingOfflineEdit.clientOpId,
            base_revision_id: pendingOfflineEdit.baseRevisionId,
            blocks: pendingOfflineEdit.blocks,
            edited_block_ids: pendingOfflineEdit.editedIds,
            change_note: pendingOfflineEdit.changeNote,
          }),
        }
      );
      setPendingOfflineEdit(null);
      setHeadRevisionId(res.revision_id);
      setBlocks(res.blocks);
      setSyncStatus("saved");
      notify("success", `Reconnected! Pending offline edit saved as Rev #${res.revision_number}.`);
      loadDocumentWorkspace(pendingOfflineEdit.documentId, pendingOfflineEdit.branchId);
    } catch (e: any) {
      if (e.status === 409 && e.detail?.code === "CONCURRENT_EDIT_CONFLICT") {
        setConflictState({
          ...e.detail,
          pendingEdit: pendingOfflineEdit,
        });
        setSyncStatus("error");
        notify("error", "Offline conflict detected! Both edits are preserved for your decision.");
      } else if (e.status === 403) {
        setPendingOfflineEdit(null);
        setSyncStatus("error");
        notify("error", "Reconnect blocked (403 Access Denied): Your pending offline edit was NOT saved because your case access was removed.");
        apiFetch("/api/auth/me").then((r) => {
          setMatters(r.matters);
          setActiveMatterId(r.matters[0]?.id || "");
        });
      } else {
        setSyncStatus("error");
        notify("error", e.message);
      }
    }
  }, [pendingOfflineEdit, loadDocumentWorkspace]);

  useEffect(() => {
    const handleOffline = () => {
      setIsOffline(true);
      setSyncStatus("offline");
      notify("info", "Browser is offline. Edits remain in this tab until you reconnect.");
    };
    const handleOnline = () => {
      setIsOffline(false);
      flushPendingOfflineEdit();
    };
    window.addEventListener("offline", handleOffline);
    window.addEventListener("online", handleOnline);
    return () => {
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("online", handleOnline);
    };
  }, [flushPendingOfflineEdit]);

  const handleBlocksChange = (nextBlocks: DocBlock[], editedIds: string[], changeNote = "Live edit") => {
    setBlocks(nextBlocks);
    if (!selectedDocId || !selectedBranchId) return;

    const opId = `op-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;

    if (isOffline) {
      setSyncStatus("offline");
      setPendingOfflineEdit({
        documentId: selectedDocId,
        branchId: selectedBranchId,
        baseRevisionId: pendingOfflineEdit?.baseRevisionId || headRevisionId,
        blocks: nextBlocks,
        editedIds,
        changeNote,
        clientOpId: pendingOfflineEdit?.clientOpId || opId,
      });
      return;
    }

    setSyncStatus("saving");
    if (editTimerRef.current) clearTimeout(editTimerRef.current);
    editTimerRef.current = setTimeout(async () => {
      try {
        const res = await apiFetch(
          `/api/documents/${selectedDocId}/branches/${selectedBranchId}/edit`,
          {
            method: "POST",
            body: JSON.stringify({
              client_op_id: opId,
              base_revision_id: headRevisionId,
              blocks: nextBlocks,
              edited_block_ids: editedIds,
              change_note: changeNote,
            }),
          }
        );
        setHeadRevisionId(res.revision_id);
        setSyncStatus("saved");
      } catch (e: any) {
        if (e.status === 409 && e.detail?.code === "CONCURRENT_EDIT_CONFLICT") {
          setConflictState({ ...e.detail, pendingEdit: { blocks: nextBlocks, editedIds, changeNote, clientOpId: opId } });
          setSyncStatus("error");
        } else {
          setSyncStatus("error");
          notify("error", e.message);
        }
      }
    }, 350);
  };

  const resetWorkspaceState = () => {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setActiveMatterId("");
    setMatterOverview(null);
    setSelectedDocId("");
    setSelectedBranchId("");
    setDocWorkspace(null);
    setBlocks([]);
    setHeadRevisionId("");
    setSourcePreviewDocId(null);
    setReviewTable([]);
    setSelectedReviewDetail(null);
    setContexts([]);
    setAiRequests([]);
    setShareLinks([]);
    setOnlineUsers([]);
    setPeerTyping(null);
    setConflictState(null);
    setRedlineOpen(false);
    setBanner(null);
  };

  const handleLogin = async (email: string, password: string) => {
    try {
      resetWorkspaceState();
      const res = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setStoredToken(res.token);
      setUser(res.user);
      setMatters(res.matters);
      setActiveMatterId(res.matters[0]?.id || "");
    } catch (e: any) {
      notify("error", e.message || "Login failed");
    }
  };

  const handleGoogleLogin = async () => {
    try {
      resetWorkspaceState();
      const g = await signInWithGoogleFirebase();
      const res = await apiFetch("/api/auth/firebase-google", {
        method: "POST",
        body: JSON.stringify({ id_token: g.idToken }),
      });
      setStoredToken(res.token);
      setUser(res.user);
      setMatters(res.matters);
      setActiveMatterId(res.matters[0]?.id || "");
    } catch (e: any) {
      notify("error", e.message || "Google sign-in failed");
    }
  };

  const handleLogout = async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    setStoredToken("");
    setUser(null);
    setMatters([]);
    resetWorkspaceState();
  };

  // Dedicated Read-Only Client Share View (?share=<token>)
  if (shareViewToken) {
    return (
      <div style={{ minHeight: "100vh", background: "var(--bg)", padding: "36px 20px" }}>
        <div className="paper-sheet" style={{ maxWidth: 760, margin: "0 auto", padding: "36px 44px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingBottom: 16, borderBottom: "1px solid var(--border)", marginBottom: 22 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <img src="/logo.jpg" alt="Vaidh" style={{ width: 26, height: 26, objectFit: "contain", mixBlendMode: "multiply" }} />
              <span style={{ fontSize: 14, fontWeight: 700, letterSpacing: "0.06em" }}>VAIDH</span>
            </div>
            <span style={{ fontSize: 11, fontWeight: 600, padding: "3px 10px", borderRadius: 999, background: "var(--surface-muted)", color: "var(--ink-secondary)" }}>
              Read-Only Client Copy
            </span>
          </div>

          {shareViewError ? (
            <div style={{ padding: 16, borderRadius: 10, background: "#fef2f2", border: "1px solid #fecaca", color: "#991b1b", fontSize: 13 }}>
              {shareViewError}
            </div>
          ) : !shareViewData ? (
            <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>Loading shared document...</div>
          ) : (
            <div>
              <h1 className="font-serif-editorial" style={{ margin: "0 0 6px", fontSize: 26, fontWeight: 500 }}>
                {shareViewData.document_title.replace(/\.(docx|pdf)$/i, "").replace(/_/g, " ")}
              </h1>
              <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 22 }}>
                {shareViewData.firm_name} · {shareViewData.client_name} · Version {shareViewData.revision_number} · Expires {new Date(shareViewData.expires_at).toLocaleString()}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {shareViewData.blocks.map((blk: DocBlock) => (
                  <div
                    key={blk.id}
                    style={{
                      fontSize: blk.type === "heading" ? 17 : 14,
                      fontWeight: blk.type === "heading" ? 600 : 400,
                      lineHeight: 1.7,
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
          )}
        </div>
      </div>
    );
  }

  // Executive Split-Screen Login
  if (!user) {
    return (
      <div className="login-shell">
        {/* Left Dark Editorial Hero with Crisp Code-Rendered Legal Drafting Vector Art */}
        <div className="login-hero">
          {/* Pure Vector Legal-Manuscript & Diff Blueprint Backdrop (no text, no generated image) */}
          <svg
            aria-hidden="true"
            viewBox="0 0 720 900"
            fill="none"
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              pointerEvents: "none",
            }}
          >
            <defs>
              <radialGradient id="sheetMask" cx="62%" cy="46%" r="58%">
                <stop offset="0%" stopColor="#ffffff" stopOpacity="1" />
                <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
              </radialGradient>
              <mask id="fadeMask">
                <rect width="720" height="900" fill="url(#sheetMask)" />
              </mask>
            </defs>

            <g mask="url(#fadeMask)">
              {/* Subtle vertical legal pleading margin rule */}
              <line x1="112" y1="0" x2="112" y2="900" stroke="#ffffff" strokeOpacity="0.06" strokeWidth="1" />
              <line x1="118" y1="0" x2="118" y2="900" stroke="#ffffff" strokeOpacity="0.03" strokeWidth="1" />

              {/* Layered dark glass document outlines */}
              <g transform="translate(260, 140) rotate(-3)">
                <rect
                  x="0"
                  y="0"
                  width="360"
                  height="470"
                  rx="14"
                  fill="#ffffff"
                  fillOpacity="0.015"
                  stroke="#ffffff"
                  strokeOpacity="0.07"
                />
              </g>

              <g transform="translate(225, 175)">
                <rect
                  x="0"
                  y="0"
                  width="370"
                  height="480"
                  rx="14"
                  fill="#111114"
                  fillOpacity="0.72"
                  stroke="#ffffff"
                  strokeOpacity="0.1"
                />
                {/* Top document header hairline */}
                <rect x="28" y="32" width="90" height="6" rx="3" fill="#ffffff" fillOpacity="0.18" />
                <rect x="28" y="48" width="180" height="10" rx="4" fill="#ffffff" fillOpacity="0.28" />
                <line x1="28" y1="76" x2="342" y2="76" stroke="#ffffff" strokeOpacity="0.08" />

                {/* Clause skeleton lines */}
                <rect x="28" y="98" width="70" height="6" rx="3" fill="#a5b4fc" fillOpacity="0.35" />
                <rect x="28" y="114" width="305" height="6" rx="3" fill="#ffffff" fillOpacity="0.1" />
                <rect x="28" y="128" width="275" height="6" rx="3" fill="#ffffff" fillOpacity="0.08" />
                <rect x="28" y="142" width="220" height="6" rx="3" fill="#ffffff" fillOpacity="0.08" />

                {/* Subtle Clause Redline / Merge Highlight Band */}
                <rect
                  x="22"
                  y="168"
                  width="326"
                  height="64"
                  rx="8"
                  fill="#6366f1"
                  fillOpacity="0.07"
                  stroke="#818cf8"
                  strokeOpacity="0.22"
                />
                <rect x="34" y="182" width="84" height="6" rx="3" fill="#a5b4fc" fillOpacity="0.5" />
                <rect x="34" y="198" width="286" height="6" rx="3" fill="#ffffff" fillOpacity="0.2" />
                <rect x="34" y="212" width="210" height="6" rx="3" fill="#4ade80" fillOpacity="0.35" />

                {/* Lower clauses */}
                <rect x="28" y="254" width="96" height="6" rx="3" fill="#ffffff" fillOpacity="0.16" />
                <rect x="28" y="270" width="310" height="6" rx="3" fill="#ffffff" fillOpacity="0.09" />
                <rect x="28" y="284" width="290" height="6" rx="3" fill="#ffffff" fillOpacity="0.08" />
                <rect x="28" y="298" width="245" height="6" rx="3" fill="#ffffff" fillOpacity="0.06" />

                {/* Subtle branch-merge connector line on right edge */}
                <path
                  d="M 328 198 C 356 198, 356 346, 328 346"
                  stroke="#818cf8"
                  strokeOpacity="0.35"
                  strokeWidth="1.5"
                />
                <circle cx="328" cy="198" r="3" fill="#a5b4fc" fillOpacity="0.6" />
                <circle cx="328" cy="346" r="3" fill="#4ade80" fillOpacity="0.6" />

                <rect x="28" y="342" width="120" height="8" rx="4" fill="#4ade80" fillOpacity="0.22" />
                <rect x="28" y="362" width="260" height="6" rx="3" fill="#ffffff" fillOpacity="0.07" />
              </g>
            </g>
          </svg>

          <div style={{ position: "relative", zIndex: 1, display: "flex", alignItems: "center", gap: 11 }}>
            <div
              style={{
                width: 32,
                height: 32,
                borderRadius: 999,
                background: "#ffffff",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                overflow: "hidden",
              }}
            >
              <img
                src="/logo.jpg"
                alt="Vaidh"
                style={{ width: 22, height: 22, objectFit: "contain" }}
              />
            </div>
            <span style={{ fontSize: 15, fontWeight: 600, letterSpacing: "0.08em", color: "#fafafa" }}>
              VAIDH
            </span>
          </div>

          <div style={{ position: "relative", zIndex: 1, maxWidth: 460 }}>
            <h2
              className="font-serif-editorial"
              style={{
                margin: 0,
                fontSize: 42,
                fontWeight: 400,
                lineHeight: 1.15,
                letterSpacing: "-0.025em",
                color: "#fafafa",
              }}
            >
              Drafting with certainty, from first clause to{" "}
              <span style={{ fontStyle: "italic", color: "#c7d2fe" }}>partner sign-off</span>.
            </h2>
          </div>

          <div style={{ position: "relative", zIndex: 1, height: 20 }} />
        </div>

        {/* Right Sign-in Panel */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 36,
            background: "var(--surface)",
          }}
        >
          <div style={{ width: "100%", maxWidth: 370 }}>
            <div style={{ marginBottom: 26 }}>
              <h1
                className="font-serif-editorial"
                style={{
                  margin: "0 0 6px",
                  fontSize: 28,
                  fontWeight: 500,
                  letterSpacing: "-0.02em",
                  color: "var(--ink)",
                }}
              >
                Welcome back
              </h1>
              <p style={{ margin: 0, fontSize: 13, color: "var(--ink-muted)" }}>
                Sign in to your legal workspace to continue.
              </p>
            </div>

            {banner && (
              <div
                style={{
                  padding: 10,
                  borderRadius: 8,
                  background: "#fef2f2",
                  border: "1px solid #fecaca",
                  color: "#991b1b",
                  fontSize: 12,
                  marginBottom: 16,
                }}
              >
                {banner.text}
              </div>
            )}

            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <label style={{ fontSize: 12, fontWeight: 500, display: "block", marginBottom: 5, color: "var(--ink-secondary)" }}>
                  Work email
                </label>
                <input
                  type="email"
                  value={loginEmail}
                  onChange={(e) => setLoginEmail(e.target.value)}
                  style={{
                    width: "100%",
                    padding: "9px 12px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--surface)",
                    fontSize: 13,
                  }}
                />
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 500, display: "block", marginBottom: 5, color: "var(--ink-secondary)" }}>
                  Password
                </label>
                <input
                  type="password"
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  style={{
                    width: "100%",
                    padding: "9px 12px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--surface)",
                    fontSize: 13,
                  }}
                />
              </div>
              <button
                onClick={() => handleLogin(loginEmail, loginPassword)}
                className="btn-primary"
                style={{ marginTop: 2, padding: "10px 14px", fontSize: 13 }}
              >
                Sign in
              </button>

              <div style={{ display: "flex", alignItems: "center", gap: 12, margin: "4px 0" }}>
                <div style={{ flex: 1, height: 1, background: "var(--border)" }} />
                <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>or</span>
                <div style={{ flex: 1, height: 1, background: "var(--border)" }} />
              </div>

              <button
                onClick={handleGoogleLogin}
                className="btn-secondary"
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 8,
                  padding: "9px 14px",
                  fontSize: 13,
                }}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true">
                  <path fill="#4285F4" d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z" />
                  <path fill="#34A853" d="M12 24c3.3 0 6.08-1.09 8.1-2.96l-3.88-3.05c-1.09.73-2.49 1.16-4.22 1.16-3.24 0-5.99-2.19-6.97-5.13H1.03v3.14C3.04 21.14 7.21 24 12 24Z" />
                  <path fill="#FBBC05" d="M5.03 14.02A7.18 7.18 0 0 1 4.65 12c0-.7.12-1.38.38-2.02V6.84H1.03A11.98 11.98 0 0 0 0 12c0 1.94.46 3.77 1.03 5.16l4-3.14Z" />
                  <path fill="#EA4335" d="M12 4.75c1.8 0 3.41.62 4.68 1.83l3.51-3.51C18.07 1.19 15.3 0 12 0 7.21 0 3.04 2.86 1.03 6.84l4 3.14C6.01 6.94 8.76 4.75 12 4.75Z" />
                </svg>
                Continue with Google
              </button>
            </div>

            {testAccounts.length > 0 && (
              <div style={{ marginTop: 28, borderTop: "1px solid var(--border)", paddingTop: 18 }}>
                <div style={{ fontSize: 11, fontWeight: 500, color: "var(--ink-muted)", marginBottom: 8 }}>
                  Switch to a workspace role
                </div>
                <select
                  defaultValue=""
                  onChange={(e) => {
                    if (!e.target.value) return;
                    handleLogin(e.target.value, "VaidhTest@2026");
                  }}
                  style={{
                    width: "100%",
                    padding: "8px 10px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                  }}
                >
                  <option value="" disabled>
                    Select a test account to sign in instantly...
                  </option>
                  {testAccounts.map((acc) => (
                    <option key={acc.id} value={acc.email}>
                      {acc.name} — {acc.global_role} ({acc.firm_name})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  const activeMatter = matters.find((m) => m.id === activeMatterId) || null;
  const permissions: string[] = matterOverview?.my_permissions || [];
  const documents: DocumentItem[] = matterOverview?.documents || [];
  const selectedDoc = documents.find((d) => d.id === selectedDocId) || null;

  const navItems: { key: TabKey; label: string; icon: React.ReactNode; badge?: number }[] = [
    { key: "editor", label: "Editor & Sources", icon: <FileText size={15} /> },
    { key: "review_table", label: "Review Table", icon: <Table2 size={15} /> },
    { key: "branches", label: "Branches & Merge", icon: <GitBranch size={15} /> },
    { key: "ai", label: "AI Suggestions", icon: <Sparkles size={15} />, badge: aiRequests.length },
    { key: "team", label: "Team & Audit", icon: <Users size={15} /> },
  ];

  const activeTabLabel = navItems.find((n) => n.key === activeTab)?.label || "Workspace";

  return (
    <div className="workspace-shell">
      {/* Clean White Sidebar */}
      <aside
        className={mobileMenuOpen ? "sidebar-mobile-open" : "sidebar-desktop"}
        style={{
          background: "var(--surface)",
          color: "var(--ink)",
          borderRight: "1px solid var(--border)",
          display: "flex",
          flexDirection: "column",
          height: "100vh",
          position: mobileMenuOpen ? "fixed" : "sticky",
          top: 0,
        }}
      >
        {/* Brand Header */}
        <div
          style={{
            height: 56,
            padding: "0 16px",
            borderBottom: "1px solid var(--border)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
            <img
              src="/logo.jpg"
              alt="Vaidh Logo"
              style={{
                width: 26,
                height: 26,
                objectFit: "contain",
                mixBlendMode: "multiply",
              }}
            />
            <div style={{ fontSize: 14, fontWeight: 700, letterSpacing: "0.06em" }}>
              VAIDH
            </div>
          </div>
          {mobileMenuOpen && (
            <button
              onClick={() => setMobileMenuOpen(false)}
              style={{ background: "none", border: "none", color: "var(--ink-muted)", padding: 4 }}
            >
              <X size={18} />
            </button>
          )}
        </div>

        <div style={{ padding: 14, flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", gap: 18 }}>
          {/* Section 1: Case Selector */}
          <div>
            <div
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: "var(--ink-muted)",
                letterSpacing: "0.06em",
                textTransform: "uppercase",
                marginBottom: 6,
                paddingLeft: 4,
              }}
            >
              Active Case ({matters.length})
            </div>
            <select
              value={activeMatterId}
              onChange={(e) => setActiveMatterId(e.target.value)}
              style={{
                width: "100%",
                padding: "7px 9px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                fontSize: 12,
                fontWeight: 500,
              }}
            >
              {matters.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.client_name} — {m.id}
                </option>
              ))}
            </select>
          </div>

          {/* Section 2: Workspace Navigation */}
          <div>
            <div
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: "var(--ink-muted)",
                letterSpacing: "0.06em",
                textTransform: "uppercase",
                marginBottom: 6,
                paddingLeft: 4,
              }}
            >
              Workspace
            </div>
            <nav style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              {navItems.map((item) => {
                const isActive = activeTab === item.key;
                return (
                  <button
                    key={item.key}
                    onClick={() => {
                      setActiveTab(item.key);
                      setMobileMenuOpen(false);
                    }}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "8px 10px",
                      borderRadius: 8,
                      border: "none",
                      background: isActive ? "var(--primary-soft)" : "transparent",
                      color: isActive ? "var(--primary)" : "var(--ink-muted)",
                      fontWeight: isActive ? 600 : 500,
                      fontSize: 13,
                      textAlign: "left",
                    }}
                  >
                    <span style={{ display: "flex", alignItems: "center", gap: 9 }}>
                      {item.icon} {item.label}
                    </span>
                    {typeof item.badge === "number" && item.badge > 0 && (
                      <span
                        style={{
                          fontSize: 10,
                          fontWeight: 600,
                          padding: "1px 6px",
                          borderRadius: 999,
                          background: isActive ? "var(--primary)" : "var(--surface-muted)",
                          color: isActive ? "#fff" : "var(--ink-muted)",
                        }}
                      >
                        {item.badge}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>
          </div>

          {/* Section 3: Case Search & Documents */}
          <div>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: 8,
                paddingLeft: 4,
              }}
            >
              <span
                style={{
                  fontSize: 10,
                  fontWeight: 600,
                  color: "var(--ink-muted)",
                  letterSpacing: "0.06em",
                  textTransform: "uppercase",
                }}
              >
                Documents ({documents.length})
              </span>
              {permissions.includes("upload") && activeMatterId && (
                <button
                  onClick={() => setShowAddFileModal(true)}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 3,
                    padding: "2px 8px",
                    borderRadius: 999,
                    border: "1px solid var(--border)",
                    background: "var(--surface)",
                    color: "var(--primary)",
                    fontSize: 11,
                    fontWeight: 600,
                  }}
                >
                  + Add
                </button>
              )}
            </div>

            {activeMatterId && (
              <div style={{ position: "relative", marginBottom: 8 }}>
                <Search
                  size={13}
                  style={{
                    position: "absolute",
                    left: 9,
                    top: "50%",
                    transform: "translateY(-50%)",
                    color: "var(--ink-muted)",
                    pointerEvents: "none",
                  }}
                />
                <input
                  type="text"
                  placeholder="Search this case..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  onKeyDown={async (e) => {
                    if (e.key === "Enter") {
                      if (!searchQuery.trim()) {
                        setSearchResults(null);
                        return;
                      }
                      const res = await apiFetch(
                        `/api/matters/${activeMatterId}/search?q=${encodeURIComponent(searchQuery)}`
                      );
                      setSearchResults(res);
                    }
                  }}
                  style={{
                    width: "100%",
                    padding: "6px 10px 6px 28px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                  }}
                />
              </div>
            )}

            {searchResults && (
              <div
                style={{
                  marginBottom: 10,
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: 8,
                  fontSize: 11,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4, fontWeight: 600 }}>
                  <span>Matches ({searchResults.length})</span>
                  <button
                    onClick={() => setSearchResults(null)}
                    style={{ background: "none", border: "none", color: "var(--ink-muted)", fontSize: 10 }}
                  >
                    Clear
                  </button>
                </div>
                {searchResults.map((sr) => (
                  <button
                    key={sr.document_id}
                    onClick={() => {
                      setSelectedDocId(sr.document_id);
                      setSelectedBranchId("");
                      setActiveTab("editor");
                    }}
                    style={{
                      display: "block",
                      width: "100%",
                      textAlign: "left",
                      background: "none",
                      border: "none",
                      color: "var(--ink)",
                      padding: "4px 0",
                      fontSize: 11,
                    }}
                  >
                    <strong>{sr.title}</strong>
                    {sr.snippet && <div style={{ color: "var(--ink-muted)", fontSize: 10 }}>...{sr.snippet}...</div>}
                  </button>
                ))}
              </div>
            )}

            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              {documents.map((d) => {
                const isSel = selectedDocId === d.id;
                return (
                  <button
                    key={d.id}
                    onClick={() => {
                      setSelectedDocId(d.id);
                      setSelectedBranchId("");
                      setActiveTab("editor");
                      setMobileMenuOpen(false);
                    }}
                    style={{
                      textAlign: "left",
                      padding: "7px 9px",
                      borderRadius: 8,
                      border: "none",
                      background: isSel ? "var(--surface-muted)" : "transparent",
                      color: d.is_archived ? "var(--ink-muted)" : "var(--ink)",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontWeight: isSel ? 600 : 500, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                      {d.title.replace(/\.(docx|pdf)$/i, "").replace(/_/g, " ")}
                    </div>
                    <div style={{ fontSize: 10, color: "var(--ink-muted)", marginTop: 1 }}>
                      {d.doc_type === "editable" ? "Draft" : "Source"} · v{d.source_revision}
                      {d.is_archived ? " · Older" : ""}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </aside>

      {/* Right Column: Top Header + Main Content */}
      <div style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
        {/* Glassmorphic Top Navigation Bar */}
        <header
          className="glass-header"
          style={{
            height: 56,
            padding: "0 24px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            position: "sticky",
            top: 0,
            zIndex: 30,
          }}
        >
          {/* Left: Mobile Menu + Breadcrumbs */}
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="btn-secondary mobile-only"
              style={{ padding: "6px 8px", borderRadius: 7 }}
            >
              <Menu size={16} />
            </button>

            <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, minWidth: 0 }}>
              <span style={{ color: "var(--ink-muted)", fontWeight: 500 }}>VAIDH</span>
              <ChevronRight size={14} color="#a1a1aa" />
              <span style={{ color: "var(--ink-muted)", fontWeight: 500, whiteSpace: "nowrap" }}>
                {activeMatter ? activeMatter.name : "No Case"}
              </span>
              <ChevronRight size={14} color="#a1a1aa" />
              <span
                style={{
                  fontWeight: 600,
                  color: "var(--ink)",
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                }}
              >
                {activeTab === "editor" && selectedDoc ? selectedDoc.title : activeTabLabel}
              </span>
            </div>
          </div>

          {/* Right: Command Palette Hint, Presence, Sync Status, Profile */}
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <button
              onClick={() => setCmdOpen(true)}
              className="btn-secondary"
              title="Open Command Palette (Cmd+K)"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "4px 9px",
                fontSize: 11,
                color: "var(--ink-muted)",
              }}
            >
              <Search size={12} /> Quick Jump
              <kbd style={{ fontSize: 10, padding: "1px 4px", borderRadius: 4, border: "1px solid var(--border)", background: "var(--bg)" }}>
                ⌘K
              </kbd>
            </button>

            {onlineUsers.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                {onlineUsers.map((u) => (
                  <span
                    key={u.user_id}
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 5,
                      background: "var(--surface)",
                      color: "var(--ink-secondary)",
                      border: "1px solid var(--border)",
                      padding: "3px 9px",
                      borderRadius: 999,
                      fontSize: 11,
                      fontWeight: 500,
                    }}
                  >
                    <span style={{ width: 6, height: 6, borderRadius: 999, background: "#22c55e" }} />
                    {u.name}
                  </span>
                ))}
              </div>
            )}

            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "4px 10px",
                borderRadius: 999,
                fontSize: 11,
                fontWeight: 600,
                background:
                  syncStatus === "saved"
                    ? "#f0fdf4"
                    : syncStatus === "saving"
                    ? "#eff6ff"
                    : syncStatus === "offline"
                    ? "#fffbeb"
                    : "#fef2f2",
                color:
                  syncStatus === "saved"
                    ? "#15803d"
                    : syncStatus === "saving"
                    ? "#1d4ed8"
                    : syncStatus === "offline"
                    ? "#92400e"
                    : "#dc2626",
                border: "1px solid var(--border)",
              }}
            >
              {syncStatus === "saved" && <span className="pulse-dot" />}
              {syncStatus === "saved"
                ? "Saved"
                : syncStatus === "saving"
                ? "Saving..."
                : syncStatus === "offline"
                ? "Offline"
                : "Sync Error"}
            </span>

            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                paddingLeft: 10,
                borderLeft: "1px solid var(--border)",
              }}
            >
              <div style={{ textAlign: "right", lineHeight: 1.2 }}>
                <div style={{ fontSize: 12, fontWeight: 600 }}>{user.name}</div>
                <div style={{ fontSize: 10, color: "var(--ink-muted)" }}>
                  {activeMatter ? activeMatter.my_role : "No access"}
                </div>
              </div>
              <button
                onClick={handleLogout}
                title="Sign out"
                className="btn-secondary"
                style={{ padding: "6px 7px", borderRadius: 8 }}
              >
                <LogOut size={14} color="#71717a" />
              </button>
            </div>
          </div>
        </header>

        {/* Main Workspace Canvas */}
        <main style={{ padding: 24, maxWidth: 1440, width: "100%", margin: "0 auto" }}>
          {banner && (
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "10px 14px",
                borderRadius: 10,
                marginBottom: 16,
                fontSize: 13,
                border: "1px solid var(--border)",
                background:
                  banner.type === "error"
                    ? "#fef2f2"
                    : banner.type === "success"
                    ? "#f0fdf4"
                    : "#eff6ff",
                color:
                  banner.type === "error"
                    ? "#991b1b"
                    : banner.type === "success"
                    ? "#166534"
                    : "#1e40af",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <AlertTriangle size={15} /> {banner.text}
              </div>
              <button
                onClick={() => setBanner(null)}
                style={{ background: "none", border: "none", fontWeight: 700, color: "inherit" }}
              >
                ✕
              </button>
            </div>
          )}

          {activeTab === "editor" && selectedDoc && docWorkspace && (
            <EditorPanel
              matterId={activeMatterId}
              document={selectedDoc}
              allDocuments={documents}
              branches={docWorkspace.branches || []}
              activeBranch={docWorkspace.active_branch}
              blocks={blocks}
              revisions={docWorkspace.revisions || []}
              comments={docWorkspace.comments || []}
              permissions={permissions}
              headRevisionId={headRevisionId}
              syncStatus={syncStatus}
              conflictState={conflictState}
              sourcePreviewDocId={sourcePreviewDocId}
              peerTyping={peerTyping}
              redlineOpen={redlineOpen}
              onToggleRedline={setRedlineOpen}
              onSelectSourcePreview={setSourcePreviewDocId}
              onSwitchBranch={(bid) => setSelectedBranchId(bid)}
              onBlocksChange={handleBlocksChange}
              onTypingPreview={(blockId, previewText) => {
                if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
                  wsRef.current.send(
                    JSON.stringify({
                      type: "typing_preview",
                      block_id: blockId,
                      preview_text: previewText,
                    })
                  );
                }
              }}
              onSaveVersion={async (note) => {
                const res = await apiFetch(
                  `/api/documents/${selectedDoc.id}/branches/${selectedBranchId}/edit`,
                  {
                    method: "POST",
                    body: JSON.stringify({
                      client_op_id: `save-${Date.now()}`,
                      base_revision_id: headRevisionId,
                      blocks,
                      edited_block_ids: [],
                      change_note: note,
                    }),
                  }
                );
                setHeadRevisionId(res.revision_id);
                notify("success", `Saved immutable Rev #${res.revision_number}: "${note}"`);
                loadDocumentWorkspace(selectedDoc.id, selectedBranchId);
              }}
              onRestoreRevision={async (revId) => {
                const res = await apiFetch(
                  `/api/documents/${selectedDoc.id}/branches/${selectedBranchId}/restore`,
                  {
                    method: "POST",
                    body: JSON.stringify({ target_revision_id: revId }),
                  }
                );
                setBlocks(res.blocks);
                setHeadRevisionId(res.revision_id);
                notify("success", `Restored as new Rev #${res.revision_number}.`);
                loadDocumentWorkspace(selectedDoc.id, selectedBranchId);
              }}
              onResolveConcurrentConflict={async (choice) => {
                if (!conflictState) return;
                if (choice === "server") {
                  setBlocks(conflictState.head_blocks);
                  setHeadRevisionId(conflictState.head_revision_id);
                  setPendingOfflineEdit(null);
                  setConflictState(null);
                  setSyncStatus("saved");
                  notify("info", "Accepted server version.");
                } else {
                  const res = await apiFetch(
                    `/api/documents/${selectedDoc.id}/branches/${selectedBranchId}/edit`,
                    {
                      method: "POST",
                      body: JSON.stringify({
                        client_op_id: `force-${Date.now()}`,
                        base_revision_id: conflictState.head_revision_id,
                        blocks: conflictState.your_blocks,
                        edited_block_ids: [],
                        change_note: "Resolved offline conflict (kept local edit)",
                        force_overwrite: true,
                      }),
                    }
                  );
                  setBlocks(res.blocks);
                  setHeadRevisionId(res.revision_id);
                  setPendingOfflineEdit(null);
                  setConflictState(null);
                  setSyncStatus("saved");
                  notify("success", `Saved resolved edit as Rev #${res.revision_number}.`);
                }
              }}
              onAddComment={async (blockId, quote, body) => {
                await apiFetch(`/api/documents/${selectedDoc.id}/comments`, {
                  method: "POST",
                  body: JSON.stringify({
                    branch_id: selectedBranchId,
                    revision_id: headRevisionId,
                    block_id: blockId,
                    quote_snapshot: quote,
                    body,
                  }),
                });
                loadDocumentWorkspace(selectedDoc.id, selectedBranchId);
              }}
              onToggleComment={async (cid, nextStatus) => {
                await apiFetch(`/api/comments/${cid}`, {
                  method: "PATCH",
                  body: JSON.stringify({ status: nextStatus }),
                });
                loadDocumentWorkspace(selectedDoc.id, selectedBranchId);
              }}
              onRunInlineAI={async (blockId, selectedText, instruction) => {
                const req = await apiFetch(`/api/matters/${activeMatterId}/ai-requests`, {
                  method: "POST",
                  body: JSON.stringify({
                    document_id: selectedDoc.id,
                    branch_id: selectedBranchId,
                    block_id: blockId,
                    selected_text: selectedText,
                    instruction,
                    context_ids: contexts.map((c) => c.id),
                    provider_mode: "demo",
                  }),
                });
                const deliv = await apiFetch(`/api/ai-requests/${req.id}/deliver`, {
                  method: "POST",
                  body: JSON.stringify({ attempt_id: req.active_attempt_id }),
                });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                return { aiId: req.id, proposedText: deliv.proposed_text };
              }}
              onAcceptInlineAI={async (aiId) => {
                try {
                  await apiFetch(`/api/ai-requests/${aiId}/accept`, { method: "POST" });
                  setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                  loadDocumentWorkspace(selectedDoc.id, selectedBranchId);
                  notify("success", "Accepted AI rewrite and saved new revision.");
                } catch (e: any) {
                  notify("error", e.message);
                }
              }}
              onRejectInlineAI={async (aiId) => {
                await apiFetch(`/api/ai-requests/${aiId}/reject`, { method: "POST" });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                notify("info", "Rejected AI proposal.");
              }}
              onNotify={notify}
            />
          )}

          {activeTab === "review_table" && (
            <ReviewTablePanel
              entries={reviewTable}
              canEdit={permissions.includes("edit")}
              onRefresh={async () => {
                const rt = await apiFetch(`/api/matters/${activeMatterId}/review-table/refresh`, {
                  method: "POST",
                });
                setReviewTable(rt);
                notify("success", "Re-scanned case sources.");
              }}
              onSaveCorrection={async (fieldKey, correction) => {
                await apiFetch(`/api/matters/${activeMatterId}/review-table/${fieldKey}/correction`, {
                  method: "POST",
                  body: JSON.stringify({ correction }),
                });
                const rt = await apiFetch(`/api/matters/${activeMatterId}/review-table`);
                setReviewTable(rt);
                notify("success", `Saved lawyer correction for ${fieldKey}.`);
              }}
              onOpenSourceDocument={(docId) => {
                setSourcePreviewDocId(docId);
                setActiveTab("editor");
              }}
            />
          )}

          {activeTab === "branches" && selectedDoc && docWorkspace && (
            <BranchesMergePanel
              document={selectedDoc}
              branches={docWorkspace.branches || []}
              revisions={docWorkspace.revisions || []}
              reviewRequests={matterOverview?.review_requests || []}
              selectedReviewDetail={selectedReviewDetail}
              permissions={permissions}
              onCreateBranch={async (name, baseRevId) => {
                try {
                  const res = await apiFetch(`/api/documents/${selectedDoc.id}/branches`, {
                    method: "POST",
                    body: JSON.stringify({ name, base_revision_id: baseRevId }),
                  });
                  notify("success", `Created branch '${res.name}'.`);
                  setSelectedBranchId(res.id);
                  loadMatter(activeMatterId);
                  loadDocumentWorkspace(selectedDoc.id, res.id);
                } catch (e: any) {
                  notify("error", e.message);
                }
              }}
              onCreateReviewRequest={async (srcId, tgtId, title, desc) => {
                try {
                  const detail = await apiFetch(`/api/documents/${selectedDoc.id}/review-requests`, {
                    method: "POST",
                    body: JSON.stringify({
                      source_branch_id: srcId,
                      target_branch_id: tgtId,
                      title,
                      description: desc,
                    }),
                  });
                  setSelectedReviewDetail(detail);
                  loadMatter(activeMatterId);
                  notify("success", "Created 3-way merge review request.");
                } catch (e: any) {
                  notify("error", e.message);
                }
              }}
              onSelectReview={async (rid) => {
                const detail = await apiFetch(`/api/review-requests/${rid}`);
                setSelectedReviewDetail(detail);
              }}
              onRefreshPreview={async (rid) => {
                const detail = await apiFetch(`/api/review-requests/${rid}/refresh-preview`, {
                  method: "POST",
                });
                setSelectedReviewDetail(detail);
                notify("info", "Preview refreshed for latest branch versions. Fresh partner approval required.");
              }}
              onResolveConflicts={async (rid, resolutions) => {
                const detail = await apiFetch(`/api/review-requests/${rid}/resolve`, {
                  method: "POST",
                  body: JSON.stringify({ resolutions }),
                });
                setSelectedReviewDetail(detail);
                notify("success", "Saved conflict resolutions and updated preview hash.");
              }}
              onApproveReview={async (rid, decision, note) => {
                try {
                  await apiFetch(`/api/review-requests/${rid}/approve`, {
                    method: "POST",
                    body: JSON.stringify({ decision, note }),
                  });
                  const detail = await apiFetch(`/api/review-requests/${rid}`);
                  setSelectedReviewDetail(detail);
                  loadMatter(activeMatterId);
                  notify("success", `Recorded partner decision: ${decision}`);
                } catch (e: any) {
                  notify("error", e.message);
                }
              }}
              onMergeReview={async (rid, simulateCrash) => {
                try {
                  const res = await apiFetch(`/api/review-requests/${rid}/merge`, {
                    method: "POST",
                    body: JSON.stringify({
                      idempotency_key: `merge-${rid}-${selectedReviewDetail?.review?.preview_hash}`,
                      simulate_crash: simulateCrash,
                    }),
                  });
                  const detail = await apiFetch(`/api/review-requests/${rid}`);
                  setSelectedReviewDetail(detail);
                  loadMatter(activeMatterId);
                  loadDocumentWorkspace(selectedDoc.id, selectedBranchId);
                  notify("success", `Merged atomically! New revision: ${res.merged_revision_id}`);
                } catch (e: any) {
                  notify("error", `Merge rolled back / blocked: ${e.message}`);
                }
              }}
            />
          )}

          {activeTab === "ai" && (
            <AISuggestionsPanel
              contexts={contexts}
              aiRequests={aiRequests}
              permissions={permissions}
              onCreateContext={async (title, content) => {
                await apiFetch(`/api/matters/${activeMatterId}/contexts`, {
                  method: "POST",
                  body: JSON.stringify({ title, content }),
                });
                setContexts(await apiFetch(`/api/matters/${activeMatterId}/contexts`));
                notify("success", "Saved private case instruction.");
              }}
              onDeleteContext={async (cid) => {
                await apiFetch(`/api/contexts/${cid}`, { method: "DELETE" });
                setContexts(await apiFetch(`/api/matters/${activeMatterId}/contexts`));
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                notify("info", "Deleted case context. Pending AI requests referencing it will be flagged.");
              }}
              onDeliverAI={async (aiId, attemptId, simulateError) => {
                const res = await apiFetch(`/api/ai-requests/${aiId}/deliver`, {
                  method: "POST",
                  body: JSON.stringify({ attempt_id: attemptId, simulate_error: simulateError || null }),
                });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                notify("info", `AI status: ${res.status}`);
              }}
              onCancelAI={async (aiId) => {
                await apiFetch(`/api/ai-requests/${aiId}/cancel`, { method: "POST" });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
              }}
              onRetryAI={async (aiId) => {
                await apiFetch(`/api/ai-requests/${aiId}/retry`, { method: "POST" });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
              }}
              onAcceptAI={async (aiId) => {
                try {
                  await apiFetch(`/api/ai-requests/${aiId}/accept`, { method: "POST" });
                  setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                  loadDocumentWorkspace(selectedDocId, selectedBranchId);
                  notify("success", "Accepted AI proposal as a new revision.");
                } catch (e: any) {
                  notify("error", e.message);
                }
              }}
              onRejectAI={async (aiId) => {
                await apiFetch(`/api/ai-requests/${aiId}/reject`, { method: "POST" });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
              }}
              onUndoAI={async (aiId) => {
                await apiFetch(`/api/ai-requests/${aiId}/undo`, { method: "POST" });
                setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                loadDocumentWorkspace(selectedDocId, selectedBranchId);
                notify("info", "Undid applied AI suggestion.");
              }}
              onTestUnauthorisedProvider={async () => {
                try {
                  await apiFetch(`/api/matters/${activeMatterId}/ai-requests`, {
                    method: "POST",
                    body: JSON.stringify({
                      document_id: selectedDocId,
                      branch_id: selectedBranchId,
                      block_id: blocks[0]?.id || "blk-0",
                      selected_text: "Test",
                      instruction: "Test",
                      provider_mode: "external_unauthorised",
                    }),
                  });
                } catch (e: any) {
                  notify("error", `Blocked (${e.status}): ${e.message}`);
                }
              }}
            />
          )}

          {activeTab === "team" && matterOverview && (
            <TeamAccessPanel
              members={matterOverview.members || []}
              invitations={matterOverview.invitations || []}
              shareLinks={shareLinks}
              activity={matterOverview.activity || []}
              permissions={permissions}
              currentUserId={user.id}
              selectedDocumentTitle={selectedDoc?.title}
              latestInviteToken={latestInviteToken}
              latestShareToken={latestShareToken}
              onChangeRole={async (uid, role) => {
                await apiFetch(`/api/matters/${activeMatterId}/members/role`, {
                  method: "POST",
                  body: JSON.stringify({ user_id: uid, role }),
                });
                loadMatter(activeMatterId);
                notify("success", `Updated role to ${role}.`);
              }}
              onRemoveMember={async (uid) => {
                await apiFetch(`/api/matters/${activeMatterId}/members/${uid}`, {
                  method: "DELETE",
                });
                loadMatter(activeMatterId);
                notify("info", "Removed member access and closed their live sessions.");
              }}
              onCreateInvitation={async (email, role) => {
                const res = await apiFetch(`/api/matters/${activeMatterId}/invitations`, {
                  method: "POST",
                  body: JSON.stringify({ email, role }),
                });
                setLatestInviteToken(res.token);
                loadMatter(activeMatterId);
                notify("success", `Created single-use invitation for ${email}.`);
              }}
              onAcceptInvitation={async (token) => {
                try {
                  const res = await apiFetch("/api/invitations/accept", {
                    method: "POST",
                    body: JSON.stringify({ token }),
                  });
                  notify("success", `Joined ${res.matter_id} as ${res.role}!`);
                  const meRes = await apiFetch("/api/auth/me");
                  setMatters(meRes.matters);
                  loadMatter(activeMatterId);
                } catch (err: any) {
                  notify("error", err.message);
                }
              }}
              onCreateShareLink={async (label, hours) => {
                if (!selectedDoc || !headRevisionId) return;
                try {
                  const res = await apiFetch(`/api/documents/${selectedDoc.id}/share-links`, {
                    method: "POST",
                    body: JSON.stringify({
                      revision_id: headRevisionId,
                      label,
                      expires_in_hours: hours,
                    }),
                  });
                  setLatestShareToken(res.token);
                  setShareLinks(await apiFetch(`/api/matters/${activeMatterId}/share-links`));
                  loadMatter(activeMatterId);
                  notify("success", "Created expiring view-only client share link.");
                } catch (e: any) {
                  notify("error", e.message);
                }
              }}
              onRevokeShareLink={async (linkId) => {
                await apiFetch(`/api/share-links/${linkId}`, { method: "DELETE" });
                setShareLinks(await apiFetch(`/api/matters/${activeMatterId}/share-links`));
                notify("info", "Revoked share link immediately.");
              }}
            />
          )}
        </main>
      </div>

      {/* Add File / Folder Modal */}
      {showAddFileModal && activeMatterId && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(15,23,42,0.35)",
            backdropFilter: "blur(2px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 70,
            padding: 16,
          }}
        >
          <div className="card" style={{ width: "100%", maxWidth: 440, padding: 24, boxShadow: "var(--shadow-md)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
              <h3 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>Add Document or Folder</h3>
              <button
                onClick={() => setShowAddFileModal(false)}
                style={{ background: "none", border: "none", color: "var(--ink-muted)" }}
              >
                <X size={16} />
              </button>
            </div>

            <div style={{ marginBottom: 16 }}>
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6, display: "flex", alignItems: "center", gap: 6 }}>
                <Upload size={13} color="#52525b" /> Upload or Replace Source
              </div>
              <select
                value={replaceDocId}
                onChange={(e) => setReplaceDocId(e.target.value)}
                style={{
                  width: "100%",
                  padding: "7px 10px",
                  borderRadius: 8,
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  fontSize: 12,
                  marginBottom: 8,
                }}
              >
                <option value="">Upload as a new document...</option>
                {documents
                  .filter((d) => !d.is_archived)
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      Replace: {d.title}
                    </option>
                  ))}
              </select>
              <input
                type="file"
                accept=".docx,.pdf,.txt,.md"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (!file) return;
                  const fd = new FormData();
                  fd.append("file", file);
                  if (replaceDocId) fd.append("replaces_document_id", replaceDocId);
                  try {
                    const res = await apiFetch(`/api/matters/${activeMatterId}/documents/upload`, {
                      method: "POST",
                      body: fd,
                    });
                    notify("success", `Uploaded ${res.title} (v${res.source_revision}).`);
                    setReplaceDocId("");
                    setShowAddFileModal(false);
                    await loadMatter(activeMatterId);
                  } catch (err: any) {
                    notify("error", err.message);
                  }
                }}
                style={{ width: "100%", fontSize: 12 }}
              />
            </div>

            <div style={{ borderTop: "1px solid var(--border)", paddingTop: 14 }}>
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6, display: "flex", alignItems: "center", gap: 6 }}>
                <FolderPlus size={13} color="#52525b" /> Create Folder
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  type="text"
                  placeholder="Folder name..."
                  value={newFolderName}
                  onChange={(e) => setNewFolderName(e.target.value)}
                  style={{
                    flex: 1,
                    padding: "7px 10px",
                    borderRadius: 8,
                    background: "var(--bg)",
                    border: "1px solid var(--border)",
                    fontSize: 12,
                  }}
                />
                <button
                  onClick={async () => {
                    if (!newFolderName.trim()) return;
                    await apiFetch(`/api/matters/${activeMatterId}/folders`, {
                      method: "POST",
                      body: JSON.stringify({ name: newFolderName }),
                    });
                    setNewFolderName("");
                    setShowAddFileModal(false);
                    loadMatter(activeMatterId);
                    notify("success", "Folder created.");
                  }}
                  className="btn-primary"
                  style={{ padding: "7px 12px", fontSize: 12 }}
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* AI Rewrite Modal */}
      {aiModal && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(17,17,17,0.35)",
            backdropFilter: "blur(2px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 70,
            padding: 16,
          }}
        >
          <div className="card" style={{ width: "100%", maxWidth: 480, padding: 24, boxShadow: "var(--shadow-md)" }}>
            <h3 style={{ margin: "0 0 10px", fontSize: 16, fontWeight: 600 }}>Queue AI Rewrite (Demo Mode)</h3>
            <div
              style={{
                fontSize: 12,
                background: "var(--bg)",
                border: "1px solid var(--border)",
                padding: 10,
                borderRadius: 8,
                marginBottom: 12,
              }}
            >
              <strong>Selected text:</strong> {aiModal.selectedText}
            </div>
            <label style={{ fontSize: 12, fontWeight: 500, display: "block", marginBottom: 4 }}>Instruction</label>
            <input
              type="text"
              value={aiInstruction}
              onChange={(e) => setAiInstruction(e.target.value)}
              style={{
                width: "100%",
                padding: "8px 10px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                fontSize: 13,
                marginBottom: 12,
              }}
            />
            {contexts.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <div style={{ fontSize: 12, fontWeight: 500, marginBottom: 6 }}>Include Case Contexts:</div>
                {contexts.map((c) => (
                  <label key={c.id} style={{ display: "flex", gap: 7, fontSize: 12, marginBottom: 4 }}>
                    <input
                      type="checkbox"
                      checked={aiSelectedCtxIds.includes(c.id)}
                      onChange={(e) =>
                        setAiSelectedCtxIds((prev) =>
                          e.target.checked ? [...prev, c.id] : prev.filter((x) => x !== c.id)
                        )
                      }
                    />
                    {c.title}
                  </label>
                ))}
              </div>
            )}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button
                onClick={() => setAiModal(null)}
                className="btn-secondary"
                style={{ padding: "7px 12px", fontSize: 12 }}
              >
                Cancel
              </button>
              <button
                onClick={async () => {
                  await apiFetch(`/api/matters/${activeMatterId}/ai-requests`, {
                    method: "POST",
                    body: JSON.stringify({
                      document_id: selectedDocId,
                      branch_id: selectedBranchId,
                      block_id: aiModal.blockId,
                      selected_text: aiModal.selectedText,
                      instruction: aiInstruction,
                      context_ids: aiSelectedCtxIds,
                      provider_mode: "demo",
                    }),
                  });
                  setAiModal(null);
                  setAiRequests(await apiFetch(`/api/matters/${activeMatterId}/ai-requests`));
                  setActiveTab("ai");
                  notify("success", "Queued AI rewrite request. Deliver or test edge cases in the AI Suggestions tab.");
                }}
                className="btn-primary"
                style={{ padding: "7px 14px", fontSize: 12 }}
              >
                Queue Request
              </button>
            </div>
          </div>
        </div>
      )}
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        matters={matters}
        documents={documents}
        onSelectMatter={(mid) => setActiveMatterId(mid)}
        onSelectDocument={(did) => {
          setSelectedDocId(did);
          setSelectedBranchId("");
        }}
        onSelectTab={(tab) => setActiveTab(tab)}
        onOpenRedline={() => setRedlineOpen(true)}
        onSignOut={handleLogout}
      />
    </div>
  );
}
