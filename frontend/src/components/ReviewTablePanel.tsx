"use client";

import React, { useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";

interface ReviewTablePanelProps {
  entries: any[];
  canEdit: boolean;
  onRefresh: () => void;
  onSaveCorrection: (fieldKey: string, correction: string) => void;
  onOpenSourceDocument: (docId: string) => void;
}

export default function ReviewTablePanel({
  entries,
  canEdit,
  onRefresh,
  onSaveCorrection,
  onOpenSourceDocument,
}: ReviewTablePanelProps) {
  const [draftCorrections, setDraftCorrections] = useState<Record<string, string>>({});

  return (
    <div className="card" style={{ padding: 24 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 18,
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, letterSpacing: "-0.01em" }}>
            Evidence-Linked Review Table
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--ink-muted)" }}>
            Extracts key deal terms from case documents. Lawyer corrections stay clearly labelled while preserving original source values and version links.
          </p>
        </div>
        <button
          onClick={onRefresh}
          className="btn-secondary"
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "7px 12px",
            fontSize: 12,
          }}
        >
          <RefreshCw size={13} /> Re-scan Sources
        </button>
      </div>

      <div style={{ overflowX: "auto", border: "1px solid var(--border)", borderRadius: 10 }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <thead>
            <tr
              style={{
                background: "var(--bg)",
                color: "var(--ink-muted)",
                textAlign: "left",
                borderBottom: "1px solid var(--border)",
                fontSize: 12,
              }}
            >
              <th style={{ padding: "11px 14px", fontWeight: 600, width: "16%" }}>Detail</th>
              <th style={{ padding: "11px 14px", fontWeight: 600, width: "42%" }}>Values Found &amp; Source Links</th>
              <th style={{ padding: "11px 14px", fontWeight: 600, width: "18%" }}>Review Status</th>
              <th style={{ padding: "11px 14px", fontWeight: 600, width: "24%" }}>Lawyer Correction</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((row) => (
              <tr key={row.field_key} style={{ borderBottom: "1px solid var(--border)", verticalAlign: "top" }}>
                <td style={{ padding: "14px", fontWeight: 600 }}>{row.field_label}</td>
                <td style={{ padding: "14px" }}>
                  {row.extracted_values?.length === 0 ? (
                    <span style={{ color: "var(--ink-muted)" }}>No value found in active sources.</span>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                      {row.extracted_values.map((v: any, idx: number) => (
                        <div
                          key={idx}
                          style={{
                            background: "var(--bg)",
                            padding: 10,
                            borderRadius: 8,
                            border: "1px solid var(--border)",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                            <strong style={{ fontWeight: 600 }}>{v.value}</strong>
                            <span
                              style={{
                                fontSize: 10,
                                fontWeight: 600,
                                padding: "2px 7px",
                                borderRadius: 999,
                                background:
                                  v.source_status === "Older version"
                                    ? "#fef3c7"
                                    : v.source_status === "Source unavailable"
                                    ? "#fee2e2"
                                    : "#dcfce7",
                                color:
                                  v.source_status === "Older version"
                                    ? "#92400e"
                                    : v.source_status === "Source unavailable"
                                    ? "#991b1b"
                                    : "#166534",
                              }}
                            >
                              {v.source_status || "Active"}
                            </span>
                          </div>
                          <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 4 }}>
                            Source: {v.document_title} (Rev {v.source_revision})
                          </div>
                          <div style={{ fontSize: 12, fontStyle: "italic", marginTop: 3, color: "#3f3f46" }}>
                            “{v.quote}”
                          </div>
                          {v.document_id && v.source_status !== "Source unavailable" && (
                            <button
                              onClick={() => onOpenSourceDocument(v.document_id)}
                              style={{
                                marginTop: 6,
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 4,
                                fontSize: 11,
                                fontWeight: 500,
                                color: "var(--ink)",
                                background: "none",
                                border: "none",
                                padding: 0,
                                textDecoration: "underline",
                              }}
                            >
                              <ExternalLink size={11} /> Open source version
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </td>
                <td style={{ padding: "14px" }}>
                  <span
                    style={{
                      display: "inline-block",
                      padding: "4px 9px",
                      borderRadius: 999,
                      fontSize: 11,
                      fontWeight: 600,
                      background: row.review_status.includes("Different")
                        ? "#fef3c7"
                        : row.review_status.includes("Unknown")
                        ? "#fee2e2"
                        : "#dcfce7",
                      color: row.review_status.includes("Different")
                        ? "#92400e"
                        : row.review_status.includes("Unknown")
                        ? "#991b1b"
                        : "#166534",
                    }}
                  >
                    {row.review_status}
                  </span>
                </td>
                <td style={{ padding: "14px" }}>
                  {row.lawyer_correction && (
                    <div
                      style={{
                        background: "var(--bg)",
                        border: "1px solid var(--border)",
                        borderRadius: 8,
                        padding: 8,
                        marginBottom: 8,
                        fontSize: 12,
                      }}
                    >
                      <div style={{ fontWeight: 600 }}>{row.lawyer_correction}</div>
                      <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
                        By {row.correction_by_name || "Lawyer"} · Not partner approval
                      </div>
                    </div>
                  )}
                  {canEdit && (
                    <div style={{ display: "flex", gap: 6 }}>
                      <input
                        type="text"
                        placeholder="Enter correction..."
                        value={draftCorrections[row.field_key] ?? ""}
                        onChange={(e) =>
                          setDraftCorrections((prev) => ({ ...prev, [row.field_key]: e.target.value }))
                        }
                        style={{
                          flex: 1,
                          padding: "6px 9px",
                          borderRadius: 8,
                          border: "1px solid var(--border)",
                          background: "var(--bg)",
                          fontSize: 12,
                        }}
                      />
                      <button
                        onClick={() => {
                          const val = draftCorrections[row.field_key] || "";
                          if (!val.trim()) return;
                          onSaveCorrection(row.field_key, val);
                          setDraftCorrections((prev) => ({ ...prev, [row.field_key]: "" }));
                        }}
                        className="btn-primary"
                        style={{ padding: "6px 10px", fontSize: 11 }}
                      >
                        Save
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
