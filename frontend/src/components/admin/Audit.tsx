"use client";

import { DataPage, when, type Column } from "@/components/admin/DataPage";
import type { AuditItem } from "@/types/api";

const actions: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.login_failed": "Failed sign-in",
  "auth.logout": "Signed out",
};

const columns: Column<AuditItem>[] = [
  { name: "Time", cell: (a) => when(a.created_at) },
  { name: "Action", cell: (a) => actions[a.action] ?? a.action },
  { name: "Account", cell: (a) => a.user_email ?? <span className="text-soft">Unknown</span> },
  { name: "Address", cell: (a) => a.ip_address ?? "" },
];

export function Audit() {
  return (
    <DataPage
      title="Audit log"
      description="A permanent record. Entries can't be edited or deleted."
      path="/admin/audit-log"
      columns={columns}
      empty="Nothing recorded yet."
    />
  );
}
