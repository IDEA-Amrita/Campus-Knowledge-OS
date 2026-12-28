"use client";

import { LoaderCircle, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Compose, EditUpdate } from "@/components/classes/Compose";
import { className } from "@/components/classes/fields";
import { Representatives } from "@/components/classes/Representatives";
import { SectionChoice } from "@/components/classes/SectionChoice";
import { Topics } from "@/components/classes/Topics";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { inDays, longDate } from "@/lib/dates";
import type { ClassOption, ClassUpdate, PostingChoices } from "@/types/api";

interface Listed {
  items: ClassUpdate[];
  needs_section: boolean;
}

function Row({ item, classes, own, past, onChanged }: { item: ClassUpdate; classes: ClassOption[]; own: boolean; past: boolean; onChanged: () => void }) {
  const [editing, setEditing] = useState(false);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");

  async function takeBack() {
    if (!asking) return setAsking(true);
    try {
      await api(`/classes/updates/${item.id}`, { method: "DELETE" });
      onChanged();
    } catch (problem) {
      setAsking(false);
      setError((problem as Error).message);
    }
  }

  if (editing) {
    return (
      <li className="py-4">
        <EditUpdate
          item={item}
          classes={classes}
          onCancel={() => setEditing(false)}
          onDone={() => {
            setEditing(false);
            onChanged();
          }}
        />
      </li>
    );
  }
  const place = [item.due_time?.slice(0, 5), item.venue].filter(Boolean).join(", ");
  return (
    <li className="py-4">
      <h3 className="font-medium leading-snug">{item.course_name ? `${item.course_name}: ${item.title}` : item.title}</h3>
      <p className="mt-1 text-sm">
        {!past && <span className="font-medium text-accent">{inDays(item.due_date)}</span>}
        <span className="text-soft">
          {past ? longDate(item.due_date) : ` (${longDate(item.due_date)})`}
          {place && `, ${place}`}
        </span>
      </p>
      {own && !past && item.study.length > 0 ? <Topics item={item} /> : item.topics && <p className="mt-1.5 text-sm">Topics: {item.topics}</p>}
      {item.details && <p className="mt-1.5 text-sm">{item.details}</p>}
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 text-sm text-soft">
        <span>
          {item.private ? "Added by you. Only you see it." : `${own ? "" : `${className(item)}. `}Posted by ${item.posted_name}`}
        </span>
        {item.can_edit && !past && (
          <>
            <button onClick={() => setEditing(true)} className="press rounded px-1 py-0.5 text-accent hover:underline">
              Change
            </button>
            <button onClick={() => void takeBack()} className={`press rounded px-1 py-0.5 hover:underline ${asking ? "font-medium text-bad" : ""}`}>
              {item.private ? (asking ? "Remove it?" : "Remove") : asking ? "Take it back for everyone?" : "Take back"}
            </button>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-1 text-sm text-bad">
          {error}
        </p>
      )}
    </li>
  );
}

export function ClassUpdates() {
  const { user } = useAuth();
  const [choices, setChoices] = useState<PostingChoices | null>(null);
  const [past, setPast] = useState(false);
  const [listed, setListed] = useState<{ past: boolean; data: Listed } | null>(null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  const reload = () => setTurn((count) => count + 1);
  const student = user?.role === "student";

  useEffect(() => {
    const loading = new AbortController();
    api<PostingChoices>("/classes/choices", { signal: loading.signal })
      .then(setChoices)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, []);

  useEffect(() => {
    const loading = new AbortController();
    api<Listed>(`/classes/updates?past=${past}`, { signal: loading.signal })
      .then((data) => {
        setListed({ past, data });
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [past, turn]);

  const data = listed?.past === past ? listed.data : null;
  return (
    <div className="mx-auto max-w-3xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">Class updates</h1>
      <p className="mt-1 text-[15px] text-soft">
        {student ? "Evaluations, assignments and changes, posted by your teachers and class representative." : "What you post here reaches the class at once. Students can ask the assistant about it."}
      </p>
      {student && (
        <div className={`mt-5 flex flex-wrap items-center gap-3 text-sm ${user.section ? "" : "rounded-xl border border-warn/40 bg-warn/8 p-4"}`}>
          <span>{user.section ? "Your section" : "Which section are you in? You see its updates once you choose."}</span>
          <SectionChoice onSaved={reload} />
        </div>
      )}
      {choices?.can_post && <Compose classes={choices.classes} onPosted={reload} />}
      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <div role="group" aria-label="Which updates" className="flex rounded-lg bg-rail p-1 text-sm">
          {[false, true].map((value) => (
            <button key={String(value)} aria-pressed={past === value} onClick={() => setPast(value)} className={`press rounded-md px-3 py-1 ${past === value ? "bg-raised font-medium shadow-sm" : "text-soft"}`}>
              {value ? "Past" : "Coming up"}
            </button>
          ))}
        </div>
        {student && !past && data && data.items.length > 0 && (
          <Link href="/study" className="press flex items-center gap-2 rounded-lg px-2 py-1 text-sm text-accent hover:bg-tint">
            <Sparkles size={15} aria-hidden /> Plan and study
          </Link>
        )}
      </div>
      {error ? (
        <p role="alert" className="mt-6 text-bad">
          {error}
        </p>
      ) : !data ? (
        <LoaderCircle className="mt-8 animate-spin text-soft" aria-label="Loading" />
      ) : data.items.length === 0 ? (
        <p className="mt-6 text-soft">{past ? "Nothing here yet." : "Nothing is coming up."}</p>
      ) : (
        <ul className="rise mt-2 divide-y divide-line">
          {data.items.map((item) => (
            <Row key={item.id} item={item} classes={choices?.classes ?? []} own={student} past={past} onChanged={reload} />
          ))}
        </ul>
      )}
      {choices?.can_appoint && <Representatives />}
    </div>
  );
}
