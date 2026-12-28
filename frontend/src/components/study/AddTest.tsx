"use client";

import { LoaderCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { UpdateForm } from "@/components/classes/Compose";
import { field, plain, primary } from "@/components/classes/fields";
import { api } from "@/lib/api";
import type { UpdateDraft } from "@/types/api";

/** A test that nobody posted. It goes into this student's plan and nowhere else. */
export function AddTest({ onAdded, onCancel }: { onAdded: () => void; onCancel: () => void }) {
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<UpdateDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function read(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const found = await api<UpdateDraft>("/classes/updates/read", { method: "POST", body: JSON.stringify({ text }) });
      setDraft(found.kind === "evaluation" || found.kind === "assignment" ? found : { ...found, kind: "evaluation" });
    } catch (problem) {
      setError((problem as Error).message);
    }
    setBusy(false);
  }

  return (
    <section aria-label="Add a test" className="rise mt-5 rounded-xl border border-line p-4">
      {draft ? (
        <UpdateForm draft={draft} classes={[]} own onCancel={onCancel} onDone={onAdded} />
      ) : (
        <form onSubmit={(event) => void read(event)}>
          <label className="block text-sm font-medium">
            What is it, when, and on which topics?
            <input
              value={text}
              onChange={(event) => setText(event.target.value)}
              required
              autoFocus
              minLength={3}
              maxLength={1000}
              placeholder="jan 9 os quiz topics: paging, deadlocks"
              className={field}
            />
          </label>
          <p className="mt-2 text-sm text-soft">Only you will see it.</p>
          {error && (
            <p role="alert" className="mt-2 text-sm text-bad">
              {error}
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <button disabled={busy} className={primary}>
              {busy && <LoaderCircle size={16} className="animate-spin" />} Continue
            </button>
            <button type="button" onClick={onCancel} className={plain}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
