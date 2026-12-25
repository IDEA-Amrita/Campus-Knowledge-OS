"use client";

import { ChevronRight, LoaderCircle, Search } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useEffect, useState } from "react";
import { Reminders } from "@/components/notices/Reminders";
import { api } from "@/lib/api";
import { deadline, inDays, longDate } from "@/lib/dates";
import type { NoticeItem, Page } from "@/types/api";

const SIZE = 30;

function Row({ notice }: { notice: NoticeItem }) {
  const next = notice.next_action;
  return (
    <li>
      <Link
        href={`/notices/${notice.id}`}
        className="press group -mx-3 flex items-center gap-4 rounded-xl px-3 py-3.5 hover:bg-rail"
      >
        <div className="min-w-0 flex-1">
          <h3 className="font-medium leading-snug">
            {notice.title}
            {notice.updates_earlier && (
              <span className="ml-2 rounded-full bg-tint px-2 py-0.5 align-[1px] text-xs text-accent">Updated</span>
            )}
          </h3>
          <p className="mt-1 text-sm text-soft">
            {[notice.issue_date && longDate(notice.issue_date), notice.issuing_authority].filter(Boolean).join(", ")}
          </p>
          {next?.deadline && (
            <p className="mt-1.5 text-sm">
              <span className={next.deadline_verified ? "font-medium text-accent" : "text-warn"}>
                {inDays(next.deadline)}
              </span>
              <span className="text-soft">
                {" "}
                ({deadline(next.deadline, next.deadline_time)}
                {!next.deadline_verified && ", not confirmed"})
              </span>{" "}
              {next.action_description}
            </p>
          )}
        </div>
        <ChevronRight size={17} className="shrink-0 text-soft transition-transform group-hover:translate-x-0.5" aria-hidden />
      </Link>
    </li>
  );
}

export function Feed() {
  const [search, setSearch] = useState("");
  const term = useDeferredValue(search.trim());
  const [limit, setLimit] = useState(SIZE);
  const [data, setData] = useState<Page<NoticeItem> | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const loading = new AbortController();
    api<Page<NoticeItem>>(`/notices?${new URLSearchParams({ q: term, limit: String(limit) })}`, {
      signal: loading.signal,
    })
      .then((page) => {
        setData(page);
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [term, limit]);

  const groups = [
    { name: "Current", items: data?.items.filter((item) => !item.closed) ?? [] },
    { name: "Past", items: data?.items.filter((item) => item.closed) ?? [] },
  ].filter((group) => group.items.length);

  return (
    <div className="mx-auto max-w-3xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">Notices</h1>
      <p className="mt-1 text-[15px] text-soft">Official circulars for you, checked by the administration.</p>
      <Reminders />
      <label className="relative mt-6 block">
        <Search size={16} className="absolute left-3 top-3 text-soft" aria-hidden />
        <input
          type="search"
          aria-label="Find a notice"
          placeholder="Find a notice"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          className="h-10 w-full rounded-lg border border-line bg-raised pl-9 pr-3 text-sm hover:border-soft focus:border-accent focus:outline-none"
        />
      </label>
      {error ? (
        <p role="alert" className="mt-8 text-bad">
          {error}
        </p>
      ) : !data ? (
        <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
      ) : groups.length === 0 ? (
        <p className="mt-8 text-soft">
          {term ? `No notice matches “${term}”.` : "No notices for you yet. They appear here once they are approved."}
        </p>
      ) : (
        groups.map((group) => (
          <section key={group.name} className="rise mt-8">
            <h2 className="mb-1 text-sm font-medium text-soft">{group.name}</h2>
            <ul className="divide-y divide-line">
              {group.items.map((notice) => (
                <Row key={notice.id} notice={notice} />
              ))}
            </ul>
          </section>
        ))
      )}
      {data && data.total > data.items.length && limit < 90 && (
        <button
          onClick={() => setLimit(limit + SIZE)}
          className="press mt-6 rounded-lg border border-line px-4 py-2 text-sm hover:bg-hover"
        >
          Show more
        </button>
      )}
    </div>
  );
}
