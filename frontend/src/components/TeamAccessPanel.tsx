"use client";

import React, { useState } from "react";
import { Copy, Link2, MailPlus, Shield, Trash2 } from "lucide-react";

interface TeamAccessPanelProps {
  members: any[];
  invitations: any[];
  shareLinks: any[];
  activity: any[];
  permissions: string[];
  currentUserId: string;
  selectedDocumentTitle?: string;
  onChangeRole: (userId: string, role: string) => void;
  onRemoveMember: (userId: string) => void;
  onCreateInvitation: (email: string, role: string) => void;
  onAcceptInvitation: (token: string) => void;
  onCreateShareLink: (label: string, hours: number) => void;
  onRevokeShareLink: (linkId: string) => void;
  latestInviteToken: string | null;
  latestShareToken: string | null;
}

export default function TeamAccessPanel({
  members,
  invitations,
  shareLinks,
  activity,
  permissions,
  currentUserId,
  selectedDocumentTitle,
  onChangeRole,
  onRemoveMember,
  onCreateInvitation,
  onAcceptInvitation,
  onCreateShareLink,
  onRevokeShareLink,
  latestInviteToken,
  latestShareToken,
}: TeamAccessPanelProps) {
  const canManage = permissions.includes("manage_members");
  const canInvite = permissions.includes("invite");
  const canShare = permissions.includes("approve");

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("invited_reviewer");
  const [acceptToken, setAcceptToken] = useState("");
  const [shareLabel, setShareLabel] = useState("Client Read-Only Review");
  const [shareHours, setShareHours] = useState(48);

  const shareUrl =
    latestShareToken && typeof window !== "undefined"
      ? `${window.location.origin}/?share=${encodeURIComponent(latestShareToken)}`
      : "";

  return (
    <div className="equal-two-grid">
      {/* Left: Members, Invitations & Client Share Links */}
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="card" style={{ padding: 20 }}>
          <div style={{ fontWeight: 600, fontSize: 15, display: "flex", alignItems: "center", gap: 7, marginBottom: 14 }}>
            <Shield size={16} color="#71717a" /> Case Team &amp; Permissions
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {members.map((m) => (
              <div
                key={m.id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "10px 12px",
                  borderRadius: 10,
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  fontSize: 12,
                  gap: 8,
                }}
              >
                <div>
                  <div style={{ fontWeight: 600 }}>{m.name}</div>
                  <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{m.email}</div>
                </div>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  {canManage && m.id !== currentUserId ? (
                    <>
                      <select
                        value={m.role}
                        onChange={(e) => onChangeRole(m.id, e.target.value)}
                        style={{
                          padding: "5px 8px",
                          borderRadius: 8,
                          border: "1px solid var(--border)",
                          background: "var(--surface)",
                          fontSize: 11,
                        }}
                      >
                        <option value="partner">partner</option>
                        <option value="editor">editor</option>
                        <option value="invited_reviewer">invited_reviewer</option>
                      </select>
                      <button
                        onClick={() => onRemoveMember(m.id)}
                        title="Remove Case Access Immediately"
                        style={{
                          padding: "5px 7px",
                          borderRadius: 8,
                          border: "1px solid #fecaca",
                          background: "#fef2f2",
                          color: "#dc2626",
                        }}
                      >
                        <Trash2 size={12} />
                      </button>
                    </>
                  ) : (
                    <span
                      style={{
                        padding: "3px 9px",
                        borderRadius: 999,
                        background: "var(--surface-muted)",
                        color: "var(--ink)",
                        fontSize: 11,
                        fontWeight: 600,
                      }}
                    >
                      {m.role}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>

          {canInvite && (
            <div style={{ borderTop: "1px solid var(--border)", marginTop: 16, paddingTop: 14 }}>
              <div style={{ fontSize: 13, fontWeight: 600, display: "flex", alignItems: "center", gap: 6, marginBottom: 8 }}>
                <MailPlus size={14} color="#71717a" /> Single-Use Expiring Invitation
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <input
                  type="email"
                  placeholder="Colleague email..."
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  style={{
                    flex: 1,
                    minWidth: 160,
                    padding: "7px 10px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                  }}
                />
                <select
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value)}
                  style={{
                    padding: "7px 9px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    fontSize: 12,
                  }}
                >
                  <option value="invited_reviewer">invited_reviewer</option>
                  <option value="editor">editor</option>
                  <option value="partner">partner</option>
                </select>
                <button
                  onClick={() => {
                    if (!inviteEmail.trim()) return;
                    onCreateInvitation(inviteEmail, inviteRole);
                    setInviteEmail("");
                  }}
                  className="btn-primary"
                  style={{ padding: "7px 12px", fontSize: 12 }}
                >
                  Invite
                </button>
              </div>
              {latestInviteToken && (
                <div
                  style={{
                    marginTop: 10,
                    padding: 10,
                    background: "#f0fdf4",
                    border: "1px solid #bbf7d0",
                    borderRadius: 8,
                    fontSize: 11,
                  }}
                >
                  <strong>Single-use invite token:</strong> <code>{latestInviteToken}</code>
                </div>
              )}
              {invitations.length > 0 && (
                <div style={{ marginTop: 8, fontSize: 11, color: "var(--ink-muted)" }}>
                  Recent invites: {invitations.slice(0, 3).map((i) => `${i.email} (${i.used_at ? "used" : "pending"})`).join(", ")}
                </div>
              )}
            </div>
          )}

          <div style={{ borderTop: "1px solid var(--border)", marginTop: 16, paddingTop: 14 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>Accept Case Invitation</div>
            <div style={{ display: "flex", gap: 6 }}>
              <input
                type="text"
                placeholder="Paste single-use invite token..."
                value={acceptToken}
                onChange={(e) => setAcceptToken(e.target.value)}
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
                onClick={() => {
                  if (!acceptToken.trim()) return;
                  onAcceptInvitation(acceptToken);
                  setAcceptToken("");
                }}
                className="btn-secondary"
                style={{ padding: "7px 12px", fontSize: 12 }}
              >
                Join Case
              </button>
            </div>
          </div>
        </div>

        {/* Client View-Only Share Links Card */}
        <div className="card" style={{ padding: 20 }}>
          <div style={{ fontWeight: 600, fontSize: 15, display: "flex", alignItems: "center", gap: 7, marginBottom: 6 }}>
            <Link2 size={16} color="#71717a" /> Expiring View-Only Client Share Links
          </div>
          <p style={{ margin: "0 0 12px", fontSize: 12, color: "var(--ink-muted)" }}>
            Shares only the exact document snapshot without internal team comments, AI contexts, or other case files.
          </p>

          {canShare && selectedDocumentTitle && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
              <input
                type="text"
                value={shareLabel}
                onChange={(e) => setShareLabel(e.target.value)}
                placeholder="Share label..."
                style={{
                  flex: 1,
                  minWidth: 150,
                  padding: "7px 10px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  fontSize: 12,
                }}
              />
              <select
                value={shareHours}
                onChange={(e) => setShareHours(Number(e.target.value))}
                style={{
                  padding: "7px 9px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  fontSize: 12,
                }}
              >
                <option value={1}>1 hour</option>
                <option value={24}>24 hours</option>
                <option value={48}>48 hours</option>
              </select>
              <button
                onClick={() => onCreateShareLink(shareLabel, shareHours)}
                className="btn-primary"
                style={{ padding: "7px 12px", fontSize: 12 }}
              >
                Create Link
              </button>
            </div>
          )}

          {shareUrl && (
            <div
              style={{
                padding: 10,
                background: "#f0fdf4",
                border: "1px solid #bbf7d0",
                borderRadius: 8,
                fontSize: 11,
                marginBottom: 12,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
              }}
            >
              <code style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{shareUrl}</code>
              <button
                onClick={() => navigator.clipboard?.writeText(shareUrl)}
                className="btn-secondary"
                style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "4px 8px", fontSize: 11, flexShrink: 0 }}
              >
                <Copy size={11} /> Copy
              </button>
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {shareLinks.length === 0 && (
              <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>No active share links yet.</div>
            )}
            {shareLinks.map((sl) => (
              <div
                key={sl.id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "8px 10px",
                  borderRadius: 8,
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  fontSize: 12,
                }}
              >
                <div>
                  <strong>{sl.label}</strong> · {sl.document_title} (v{sl.revision_number})
                  <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {sl.revoked_at ? "Revoked" : `Expires ${new Date(sl.expires_at).toLocaleString()}`}
                  </div>
                </div>
                {canShare && !sl.revoked_at && (
                  <button
                    onClick={() => onRevokeShareLink(sl.id)}
                    className="btn-secondary"
                    style={{ padding: "4px 8px", fontSize: 11, color: "#dc2626", borderColor: "#fecaca" }}
                  >
                    Revoke
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Right: Attribution Audit Log */}
      <div className="card" style={{ padding: 20 }}>
        <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 14 }}>Case Audit Activity</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 620, overflowY: "auto" }}>
          {activity.map((a) => (
            <div
              key={a.id}
              style={{
                padding: "9px 12px",
                background: "var(--bg)",
                borderRadius: 8,
                border: "1px solid var(--border)",
                fontSize: 12,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                <strong>{a.action}</strong>
                <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                  {new Date(a.created_at).toLocaleString()}
                </span>
              </div>
              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
                Actor: {a.user_name || a.user_id || "System"} · Target: {a.target_type || "-"} {a.target_id || ""}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
