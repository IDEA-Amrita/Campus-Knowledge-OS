"use client";

import { DataPage, when, type Column } from "@/components/admin/DataPage";
import type { DocumentItem } from "@/types/api";

const kinds = { curriculum: "Curriculum", notice: "Notice", pyq: "Question paper", campus: "Campus information" };
const states = {
  pending: ["Waiting", "text-soft"],
  processing: ["Processing", "text-warn"],
  indexed: ["Ready", "text-good"],
  failed: ["Failed", "text-bad"],
  discarded: ["Discarded", "text-soft"],
} as const;

const columns: Column<DocumentItem>[] = [
  { name: "Document", cell: (d) => <span className="font-medium">{d.title ?? d.filename}</span> },
  { name: "Type", cell: (d) => kinds[d.doc_type] },
  { name: "Status", cell: (d) => <span className={states[d.status][1]}>{states[d.status][0]}</span> },
  { name: "Departments", cell: (d) => d.permitted_departments?.join(", ") ?? "All" },
  { name: "Added", cell: (d) => when(d.created_at) },
];

export function Documents() {
  return (
    <DataPage
      title="Documents"
      description="Everything the assistant can draw on."
      path="/admin/documents"
      columns={columns}
      empty="No documents yet. Uploading arrives in the next milestone."
    />
  );
}
