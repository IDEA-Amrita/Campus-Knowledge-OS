"use client";

import { ChevronDown, ExternalLink, LoaderCircle, Search } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { clock, daysUntil, inDays, longDate } from "@/lib/dates";
import type { CampusEvent, EventDetail, EventKind, EventList } from "@/types/api";

const names: Record<EventKind, [string, string]> = {
  hackathon: ["Hackathon", "Hackathons"],
  workshop: ["Workshop", "Workshops"],
  talk: ["Talk", "Talks"],
  competition: ["Competition", "Competitions"],
  placement: ["Placement", "Placement"],
  fest: ["Fest", "Fests"],
  course: ["Course", "Courses"],
  announcement: ["Announcement", "Announcements"],
  other: ["Event", "Other"],
};

function when(event: CampusEvent) {
  if (!event.starts_on) {
    const mail = `The mail of ${longDate(event.received_at.slice(0, 10))}`;
    return event.when_text ? `${mail} says “${event.when_text}”` : event.register_by ? "" : `${mail} gives no date`;
  }
  const until = event.ends_on ? ` to ${longDate(event.ends_on)}` : "";
  return [longDate(event.starts_on) + until, clock(event.starts_at)].filter(Boolean).join(", ");
}

/** The day that counts next: the last one to register, then the event itself. */
function Next({ event }: { event: CampusEvent }) {
  if (event.register_by) {
    const left = daysUntil(event.register_by);
    if (left >= 0) {
      return (
        <p className="mt-1.5 text-sm">
          <span className={`font-medium ${left <= 2 ? "text-warn" : "text-accent"}`}>
            {left === 0 ? "Last day to register" : `Register ${left === 1 ? "by tomorrow" : `within ${left} days`}`}
          </span>
          <span className="text-soft"> ({longDate(event.register_by)})</span>
        </p>
      );
    }
    return <p className="mt-1.5 text-sm text-soft">Registration closed on {longDate(event.register_by)}</p>;
  }
  if (!event.starts_on) return null;
  const left = daysUntil(event.starts_on);
  return left >= 0 ? <p className="mt-1.5 text-sm font-medium text-accent">{inDays(event.starts_on)}</p> : null;
}

