"use client";

import { Info, LoaderCircle, Plus, Trash2 } from "lucide-react";
import { useEffect, useId, useState, type FormEvent, type ReactNode } from "react";
import { Changes } from "@/components/notices/Changes";
import { Original } from "@/components/notices/Original";
import { api } from "@/lib/api";
import { longDate } from "@/lib/dates";
import type { NoticeReview } from "@/types/api";

const box =
  "rounded-lg border border-line bg-raised px-3 text-sm focus:border-accent focus:outline-none disabled:opacity-60";
const field = `${box} mt-1 w-full`;
const degrees = {
  BTECH: "B.Tech", MTECH: "M.Tech", IMSC: "Int. M.Sc", MSC: "M.Sc", BSC: "B.Sc", BA: "BA", MA: "MA",
  BSW: "BSW", MSW: "MSW", PHD: "PhD", PGD: "PG Diploma",
};

interface Row {
  key: string;
  id: string | null;
  action_description: string;
  deadline: string;
  deadline_time: string;
  source: string | null;
  confirmed: boolean;
}

function Field({ name, children }: { name: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium">
        {name}
      </label>
      {children(id)}
    </div>
  );
}

export function Review({ id, onDecided }: { id: string; onDecided: () => void }) {
  const [notice, setNotice] = useState<NoticeReview | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const loading = new AbortController();
    api<NoticeReview>(`/admin/notices/${id}`, { signal: loading.signal })
      .then(setNotice)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [id]);

  if (error) {
    return (
      <p role="alert" className="mt-6 text-bad">
        {error}
      </p>
    );
  }
  if (!notice) return <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />;
  return (
    <div className="rise mt-4 grid gap-10 lg:grid-cols-2">
      {notice.status === "pending_verification" ? (
        <Editor notice={notice} onDecided={onDecided} />
      ) : (
        <Decided notice={notice} onDecided={onDecided} />
      )}
      <div className="lg:sticky lg:top-6 lg:self-start">
        <Original documentId={notice.document_id} pages={notice.page_count ?? 1} sourceUrl={notice.source_url} />
      </div>
    </div>
  );
}

