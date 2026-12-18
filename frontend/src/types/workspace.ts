export interface TextRun {
  text: string;
  bold: boolean;
  italic: boolean;
}

export interface DocBlock {
  id: string;
  type: "heading" | "paragraph" | "list_item";
  level: number;
  list_type: "bullet" | "number" | null;
  clause_key?: string | null;
  runs: TextRun[];
}

export interface UserInfo {
  id: string;
  firm_id: string;
  firm_name: string;
  name: string;
  email: string;
  global_role: string;
}

export interface MatterSummary {
  id: string;
  firm_id: string;
  client_id: string;
  name: string;
  client_name: string;
  firm_name: string;
  my_role: "partner" | "editor" | "invited_reviewer";
}

export interface DocumentItem {
  id: string;
  matter_id: string;
  folder_id: string | null;
  title: string;
  doc_type: "editable" | "source_file";
  mime_type: string;
  original_filename: string;
  logical_source_id: string | null;
  source_revision: number;
  replaces_document_id: string | null;
  is_archived: number;
  file_sha256: string | null;
  file_size: number;
  updated_at: string;
}

export interface BranchItem {
  id: string;
  document_id: string;
  name: string;
  base_revision_id: string | null;
  head_revision_id: string | null;
  created_by: string;
  created_by_name?: string;
  is_merged: number;
}

export interface RevisionItem {
  id: string;
  document_id: string;
  branch_id: string;
  revision_number: number;
  parent_revision_id: string | null;
  second_parent_revision_id: string | null;
  content_hash: string;
  change_note: string;
  author_id: string;
  author_name: string;
  created_at: string;
  blocks?: DocBlock[];
}

export interface CommentItem {
  id: string;
  document_id: string;
  branch_id: string;
  revision_id: string;
  block_id: string;
  quote_snapshot: string;
  body: string;
  author_id: string;
  author_name: string;
  status: "OPEN" | "RESOLVED";
  anchor_status: "VALID" | "MOVED" | "UNRESOLVED";
  resolved_by_name?: string | null;
  created_at: string;
}
