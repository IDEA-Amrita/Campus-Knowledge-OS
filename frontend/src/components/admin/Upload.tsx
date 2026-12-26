"use client";

import { FileUp, LoaderCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { EXAMS } from "@/lib/papers";

const field =
  "mt-1.5 h-10 w-full rounded-lg border border-line bg-raised px-3 text-sm focus:border-accent focus:outline-none";

export function Upload({ onAdded }: { onAdded: () => void }) {
  const { user } = useAuth();
  const [file, setFile] = useState<File | null>(null);
  const teaches = user?.role === "faculty";
  const first = teaches ? "pyq" : "curriculum";
  const [kind, setKind] = useState(first);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ good: boolean; text: string } | null>(null);
  const everywhere = user?.role === "platform_admin";
  const pictures = kind === "notice" || kind === "pyq";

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
          ? teaches
            ? "Added. Students see it once your department administrator approves it."
            : "Added. Once it is read, approve it under Check notices."
          : "Added. It becomes searchable when its status is Ready.";
      setNote({ good: true, text });
      form.reset();
      setFile(null);
      setKind(first);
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
        <span className="min-w-0 truncate">{file ? file.name : `Drop a PDF${kind === "pyq" ? ", Word file or photo" : pictures ? " or photo" : ""} here or choose one (up to 50 MB)`}</span>
        <input
          type="file"
          accept={kind === "pyq" ? ".pdf,.docx,.jpg,.jpeg,.png,.txt,.md" : pictures ? ".pdf,.jpg,.jpeg,.png,.txt,.md" : ".pdf,.txt,.md"}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          className="sr-only"
        />
      </label>
      <div className="mt-4 grid gap-4 text-sm font-medium sm:grid-cols-2 lg:grid-cols-3">
        <label>
          Type
          <select name="doc_type" value={kind} onChange={(event) => setKind(event.target.value)} className={field}>
            {!teaches && <option value="curriculum">Curriculum</option>}
            <option value="notice">Notice or circular</option>
            <option value="pyq">Question paper</option>
            {!teaches && <option value="campus">Campus information</option>}
          </select>
        </label>
        <label className="lg:col-span-2">
          Title
          <input name="title" maxLength={300} placeholder={pictures ? `Read from the ${kind === "notice" ? "notice" : "paper"} when left empty` : "Shown with every answer"} className={field} />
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
        {kind === "pyq" && (
          <>
            <p className="font-normal text-soft sm:col-span-2 lg:col-span-3">
              These are read from the paper. Fill in only what it doesn&apos;t show.
            </p>
            <label>
              Course code
              <input name="subject_code" maxLength={30} placeholder="19CSE301" className={field} />
            </label>
            <label>
              Course name
              <input name="subject_name" maxLength={255} placeholder="Database Management Systems" className={field} />
            </label>
            <label>
              Year of the exam
              <input name="academic_year" type="number" min={1980} max={2100} placeholder="2023" className={field} />
            </label>
            <label>
              Exam
              <select name="exam_type" defaultValue="" className={field}>
                <option value="">Read from the paper</option>
                {Object.entries(EXAMS).map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Branches
              <input name="branch" maxLength={50} pattern="[A-Za-z, ]+" placeholder="CSE, ECE" className={field} />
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
