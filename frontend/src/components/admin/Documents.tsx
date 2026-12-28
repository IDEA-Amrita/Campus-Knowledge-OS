"use client";

import { useState } from "react";
import { DataPage, when, type Column } from "@/components/admin/DataPage";
import { EventMails } from "@/components/admin/EventMails";
import { IntranetCheck } from "@/components/admin/IntranetCheck";
import { Upload } from "@/components/admin/Upload";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { DocumentItem } from "@/types/api";

const kinds = { curriculum: "Curriculum", notice: "Notice", pyq: "Question paper", campus: "Campus information" };
const states = {
  pending: ["Waiting", "text-soft"],
  processing: ["Processing", "text-warn"],
  indexed: ["Ready", "text-good"],
  failed: ["Failed", "text-bad"],
  discarded: ["Discarded", "text-soft"],
} as const;

const noticeStates = {
  pending_verification: ["Taken back", "text-warn"],
  active: ["Live", "text-good"],
  superseded: ["Replaced", "text-soft"],
  rejected: ["Rejected", "text-soft"],
} as const;

export function Documents() {
  const { user } = useAuth();
  const [version, setVersion] = useState(0);
  const [error, setError] = useState("");
  const reload = () => setVersion((count) => count + 1);

  async function retry(id: string) {
    setError("");
    try {
      await api(`/admin/documents/${id}/retry`, { method: "POST" });
    } catch (problem) {
      setError((problem as Error).message);
    }
    reload();
  }

  const columns: Column<DocumentItem>[] = [
    { name: "Document", cell: (d) => <span className="font-medium">{d.title ?? d.filename}</span> },
    { name: "Type", cell: (d) => kinds[d.doc_type] },
    {
      name: "Status",
      cell: (d) => (
        <>
          {d.status === "indexed" && d.notice_status ? (
            <span className={`whitespace-nowrap ${noticeStates[d.notice_status][1]}`}>{noticeStates[d.notice_status][0]}</span>
          ) : (
            <span className={states[d.status][1]}>{states[d.status][0]}</span>
          )}
          {d.status === "failed" && (
            <>
              <p className="mt-0.5 min-w-48 text-soft">{d.error_message}</p>
              <button onClick={() => void retry(d.id)} className="press mt-1 text-accent hover:underline">
                Try again
              </button>
            </>
          )}
        </>
      ),
    },
    { name: "Pages", cell: (d) => d.page_count ?? "" },
    { name: "Departments", cell: (d) => d.permitted_departments?.join(", ") ?? "All" },
    { name: "Added", cell: (d) => when(d.created_at) },
  ];

  return (
    <DataPage
      title="Documents"
      description={user?.role === "faculty" ? "Notices and question papers you added for your department." : "Everything the assistant can draw on."}
      path="/admin/documents"
      columns={columns}
      version={version}
      unfinished={(d) => d.status === "pending" || d.status === "processing"}
      empty="No documents yet. Add the first one above."
    >
      {user?.role === "platform_admin" && <IntranetCheck onFinished={reload} />}
      {user?.role === "platform_admin" && <EventMails />}
      <Upload onAdded={reload} />
      {error && (
        <p role="alert" className="mt-4 text-sm text-bad">
          {error}
        </p>
      )}
    </DataPage>
  );
}
