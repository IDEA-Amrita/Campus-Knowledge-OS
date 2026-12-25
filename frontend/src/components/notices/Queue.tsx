"use client";

import { ArrowLeft, LoaderCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Review } from "@/components/notices/Review";
import { api } from "@/lib/api";
import { longDate } from "@/lib/dates";
import { announceCounts } from "@/lib/useCounts";
import type { NoticeStatus, Page, PendingNotice } from "@/types/api";

const views: { status: NoticeStatus; name: string; empty: string }[] = [
  { status: "pending_verification", name: "To check", empty: "Nothing is waiting. New notices appear here once they are read." },
  { status: "active", name: "Live", empty: "No notice is live yet." },
  { status: "superseded", name: "Replaced", empty: "No notice was replaced yet." },
  { status: "rejected", name: "Rejected", empty: "No notice was rejected." },
];

export function Queue() {
  const [view, setView] = useState(views[0]!);
  const [version, setVersion] = useState(0);
  const [data, setData] = useState<Page<PendingNotice> | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    const loading = new AbortController();
    const load = () =>
      api<Page<PendingNotice>>(`/admin/notices/pending?status=${view.status}&limit=100`, { signal: loading.signal })
        .then((page) => {
          setData(page);
          setError("");
        })
        .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    void load();
    // A file dropped into the inbox shows up without a reload.
    const timer = setInterval(() => document.hidden || void load(), 8000);
    return () => {
      loading.abort();
      clearInterval(timer);
    };
  }, [view, version]);

  const close = useCallback(() => setOpen(null), []);
  const decided = useCallback(() => {
    setOpen(null);
    setVersion((count) => count + 1);
    announceCounts();
  }, []);

  if (open) {
    return (
      <div className="mx-auto max-w-7xl px-4 py-8 md:px-8">
        <button onClick={close} className="press inline-flex items-center gap-1.5 text-sm text-soft hover:text-ink">
          <ArrowLeft size={15} /> All notices
        </button>
        <Review key={open} id={open} onDecided={decided} />
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-3xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">Check notices</h1>
      <p className="mt-1 text-[15px] text-soft">Students see a notice only after you compare it with the original and approve it.</p>
      <div role="group" aria-label="Show" className="mt-6 flex w-fit max-w-full overflow-x-auto rounded-lg border border-line p-0.5">
        {views.map((item) => (
          <button
            key={item.status}
            aria-pressed={view === item}
            onClick={() => {
              setData(null);
              setView(item);
            }}
            className="press whitespace-nowrap rounded-md px-3 py-1.5 text-sm text-soft hover:text-ink aria-pressed:bg-tint aria-pressed:font-medium aria-pressed:text-accent"
          >
            {item.name}
          </button>
        ))}
      </div>
      {error ? (
        <p role="alert" className="mt-8 text-bad">
          {error}
        </p>
      ) : !data ? (
        <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
      ) : data.total === 0 ? (
        <p className="mt-8 text-soft">{view.empty}</p>
      ) : (
        <ul className="rise mt-4 divide-y divide-line">
          {data.items.map((notice) => (
            <li key={notice.id}>
              <button
                onClick={() => setOpen(notice.id)}
                className="press -mx-3 block w-[calc(100%+1.5rem)] rounded-xl px-3 py-3.5 text-left hover:bg-rail"
              >
                <span className="font-medium leading-snug">{notice.title}</span>
                {notice.has_revision_candidate && notice.status === "pending_verification" && (
                  <span className="ml-2 rounded-full bg-warn/12 px-2 py-0.5 text-xs text-warn">May replace an earlier one</span>
                )}
                <span className="mt-1 block text-sm text-soft">
                  {[notice.issue_date ? `Issued ${longDate(notice.issue_date)}` : "No issue date found", notice.issuing_authority]
                    .filter(Boolean)
                    .join(", ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
