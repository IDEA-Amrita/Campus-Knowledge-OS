"use client";

import { LoaderCircle, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { when } from "@/components/admin/DataPage";
import { api } from "@/lib/api";
import type { SyncReport } from "@/types/api";

function counts(report: SyncReport) {
  const parts = [
    report.added && `${report.added} new`,
    report.changed && `${report.changed} changed`,
    report.removed && `${report.removed} taken down`,
    report.papers && `${report.papers} question papers`,
  ].filter(Boolean);
  return parts.length ? parts.join(", ") : "nothing new";
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <details className="mt-2">
      <summary className="cursor-pointer text-soft hover:text-ink">
        {title} ({items.length})
      </summary>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-soft">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </details>
  );
}

/** When the campus intranet was last read, what came of it, and a button to read it now. */
export function IntranetCheck({ onFinished }: { onFinished: () => void }) {
  const [report, setReport] = useState<SyncReport | null>(null);
  const [asked, setAsked] = useState<string | null | undefined>(undefined);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  const finished = useRef<string | null | undefined>(undefined);

  // "asked" holds the start of the check before, so the wait ends when a newer one shows up.
  const waiting = asked !== undefined && report?.started === asked;
  const busy = waiting || report?.state === "running";

  useEffect(() => {
    const request = new AbortController();
    api<SyncReport>("/admin/sync", { signal: request.signal })
      .then((latest) => {
        setReport(latest);
        setError("");
        if (finished.current !== undefined && latest.finished && latest.finished !== finished.current) onFinished();
        finished.current = latest.finished;
      })
      .catch((problem: Error) => !request.signal.aborted && setError(problem.message));
    return () => request.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turn]);

  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => document.hidden || setTurn((count) => count + 1), 5000);
    return () => clearInterval(timer);
  }, [busy]);

  async function check() {
    try {
      const latest = await api<SyncReport>("/admin/sync", { method: "POST" });
      setAsked(latest.started);
      setReport(latest);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  if (!report) return error ? <p className="mt-6 text-sm text-bad">{error}</p> : null;
  return (
    <section aria-label="Campus intranet" className="mt-6 rounded-xl border border-line p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold">Campus intranet</h2>
          <p className="mt-0.5 text-soft" role="status">
            {busy ? (
              waiting ? "Starting" : report.checked ? `Checking now: ${report.checked} read, ${counts(report)}` : "Looking through the pages. This takes about 10 minutes."
            ) : report.state === "never" ? (
              "Not checked yet."
            ) : report.state === "failed" ? (
              <span className="text-bad">{report.problem}</span>
            ) : (
              <>
                Checked {report.finished && when(report.finished)}: {counts(report)}.
              </>
            )}{" "}
            {!busy && (report.every_hours ? `Checked every ${report.every_hours} hours.` : "Regular checks are off.")}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void check()}
          disabled={busy}
          className="press flex items-center gap-2 rounded-lg border border-line px-3 py-1.5 hover:bg-hover disabled:opacity-60"
        >
          {busy ? <LoaderCircle size={15} className="animate-spin" /> : <RefreshCw size={15} />}
          Check now
        </button>
      </div>
      <List title="Need a person" items={report.waiting} />
      <List title="Couldn't be read" items={report.failed} />
      {error && (
        <p role="alert" className="mt-2 text-bad">
          {error}
        </p>
      )}
    </section>
  );
}
