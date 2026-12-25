"use client";

import { FileUp, LoaderCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const field =
  "mt-1.5 h-10 w-full rounded-lg border border-line bg-raised px-3 text-sm focus:border-accent focus:outline-none";

export function Upload({ onAdded }: { onAdded: () => void }) {
  const { user } = useAuth();
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState("curriculum");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ good: boolean; text: string } | null>(null);
  const everywhere = user?.role === "platform_admin";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return setNote({ good: false, text: "Choose a file first." });
    const form = event.currentTarget;
    const body = new FormData();
    body.set("file", file);
    for (const [name, value] of new FormData(form)) {
      if (typeof value !== "string" || !value.trim()) continue;
      if (name !== "permitted_departments") body.set(name, value.trim());
      else for (const code of value.split(/[\s,]+/).filter(Boolean)) body.append(name, code);
    }
    setBusy(true);
    setNote(null);
    try {
      const result = await api<{ duplicate: boolean }>("/admin/documents/upload", { method: "POST", body });
      const text = result.duplicate
        ? "This file was already added, so nothing changed."
        : kind === "notice"
          ? "Added. Once it is read, approve it under Check notices."
          : "Added. It becomes searchable when its status is Ready.";
      setNote({ good: true, text });
      form.reset();
      setFile(null);
      setKind("curriculum");
      onAdded();
    } catch (problem) {
      setNote({ good: false, text: (problem as Error).message });
    }
    setBusy(false);
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="mt-6 rounded-xl border border-line p-4">
      <label
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          setFile(event.dataTransfer.files[0] ?? null);
        }}
        className={`press flex cursor-pointer items-center justify-center gap-2.5 rounded-lg border border-dashed px-4 py-6 text-sm focus-within:border-accent ${over ? "border-accent bg-tint" : "border-line hover:border-soft"}`}
      >
        <FileUp size={18} className="shrink-0 text-accent" aria-hidden />
        <span className="min-w-0 truncate">{file ? file.name : `Drop a PDF${kind === "notice" ? " or photo" : ""} here or choose one (up to 50 MB)`}</span>
        <input
          type="file"
          accept={kind === "notice" ? ".pdf,.jpg,.jpeg,.png,.txt,.md" : ".pdf,.txt,.md"}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          className="sr-only"
        />
      </label>
      <div className="mt-4 grid gap-4 text-sm font-medium sm:grid-cols-2 lg:grid-cols-3">
        <label>
          Type
          <select name="doc_type" value={kind} onChange={(event) => setKind(event.target.value)} className={field}>
            <option value="curriculum">Curriculum</option>
            <option value="notice">Notice or circular</option>
            <option value="campus">Campus information</option>
          </select>
        </label>
        <label className="lg:col-span-2">
          Title
          <input name="title" maxLength={300} placeholder={kind === "notice" ? "Read from the notice when left empty" : "Shown with every answer"} className={field} />
        </label>
        {kind === "curriculum" && (
          <>
            <label>
              Programme code
              <input
                name="department_code"
                required
                maxLength={20}
                pattern="[A-Za-z0-9\-]+"
                placeholder="CSE"
                className={field}
              />
            </label>
            <label>
              Regulation year
              <input
                name="regulation_year"
                required
                pattern="20[0-9]{2}"
                inputMode="numeric"
                placeholder="2023"
                className={field}
              />
            </label>
          </>
        )}
        <label>
          Who can see it
          {everywhere ? (
            <input name="permitted_departments" placeholder="Every department, or CSE, ECE" className={field} />
          ) : (
            <input
              disabled
              value={`${user?.department_code ?? "Your department"} only`}
              className={`${field} opacity-70`}
            />
          )}
        </label>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          disabled={busy}
          className="press flex h-10 items-center gap-2 rounded-lg bg-accent px-4 text-sm font-medium text-on-accent hover:bg-accent-strong disabled:opacity-60"
        >
          {busy && <LoaderCircle size={16} className="animate-spin" />}
          Add document
        </button>
        {note && (
          <p role={note.good ? "status" : "alert"} className={`rise text-sm ${note.good ? "text-good" : "text-bad"}`}>
            {note.text}
          </p>
        )}
      </div>
    </form>
  );
}
