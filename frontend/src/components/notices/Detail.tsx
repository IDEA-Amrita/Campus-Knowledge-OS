"use client";

import { ArrowLeft, ArrowRight, LoaderCircle, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Original } from "@/components/notices/Original";
import { RemindMe } from "@/components/notices/RemindMe";
import { api } from "@/lib/api";
import { deadline, inDays, longDate } from "@/lib/dates";
import type { NoticeAction, NoticeDetail } from "@/types/api";

function Actions({ notice }: { notice: NoticeDetail }) {
  const [all, setAll] = useState(false);
  const yours = notice.actions.some((item) => item.for_you);
  // With a line about the reader's own batch, the lines about other groups only distract.
  const shown = notice.actions.filter((item) => all || !yours || item.for_you !== false);
  const hidden = notice.actions.length - shown.length;
  if (!notice.actions.length) return null;
  return (
    <section className="mt-8">
      <h2 className="font-semibold">Dates</h2>
      <ul className="mt-1 divide-y divide-line">
        {shown.map((item) => (
          <ActionRow key={item.id} noticeId={notice.id} item={item} />
        ))}
      </ul>
      {(hidden > 0 || all) && (
        <button onClick={() => setAll(!all)} className="press mt-2 text-sm text-accent hover:underline">
          {all ? "Show only mine" : `Show ${hidden} for other groups`}
        </button>
      )}
    </section>
  );
}

function ActionRow({ noticeId, item }: { noticeId: string; item: NoticeAction }) {
  const open = item.deadline && inDays(item.deadline) !== "Closed";
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
      <div className="min-w-52 flex-1">
        <p className="text-[15px]">
          {item.action_description}
          {item.for_you && (
            <span className="ml-2 rounded-full bg-tint px-2 py-0.5 align-[1px] text-xs text-accent">Your batch</span>
          )}
        </p>
        {item.deadline && (
          <p className="mt-0.5 text-sm">
            <span className={open ? "font-medium" : "text-soft"}>{deadline(item.deadline, item.deadline_time)}</span>
            <span className="text-soft"> ({inDays(item.deadline).toLowerCase()}) </span>
            <span className={item.deadline_verified ? "text-good" : "text-warn"}>
              {item.deadline_verified ? "Confirmed" : "Not confirmed, check the original"}
            </span>
          </p>
        )}
      </div>
      <RemindMe noticeId={noticeId} action={item} />
    </li>
  );
}

function Summary({ notice }: { notice: NoticeDetail }) {
  const [tamil, setTamil] = useState(false);
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState("");

  async function show(wanted: boolean) {
    setTamil(wanted);
    if (!wanted || text) return;
    setError("");
    try {
      setText((await api<NoticeDetail>(`/notices/${notice.id}?lang=ta`)).tamil_summary);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <section className="mt-7">
      <div className="flex items-center justify-between gap-4">
        <h2 className="font-semibold">In short</h2>
        <div role="group" aria-label="Language" className="flex rounded-lg border border-line p-0.5 text-sm">
          {[false, true].map((choice) => (
            <button
              key={String(choice)}
              aria-pressed={tamil === choice}
              onClick={() => void show(choice)}
              lang={choice ? "ta" : "en"}
              className="press rounded-md px-3 py-1 text-soft hover:text-ink aria-pressed:bg-tint aria-pressed:font-medium aria-pressed:text-accent"
            >
              {choice ? "தமிழ்" : "English"}
            </button>
          ))}
        </div>
      </div>
      {!tamil ? (
        <p className="mt-2 text-[15.5px] leading-relaxed">
          {notice.plain_summary ?? <span className="text-soft">No short version was written. Read the original.</span>}
        </p>
      ) : error ? (
        <p role="alert" className="mt-2 text-sm text-bad">
          {error}
        </p>
      ) : text ? (
        <div className="rise mt-2">
          <p lang="ta" className="whitespace-pre-line text-[15.5px] leading-loose">
            {text}
          </p>
          <p className="mt-2 text-sm text-soft">
            AI-translated explanation. Refer to the official original notice for authoritative terms.
          </p>
        </div>
      ) : (
        <p className="working mt-2 w-fit text-[15px]">Writing it in Tamil</p>
      )}
    </section>
  );
}

export function Detail({ id }: { id: string }) {
  const [notice, setNotice] = useState<NoticeDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const loading = new AbortController();
    api<NoticeDetail>(`/notices/${id}`, { signal: loading.signal })
      .then(setNotice)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [id]);

  const facts = notice
    ? ([
        ["Issued", notice.issue_date && longDate(notice.issue_date)],
        ["By", notice.issuing_authority],
        ["Reference", notice.reference_number],
        ["In force from", notice.effective_date && longDate(notice.effective_date)],
        ["Venue", notice.venue],
      ].filter(([, value]) => value) as [string, string][])
    : [];

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 md:px-8">
      <Link href="/notices" className="press inline-flex items-center gap-1.5 text-sm text-soft hover:text-ink">
        <ArrowLeft size={15} /> Notices
      </Link>
      {error ? (
        <p role="alert" className="mt-6 text-bad">
          {error}
        </p>
      ) : !notice ? (
        <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
      ) : (
        <div className={`rise mt-4 grid gap-10 ${notice.page_count ? "lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]" : ""}`}>
          <article className="min-w-0">
            <h1 className="text-2xl font-semibold leading-tight tracking-tight">{notice.title}</h1>
            {notice.status === "superseded" && (
              <div className="mt-5 flex gap-3 rounded-xl border border-warn/40 bg-warn/8 px-4 py-3">
                <TriangleAlert size={18} className="mt-0.5 shrink-0 text-warn" aria-hidden />
                <div>
                  <p>This notice was replaced by a newer version. Don&apos;t rely on its dates.</p>
                  {notice.replaced_by && (
                    <Link
                      href={`/notices/${notice.replaced_by.id}`}
                      className="mt-1.5 inline-flex items-center gap-1.5 font-medium text-accent hover:underline"
                    >
                      Open the newer version <ArrowRight size={15} />
                    </Link>
                  )}
                </div>
              </div>
            )}
            <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-1.5 text-sm">
              {facts.map(([name, value]) => (
                <div key={name} className="contents">
                  <dt className="text-soft">{name}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            {notice.replaces && (
              <p className="mt-3 text-sm text-soft">Replaces an earlier version: {notice.replaces.title}</p>
            )}
            {notice.status === "active" && <Summary notice={notice} />}
            <Actions notice={notice} />
          </article>
          {notice.page_count && (
            <Original documentId={notice.document_id} pages={notice.page_count} sourceUrl={notice.source_url} />
          )}
        </div>
      )}
    </div>
  );
}
