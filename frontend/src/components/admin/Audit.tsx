"use client";

import { useState, type FormEvent } from "react";
import { DataPage, when, type Column } from "@/components/admin/DataPage";
import type { AuditItem } from "@/types/api";

const actions: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.login_failed": "Failed sign-in",
  "auth.logout": "Signed out",
  "auth.password_changed": "Changed their password",
  "user.created": "Account created",
  "user.password_reset": "Password reset",
  "user.disabled": "Account disabled",
  "user.enabled": "Account enabled",
  "query.executed": "Asked a question",
  "document.uploaded": "Added a document",
  "document.indexed": "Document ready",
  "document.failed": "Document failed",
  "document.discarded": "Document discarded",
  "document.duplicate_discarded": "Added a duplicate",
  "document.replaced": "New version in use",
  "intranet.check_asked": "Asked for an intranet check",
  "document.refused": "File refused",
  "document.retried": "Tried a document again",
  "notice.verified": "Corrected and published a notice",
  "notice.rejected": "Rejected a notice",
  "notice.reopened": "Reopened a notice",
  "notice.published": "Notice went live",
  "class_update.posted": "Posted to a class",
  "class_update.changed": "Changed a class update",
  "class_update.withdrawn": "Took back a class update",
  "class_rep.appointed": "Added a class representative",
  "class_rep.removed": "Removed a class representative",
  "account.section_changed": "Chose their section",
  "reminder.created": "Set a reminder",
};

const columns: Column<AuditItem>[] = [
  { name: "Time", cell: (a) => when(a.created_at) },
  { name: "Action", cell: (a) => <span className="whitespace-nowrap">{actions[a.action] ?? a.action}</span> },
  // The worker acts without an account. A failed sign-in may name one that does not exist.
  { name: "Account", cell: (a) => a.user_email ?? <span className="text-soft">{a.action === "auth.login_failed" ? "Unknown" : "System"}</span> },
  { name: "About", cell: (a) => (a.entity_type === "user" && a.entity_name === a.user_email ? "" : a.entity_name) },
  { name: "Address", cell: (a) => a.ip_address ?? "" },
];

const field = "h-9 rounded-lg border border-line bg-raised px-2.5 text-sm hover:border-soft focus:border-accent focus:outline-none";

export function Audit() {
  const [action, setAction] = useState("");
  const [account, setAccount] = useState("");
  const [day, setDay] = useState("");

  const filter = new URLSearchParams();
  if (action) filter.set("action", action);
  if (account) filter.set("account", account);
  if (day) {
    const start = new Date(`${day}T00:00`);
    const end = new Date(start);
    end.setDate(end.getDate() + 1);
    filter.set("from", start.toISOString());
    filter.set("to", new Date(end.getTime() - 1).toISOString());
  }

  function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAccount(String(new FormData(event.currentTarget).get("account")).trim());
  }

  return (
    <DataPage
      title="Audit log"
      description="A permanent record. Entries can't be edited or deleted."
      path="/admin/audit-log"
      filter={filter.toString()}
      columns={columns}
      empty={filter.size ? "Nothing matches." : "Nothing recorded yet."}
    >
      <form onSubmit={find} className="mt-6 flex flex-wrap gap-2">
        <select aria-label="Action" value={action} onChange={(event) => setAction(event.target.value)} className={field}>
          <option value="">All actions</option>
          {Object.entries(actions).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input type="date" aria-label="Day" value={day} onChange={(event) => setDay(event.target.value)} className={field} />
        <input
          type="search"
          name="account"
          aria-label="Account"
          placeholder="Email, then Enter"
          onBlur={(event) => setAccount(event.target.value.trim())}
          className={`${field} w-56`}
        />
      </form>
    </DataPage>
  );
}
