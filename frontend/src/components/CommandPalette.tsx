"use client";

import React, { useEffect, useState } from "react";
import { FileText, Folder, GitBranch, Search, Shield, Sparkles, Table2, Users } from "lucide-react";
import { DocumentItem, MatterSummary } from "@/types/workspace";

export interface CommandAction {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: React.ReactNode;
  onSelect: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  matters: MatterSummary[];
  documents: DocumentItem[];
  onSelectMatter: (matterId: string) => void;
  onSelectDocument: (docId: string) => void;
  onSelectTab: (tab: "editor" | "review_table" | "branches" | "ai" | "team") => void;
  onOpenRedline: () => void;
  onSignOut: () => void;
}

export default function CommandPalette({
  open,
  onClose,
  matters,
  documents,
  onSelectMatter,
  onSelectDocument,
  onSelectTab,
  onOpenRedline,
  onSignOut,
}: CommandPaletteProps) {
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (open) setQuery("");
  }, [open]);

  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && open) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, onClose]);

  if (!open) return null;

  const actions: CommandAction[] = [
    {
      id: "tab-editor",
      group: "Navigation",
      label: "Go to Editor & Live Preview",
      icon: <FileText size={14} />,
      onSelect: () => onSelectTab("editor"),
    },
    {
      id: "tab-redline",
      group: "Navigation",
      label: "Open Visual Redline Diff",
      hint: "Compare versions",
      icon: <GitBranch size={14} />,
      onSelect: () => {
        onSelectTab("editor");
        onOpenRedline();
      },
    },
    {
      id: "tab-review",
      group: "Navigation",
      label: "Go to Evidence Review Table",
      icon: <Table2 size={14} />,
      onSelect: () => onSelectTab("review_table"),
    },
    {
      id: "tab-branches",
      group: "Navigation",
      label: "Go to Branches & Merge",
      icon: <GitBranch size={14} />,
      onSelect: () => onSelectTab("branches"),
    },
    {
      id: "tab-ai",
      group: "Navigation",
      label: "Go to AI Suggestions",
      icon: <Sparkles size={14} />,
      onSelect: () => onSelectTab("ai"),
    },
    {
      id: "tab-team",
      group: "Navigation",
      label: "Go to Team, Share Links & Audit",
      icon: <Users size={14} />,
      onSelect: () => onSelectTab("team"),
    },
    ...matters.map((m) => ({
      id: `matter-${m.id}`,
      group: "Cases",
      label: `${m.client_name} — ${m.name}`,
      hint: m.my_role,
      icon: <Folder size={14} />,
      onSelect: () => onSelectMatter(m.id),
    })),
    ...documents.map((d) => ({
      id: `doc-${d.id}`,
      group: "Documents",
      label: d.title.replace(/\.(docx|pdf)$/i, "").replace(/_/g, " "),
      hint: d.is_archived ? `v${d.source_revision} · Older` : `v${d.source_revision}`,
      icon: <FileText size={14} />,
      onSelect: () => {
        onSelectDocument(d.id);
        onSelectTab("editor");
      },
    })),
    {
      id: "act-signout",
      group: "Account",
      label: "Sign out",
      icon: <Shield size={14} />,
      onSelect: onSignOut,
    },
  ];

  const q = query.trim().toLowerCase();
  const filtered = q
    ? actions.filter(
        (a) =>
          a.label.toLowerCase().includes(q) ||
          a.group.toLowerCase().includes(q) ||
          (a.hint || "").toLowerCase().includes(q)
      )
    : actions;

  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(9, 9, 11, 0.38)",
        backdropFilter: "blur(3px)",
        display: "flex",
        alignItems: "flex-start",
        justifyContent: "center",
        paddingTop: "12vh",
        zIndex: 80,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="card"
        style={{
          width: "100%",
          maxWidth: 540,
          overflow: "hidden",
          boxShadow: "var(--shadow-md)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "12px 16px",
            borderBottom: "1px solid var(--border)",
          }}
        >
          <Search size={15} color="#71717a" />
          <input
            autoFocus
            type="text"
            placeholder="Jump to a case, document, or action..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            style={{
              flex: 1,
              border: "none",
              boxShadow: "none",
              fontSize: 13,
              background: "transparent",
            }}
          />
          <kbd
            style={{
              fontSize: 10,
              padding: "2px 6px",
              borderRadius: 5,
              border: "1px solid var(--border)",
              color: "var(--ink-muted)",
              background: "var(--bg)",
            }}
          >
            ESC
          </kbd>
        </div>

        <div style={{ maxHeight: 360, overflowY: "auto", padding: 8 }}>
          {filtered.length === 0 ? (
            <div style={{ padding: 20, textAlign: "center", fontSize: 12, color: "var(--ink-muted)" }}>
              No matching commands or documents.
            </div>
          ) : (
            filtered.map((item) => (
              <button
                key={item.id}
                onClick={() => {
                  item.onSelect();
                  onClose();
                }}
                style={{
                  width: "100%",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 10,
                  padding: "9px 12px",
                  borderRadius: 8,
                  border: "none",
                  background: "transparent",
                  textAlign: "left",
                  fontSize: 13,
                  color: "var(--ink)",
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.background = "var(--surface-muted)";
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.background = "transparent";
                }}
              >
                <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span style={{ color: "var(--ink-muted)" }}>{item.icon}</span>
                  <span>{item.label}</span>
                </span>
                <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                  {item.hint || item.group}
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