function Decided({ notice, onDecided }: { notice: NoticeReview; onDecided: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function reopen() {
    setBusy(true);
    try {
      await api(`/admin/notices/${notice.id}/verify`, { method: "POST", body: JSON.stringify({ action: "reopen" }) });
      onDecided();
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }
  const state = { active: "Students can see this notice.", rejected: "Rejected.", superseded: "Replaced by a newer version.", pending_verification: "" };
  return (
    <div>
      <h1 className="text-xl font-semibold leading-snug tracking-tight">{notice.title}</h1>
      <p className="mt-2 text-sm text-soft">
        {state[notice.status]} {notice.rejection_reason}
      </p>
      {notice.diff && (
        <section className="mt-6">
          <h2 className="mb-2 font-semibold">What it changed</h2>
          <Changes diff={notice.diff} />
        </section>
      )}
      {notice.status !== "superseded" && (
        <>
          <button
            onClick={() => void reopen()}
            disabled={busy}
            className="press mt-6 rounded-lg border border-line px-4 py-2 text-sm hover:bg-hover disabled:opacity-60"
          >
            {notice.status === "active" ? "Take back and check again" : "Check again"}
          </button>
          {notice.status === "active" && (
            <p className="mt-2 text-sm text-soft">
              Students stop seeing it at once. A version it replaced becomes valid again.
            </p>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-bad">
          {error}
        </p>
      )}
    </div>
  );
}

function Editor({ notice, onDecided }: { notice: NoticeReview; onDecided: () => void }) {
  const [values, setValues] = useState({
    title: notice.title,
    issuing_authority: notice.issuing_authority ?? "",
    reference_number: notice.reference_number ?? "",
    issue_date: notice.issue_date ?? "",
    effective_date: notice.effective_date ?? "",
    expiry_date: notice.expiry_date ?? "",
    venue: notice.venue ?? "",
    plain_summary: notice.plain_summary ?? "",
  });
  const [rows, setRows] = useState<Row[]>(
    notice.actions.map((item) => ({
      key: item.id,
      id: item.id,
      action_description: item.action_description,
      deadline: item.deadline ?? "",
      deadline_time: item.deadline_time?.slice(0, 5) ?? "",
      source: item.source_text,
      confirmed: false,
    })),
  );
  const [scope, setScope] = useState(notice.audience_scope);
  const [departments, setDepartments] = useState(notice.audience_scope.departments.join(", "));
  const [batches, setBatches] = useState(notice.audience_scope.batch_years.join(", "));
  const [replaces, setReplaces] = useState<boolean | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const set = (name: keyof typeof values) => (event: { target: { value: string } }) =>
    setValues((all) => ({ ...all, [name]: event.target.value }));
  const change = (key: string, part: Partial<Row>) =>
    setRows((all) => all.map((row) => (row.key === key ? { ...row, ...part } : row)));
  const open = rows.filter((row) => !row.confirmed).length;

  async function send(body: object) {
    setBusy(true);
    setError("");
    try {
      await api(`/admin/notices/${notice.id}/verify`, { method: "POST", body: JSON.stringify(body) });
      onDecided();
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }

  function approve(event: FormEvent) {
    event.preventDefault();
    if (notice.candidate && replaces === null) {
      return setError("Choose whether this notice replaces the earlier one.");
    }
    const years = batches.split(/[\s,]+/).filter(Boolean).map(Number);
    if (years.some(Number.isNaN)) return setError("Write batches as years of admission, such as 2024, 2025.");
    void send({
      action: "approve",
      supersedes_id: replaces ? notice.candidate?.id : null,
      verified_action_ids: rows.filter((row) => row.id && row.confirmed).map((row) => row.id),
      corrections: {
        ...Object.fromEntries(Object.entries(values).map(([name, value]) => [name, value.trim() || null])),
        audience_scope: { ...scope, departments: departments.split(/[\s,]+/).filter(Boolean), batch_years: years },
        actions: rows.map((row) => ({
          id: row.id,
          action_description: row.action_description.trim(),
          deadline: row.deadline || null,
          deadline_time: (row.deadline && row.deadline_time) || null,
        })),
      },
    });
  }

  const toggle = (list: string[], value: string) =>
    list.includes(value) ? list.filter((item) => item !== value) : [...list, value];

  return (
    <form onSubmit={approve} className="min-w-0">
      <h1 className="text-xl font-semibold tracking-tight">Compare with the original</h1>
      {(notice.scanned || notice.read_by !== "model") && (
        <p className="mt-3 flex gap-2.5 rounded-lg bg-rail px-3 py-2.5 text-sm">
          <Info size={16} className="mt-0.5 shrink-0 text-warn" aria-hidden />
          <span>
            {notice.scanned && "This is a scan, so letters and digits may be misread. "}
            {notice.unreadable_pages.length > 0 && `Page ${notice.unreadable_pages.join(", ")} could not be read. `}
            {notice.read_by !== "model" && "The AI was busy when this arrived, so look for dates that were missed. "}
            {notice.read_by === "rules" && "A short version follows in a few minutes, or write one yourself."}
          </span>
        </p>
      )}

      {notice.candidate && notice.diff && (
        <fieldset className="mt-5 rounded-xl border border-warn/40 bg-warn/8 p-4">
          <legend className="sr-only">Earlier version</legend>
          <p className="font-medium">This looks like a newer version of a live notice</p>
          <p className="mb-3 mt-0.5 text-sm text-soft">
            {notice.candidate.title}
            {notice.candidate.issue_date && `, issued ${longDate(notice.candidate.issue_date)}`}
          </p>
          <Changes diff={notice.diff} />
          <div className="mt-4 space-y-2 text-sm">
            {[
              { value: true, text: "It replaces the earlier notice" },
              { value: false, text: "They are separate notices, and both apply" },
            ].map((choice) => (
              <label key={choice.text} className="flex cursor-pointer items-center gap-2.5">
                <input
                  type="radio"
                  name="replaces"
                  checked={replaces === choice.value}
                  onChange={() => setReplaces(choice.value)}
                  className="size-4 accent-accent"
                />
                {choice.text}
              </label>
            ))}
          </div>
        </fieldset>
      )}

      <div className="mt-5 space-y-4">
        <Field name="Title">
          {(name) => <input id={name} required minLength={5} maxLength={500} value={values.title} onChange={set("title")} className={`${field} h-10`} />}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field name="Issued by">
            {(name) => <input id={name} maxLength={255} value={values.issuing_authority} onChange={set("issuing_authority")} className={`${field} h-10`} />}
          </Field>
          <Field name="Reference">
            {(name) => <input id={name} maxLength={120} value={values.reference_number} onChange={set("reference_number")} className={`${field} h-10`} />}
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field name="Issued on">
            {(name) => <input id={name} type="date" value={values.issue_date} onChange={set("issue_date")} className={`${field} h-10`} />}
          </Field>
          <Field name="In force from">
            {(name) => <input id={name} type="date" value={values.effective_date} onChange={set("effective_date")} className={`${field} h-10`} />}
          </Field>
          <Field name="Over after">
            {(name) => <input id={name} type="date" value={values.expiry_date} onChange={set("expiry_date")} className={`${field} h-10`} />}
          </Field>
        </div>
        <Field name="Venue">
          {(name) => <input id={name} maxLength={255} value={values.venue} onChange={set("venue")} className={`${field} h-10`} />}
        </Field>
        <Field name="Short version for students">
          {(name) => <textarea id={name} rows={4} maxLength={3000} value={values.plain_summary} onChange={set("plain_summary")} className={`${field} py-2 leading-relaxed`} />}
        </Field>
      </div>

      <section className="mt-7">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="font-semibold">Dates and actions</h2>
          {rows.length > 1 && (
            <button
              type="button"
              onClick={() => setRows((all) => all.map((row) => ({ ...row, confirmed: open > 0 })))}
              className="press text-sm text-accent hover:underline"
            >
              {open > 0 ? "I checked all of them" : "Uncheck all"}
            </button>
          )}
        </div>
        <ul className="mt-2 divide-y divide-line">
          {rows.map((row) => (
            <li key={row.key} className="py-3">
              <div className="flex gap-2">
                <input
                  aria-label="What to do"
                  required
                  minLength={3}
                  maxLength={500}
                  value={row.action_description}
                  onChange={(event) => change(row.key, { action_description: event.target.value })}
                  className={`${box} h-9 w-full`}
                />
                <button
                  type="button"
                  aria-label={`Remove: ${row.action_description || "new line"}`}
                  onClick={() => setRows((all) => all.filter((item) => item.key !== row.key))}
                  className="press shrink-0 rounded-lg p-2 text-soft hover:bg-hover hover:text-bad"
                >
                  <Trash2 size={16} />
                </button>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <input
                  type="date"
                  aria-label="Last date"
                  value={row.deadline}
                  onChange={(event) => change(row.key, { deadline: event.target.value, confirmed: row.id ? false : row.confirmed })}
                  className={`${box} h-9`}
                />
                <input
                  type="time"
                  aria-label="Time"
                  value={row.deadline_time}
                  onChange={(event) => change(row.key, { deadline_time: event.target.value, confirmed: row.id ? false : row.confirmed })}
                  className={`${box} h-9`}
                />
                <label className="ml-auto flex cursor-pointer items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={row.confirmed}
                    disabled={!row.id}
                    onChange={(event) => change(row.key, { confirmed: event.target.checked })}
                    className="size-4 accent-accent"
                  />
                  Matches the original
                </label>
              </div>
              {row.source && <p className="mt-1.5 line-clamp-2 text-xs text-soft">Printed: {row.source}</p>}
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() =>
            setRows((all) => [
              ...all,
              { key: crypto.randomUUID(), id: null, action_description: "", deadline: "", deadline_time: "", source: null, confirmed: true },
            ])
          }
          className="press mt-1 flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-accent hover:bg-tint"
        >
          <Plus size={15} /> Add a date
        </button>
      </section>

      <fieldset className="mt-7">
        <legend className="font-semibold">Who sees it</legend>
        <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm">
          {["student", "faculty"].map((role) => (
            <label key={role} className="flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={scope.roles.includes(role)}
                onChange={() => setScope({ ...scope, roles: toggle(scope.roles, role) })}
                className="size-4 accent-accent"
              />
              {role === "student" ? "Students" : "Faculty"}
            </label>
          ))}
        </div>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <Field name="Departments">
            {(name) => (
              <input
                id={name}
                value={notice.department_locked ?? departments}
                disabled={notice.department_locked !== null}
                placeholder="All, or CSE, ECE"
                onChange={(event) => setDepartments(event.target.value)}
                className={`${field} h-10`}
              />
            )}
          </Field>
          <Field name="Batches (year of admission)">
            {(name) => (
              <input id={name} value={batches} placeholder="All, or 2024, 2025" onChange={(event) => setBatches(event.target.value)} className={`${field} h-10`} />
            )}
          </Field>
        </div>
        <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Degrees, none chosen means all">
          {Object.entries(degrees).map(([code, name]) => (
            <button
              key={code}
              type="button"
              aria-pressed={scope.degrees.includes(code)}
              onClick={() => setScope({ ...scope, degrees: toggle(scope.degrees, code) })}
              className="press rounded-full border border-line px-3 py-1 text-sm hover:border-soft aria-pressed:border-accent aria-pressed:bg-tint aria-pressed:text-accent"
            >
              {name}
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-soft">Batches and degrees limit students only. With none chosen, all of them see it.</p>
      </fieldset>

      {error && (
        <p role="alert" className="mt-5 text-sm text-bad">
          {error}
        </p>
      )}
      {rejecting ? (
        <div className="rise mt-6">
          <Field name="Why is it rejected?">
            {(name) => (
              <input id={name} autoFocus maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} className={`${field} h-10`} />
            )}
          </Field>
          <div className="mt-3 flex gap-2 text-sm">
            <button
              type="button"
              disabled={busy || !reason.trim()}
              onClick={() => void send({ action: "reject", rejection_reason: reason })}
              className="press rounded-lg border border-bad px-4 py-2 font-medium text-bad hover:bg-bad/8 disabled:opacity-50"
            >
              Reject notice
            </button>
            <button type="button" onClick={() => setRejecting(false)} className="press rounded-lg px-4 py-2 hover:bg-hover">
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-6 border-t border-line pt-5">
          {open > 0 && (
            <p className="mb-3 text-sm text-warn">
              {open === 1 ? "1 line isn't" : `${open} lines aren't`} checked. Students will see {open === 1 ? "it" : "them"} marked as read automatically.
            </p>
          )}
          <div className="flex gap-2 text-sm">
            <button
              disabled={busy || !scope.roles.length}
              className="press flex items-center gap-2 rounded-lg bg-accent px-4 py-2 font-medium text-on-accent hover:bg-accent-strong disabled:opacity-60"
            >
              {busy && <LoaderCircle size={15} className="animate-spin" />}
              Approve
            </button>
            <button type="button" onClick={() => setRejecting(true)} className="press rounded-lg px-4 py-2 hover:bg-hover">
              Reject
            </button>
          </div>
        </div>
      )}
    </form>
  );
}