function Row({ event, start, canHide, onHidden }: { event: CampusEvent; start: boolean; canHide: boolean; onHidden: () => void }) {
  const [open, setOpen] = useState(start);
  const [detail, setDetail] = useState<EventDetail | null>(null);
  const [error, setError] = useState("");
  const row = useRef<HTMLLIElement>(null);

  useEffect(() => {
    if (start) row.current?.scrollIntoView({ block: "center" });
  }, [start]);

  useEffect(() => {
    if (!open || detail) return;
    const loading = new AbortController();
    api<EventDetail>(`/events/${event.id}`, { signal: loading.signal })
      .then(setDetail)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [open, detail, event.id]);

  async function hide() {
    if (!window.confirm(`Take “${event.title}” off the page for everyone?`)) return;
    try {
      await api(`/events/${event.id}`, { method: "DELETE" });
      onHidden();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const facts = [
    ["Who can take part", event.eligibility],
    ["Organised by", event.organiser],
  ].filter(([, value]) => value);
  return (
    <li ref={row} className="py-4">
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <p className="text-xs text-soft">{names[event.kind][0]}</p>
          <h2 className="mt-0.5 font-medium leading-snug [overflow-wrap:anywhere]">{event.title}</h2>
          <p className="mt-1 text-sm text-soft">{[when(event), event.venue].filter(Boolean).join(" · ")}</p>
          <Next event={event} />
        </div>
        {event.link && (
          <a
            href={event.link}
            target="_blank"
            rel="noopener noreferrer"
            title={new URL(event.link).hostname}
            className="press flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-accent hover:text-accent"
          >
            Open link <ExternalLink size={14} aria-hidden />
          </a>
        )}
      </div>
      {event.summary && <p className="mt-2 text-[15px] leading-relaxed">{event.summary}</p>}
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="press mt-2 flex items-center gap-1 text-sm text-soft hover:text-ink"
      >
        {open ? "Less" : "Details and mail"}
        <ChevronDown size={15} className={`transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
      {open && (
        <div className="rise mt-3 rounded-xl bg-rail p-4 text-sm">
          {facts.length > 0 && (
            <dl className="mb-3 grid gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
              {facts.map(([name, value]) => (
                <div key={name} className="contents">
                  <dt className="text-soft">{name}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          )}
          {detail ? (
            <>
              <p className="font-medium">{detail.subject}</p>
              <p className="mt-0.5 text-soft">Mail of {longDate(detail.received_at.slice(0, 10))}, without names and phone numbers</p>
              <p className="mt-2 max-h-80 overflow-y-auto whitespace-pre-wrap leading-relaxed [overflow-wrap:anywhere]">{detail.original}</p>
            </>
          ) : (
            !error && <LoaderCircle size={18} className="animate-spin text-soft" aria-label="Loading the mail" />
          )}
          {canHide && (
            <button type="button" onClick={() => void hide()} className="press mt-3 text-bad hover:underline">
              Take off the page
            </button>
          )}
        </div>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-bad">
          {error}
        </p>
      )}
    </li>
  );
}

export function Events() {
  const { user } = useAuth();
  const wanted = useSearchParams().get("open");
  const [search, setSearch] = useState("");
  const term = useDeferredValue(search.trim());
  const [kind, setKind] = useState<EventKind | "">("");
  const [past, setPast] = useState(false);
  const [version, setVersion] = useState(0);
  const [data, setData] = useState<EventList | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const loading = new AbortController();
    const query = new URLSearchParams({ q: term, limit: "100", past: String(past), ...(kind && { kind }) });
    api<EventList>(`/events?${query}`, { signal: loading.signal })
      .then((page) => {
        setData(page);
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [term, kind, past, version]);

  const chip = (chosen: boolean) =>
    `press rounded-full border px-3 py-1 text-sm ${chosen ? "border-accent bg-tint text-accent" : "border-line hover:border-soft"}`;
  return (
    <div className="mx-auto max-w-3xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">Events</h1>
      <p className="mt-1 text-[15px] text-soft">
        Hackathons, workshops and more, read automatically from college mails. Check the mail before you register.
      </p>
      <label className="relative mt-6 block">
        <Search size={16} className="absolute left-3 top-3 text-soft" aria-hidden />
        <input
          type="search"
          aria-label="Find an event"
          placeholder="Find an event"
          value={search}
          maxLength={100}
          onChange={(event) => setSearch(event.target.value)}
          className="h-10 w-full rounded-lg border border-line bg-raised pl-9 pr-3 text-sm hover:border-soft focus:border-accent focus:outline-none"
        />
      </label>
      <div className="mt-3 flex flex-wrap gap-2">
        {data && data.kinds.length > 1 && (
          <>
            <button type="button" aria-pressed={!kind} onClick={() => setKind("")} className={chip(!kind)}>
              All
            </button>
            {data.kinds.map((name) => (
              <button key={name} type="button" aria-pressed={kind === name} onClick={() => setKind(name)} className={chip(kind === name)}>
                {names[name][1]}
              </button>
            ))}
          </>
        )}
        <button
          type="button"
          aria-pressed={past}
          onClick={() => {
            setPast(!past);
            setKind("");
          }}
          className={`${chip(past)} ml-auto`}
        >
          Past events
        </button>
      </div>
      {error ? (
        <p role="alert" className="mt-8 text-bad">
          {error}
        </p>
      ) : !data ? (
        <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
      ) : data.items.length === 0 ? (
        <p className="mt-8 text-soft">
          {term ? `No event matches “${term}”.` : past ? "No past events yet." : "No events yet. They appear here by themselves when a mail about one arrives."}
        </p>
      ) : (
        <ul className="rise mt-4 divide-y divide-line">
          {data.items.map((event) => (
            <Row
              key={event.id}
              event={event}
              start={event.id === wanted}
              canHide={user?.role === "platform_admin"}
              onHidden={() => setVersion((count) => count + 1)}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
