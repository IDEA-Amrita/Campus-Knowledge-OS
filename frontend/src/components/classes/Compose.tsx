"use client";

import { LoaderCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { field, KINDS, plain, primary } from "@/components/classes/fields";
import { api } from "@/lib/api";
import type { ClassOption, ClassUpdate, UpdateDraft } from "@/types/api";

const asDraft = (item: ClassUpdate): UpdateDraft => ({
  ...item,
  course: [item.course_code, item.course_name].filter(Boolean).join(" ") || null,
});

interface FormProps {
  draft: UpdateDraft;
  classes: ClassOption[];
  /** The update that is being changed. */
  id?: string;
  /** Only for the plan of the student who writes it. */
  own?: boolean;
  onDone: () => void;
  onCancel: () => void;
}

/** What was understood, to check and correct before the class sees it. */
export function UpdateForm({ draft, classes, id, own = false, onDone, onCancel }: FormProps) {
  const programmes = [...new Set([...classes.map((item) => item.department_code), draft.department_code].filter((code) => code !== null))];
  const [programme, setProgramme] = useState(draft.department_code ?? "");
  const [batch, setBatch] = useState(draft.batch_year ? String(draft.batch_year) : "");
  const [section, setSection] = useState(draft.section ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const batches = classes.filter((item) => item.department_code === programme);
  const chosen = batches.find((item) => String(item.batch_year) === batch);
  const sections = [...new Set([...(chosen?.sections ?? []), ...(section ? [section] : [])])].sort();
  // Someone with a single class has nothing to choose.
  const fixed = own || classes.length === 1 && classes[0]?.sections.length === 1;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(
      [...new FormData(event.currentTarget)].map(([name, value]) => [name, String(value).trim() || null]),
    );
    const body = JSON.stringify({ ...values, department_code: programme, batch_year: Number(batch), section: section || null, private: own });
    setBusy(true);
    setError("");
    try {
      await api(`/classes/updates${id ? `/${id}` : ""}`, { method: id ? "PUT" : "POST", body });
      onDone();
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }

  const wide = own ? "sm:col-span-2" : "sm:col-span-2 lg:col-span-3";
  const target = `${programme}${section ? ` ${section}` : ""}`;
  return (
    <form onSubmit={(event) => void submit(event)} className="rise mt-4 text-sm font-medium">
      <div className={`grid gap-4 sm:grid-cols-2 ${own ? "" : "lg:grid-cols-3"}`}>
        <label>
          What
          <input name="title" required minLength={3} maxLength={200} defaultValue={draft.title} className={field} />
        </label>
        <label>
          Course
          <input name="course" maxLength={255} defaultValue={draft.course ?? ""} placeholder="Code, name or short form" className={field} />
        </label>
        <label>
          Type
          <select name="kind" defaultValue={draft.kind} className={field}>
            {Object.entries(KINDS).map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Date
          <input name="due_date" type="date" required defaultValue={draft.due_date ?? ""} className={field} />
        </label>
        <label>
          Time
          <input name="due_time" type="time" defaultValue={draft.due_time?.slice(0, 5) ?? ""} className={field} />
        </label>
        <label>
          Venue
          <input name="venue" maxLength={100} defaultValue={draft.venue ?? ""} className={field} />
        </label>
        <label className={wide}>
          Topics
          <input name="topics" maxLength={1000} defaultValue={draft.topics ?? ""} placeholder="Separate them with commas. The study plan uses them." className={field} />
        </label>
        <label className={wide}>
          Note
          <input name="details" maxLength={1000} defaultValue={draft.details ?? ""} placeholder={own ? "Anything to remember" : "Anything else the class should know"} className={field} />
        </label>
        {!fixed && (
          <>
            <label>
              Programme
              <select
                required
                value={programme}
                onChange={(event) => {
                  setProgramme(event.target.value);
                  setBatch("");
                  setSection("");
                }}
                className={field}
              >
                <option value="">Choose</option>
                {programmes.map((code) => (
                  <option key={code}>{code}</option>
                ))}
              </select>
            </label>
            <label>
              Batch
              <select required value={batch} onChange={(event) => setBatch(event.target.value)} className={field}>
                <option value="">Choose</option>
                {batches.map((item) => (
                  <option key={item.batch_year} value={item.batch_year}>
                    {item.batch_year}, semester {item.semester}
                  </option>
                ))}
                {batch && !chosen && <option value={batch}>{batch}</option>}
              </select>
            </label>
            <label>
              Section
              <select value={section} onChange={(event) => setSection(event.target.value)} className={field}>
                <option value="">All sections</option>
                {sections.map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-3 font-normal text-bad">
          {error}
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <button disabled={busy} className={primary}>
          {busy && <LoaderCircle size={16} className="animate-spin" />}
          {id ? "Save changes" : own ? "Add to my plan" : programme ? `Post to ${target}` : "Post"}
        </button>
        <button type="button" onClick={onCancel} className={plain}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export const EditUpdate = ({ item, ...rest }: Omit<FormProps, "draft" | "id"> & { item: ClassUpdate }) => (
  <UpdateForm draft={asDraft(item)} id={item.id} own={item.private} {...rest} />
);

/** One line, as it would be written in the class group. */
export function Compose({ classes, onPosted }: { classes: ClassOption[]; onPosted: () => void }) {
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<UpdateDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ good: boolean; text: string } | null>(null);

  async function read(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNote(null);
    try {
      setDraft(await api<UpdateDraft>("/classes/updates/read", { method: "POST", body: JSON.stringify({ text }) }));
    } catch (problem) {
      setNote({ good: false, text: (problem as Error).message });
    }
    setBusy(false);
  }

  return (
    <section aria-label="Post an update" className="mt-6 rounded-xl border border-line p-4">
      <form onSubmit={(event) => void read(event)} className="flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1 basis-64 text-sm font-medium">
          Tell your class
          <input
            value={text}
            onChange={(event) => setText(event.target.value)}
            required
            minLength={3}
            maxLength={1000}
            disabled={draft !== null}
            placeholder="jan 7 cse b lab eval 2 daa topics: backtracking, dp"
            className={`${field} disabled:opacity-60`}
          />
        </label>
        {!draft && (
          <button disabled={busy} className={primary}>
            {busy && <LoaderCircle size={16} className="animate-spin" />}
            Continue
          </button>
        )}
      </form>
      {draft && (
        <UpdateForm
          draft={draft}
          classes={classes}
          onCancel={() => setDraft(null)}
          onDone={() => {
            setDraft(null);
            setText("");
            setNote({ good: true, text: "Posted. The class sees it now, and the assistant knows it." });
            onPosted();
          }}
        />
      )}
      {note && (
        <p role={note.good ? "status" : "alert"} className={`rise mt-3 text-sm ${note.good ? "text-good" : "text-bad"}`}>
          {note.text}
        </p>
      )}
    </section>
  );
}
