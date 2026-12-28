"use client";

import { Lock } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { clock, daysUntil, inDays, longDate } from "@/lib/dates";
import type { StudyTask } from "@/types/api";

interface Props {
  tasks: StudyTask[];
  only: string | null;
  onOnly: (key: string | null) => void;
  onChanged: () => void;
}

const SHOWN = 4;

/** What is ahead, the next one first. Choosing one narrows the plan to it. */
export function Tests({ tasks, only, onOnly, onChanged }: Props) {
  const [all, setAll] = useState(false);
  const chosen = tasks.find((task) => task.key === only);
  return (
    <section aria-label="Coming up" className="mt-7">
      <h2 className="text-sm font-medium text-soft">Coming up</h2>
      <ul className="mt-2 grid gap-2 sm:grid-cols-2">
        {(all ? tasks : tasks.slice(0, SHOWN)).map((task) => {
          const done = task.parts.filter((part) => part.done).length;
          const active = task.key === only;
          return (
            <li key={task.key}>
              <button
                aria-pressed={active}
                onClick={() => onOnly(active ? null : task.key)}
                className={`press flex h-full w-full flex-col rounded-xl border p-3.5 text-left ${active ? "border-accent bg-tint" : "border-line hover:border-soft"}`}
              >
                <span className={`text-[13px] font-medium ${daysUntil(task.due) <= 2 ? "text-accent" : "text-soft"}`}>{inDays(task.due)}</span>
                <span className="mt-0.5 text-[15px] font-medium leading-snug">{task.subject}</span>
                <span className="mt-0.5 flex items-center gap-1.5 text-sm text-soft">
                  {task.private && <Lock size={12} aria-label="Only you see this" />}
                  {task.kind === "exam" ? "Exam" : task.title}
                </span>
                <span className="mt-auto flex items-center gap-2.5 pt-3 text-xs text-soft">
                  <span className="h-1 flex-1 overflow-hidden rounded-full bg-hover">
                    <span className="block h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${(100 * done) / task.parts.length}%` }} />
                  </span>
                  {done} of {task.parts.length}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {tasks.length > SHOWN && (
        <button onClick={() => setAll(!all)} aria-expanded={all} className="press -ml-1.5 mt-2 rounded-lg px-1.5 py-1 text-sm text-accent hover:underline">
          {all ? "Show fewer" : `Show ${tasks.length - SHOWN} more`}
        </button>
      )}
      {chosen && <Details key={chosen.key} task={chosen} onChanged={onChanged} onClose={() => onOnly(null)} />}
    </section>
  );
}

function Details({ task, onChanged, onClose }: { task: StudyTask; onChanged: () => void; onClose: () => void }) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    if (!asking) return setAsking(true);
    try {
      await api(`/classes/updates/${task.update_id}`, { method: "DELETE" });
      onClose();
      onChanged();
    } catch (problem) {
      setAsking(false);
      setError((problem as Error).message);
    }
  }

  return (
    <div className="rise mt-3 text-sm leading-relaxed text-soft">
      <p>
        <span className="text-ink">{[longDate(task.due), clock(task.at), task.venue].filter(Boolean).join(", ")}</span>
        {task.private ? ". Added by you, only you see it." : task.kind === "exam" ? `. From ${task.posted_by}.` : `. Posted by ${task.posted_by}.`}
      </p>
      {task.details && <p>{task.details}</p>}
      {task.unsaid && <p>No topics were posted, so the plan covers the whole syllabus. Ask your teacher which part counts.</p>}
      {task.private && (
        <button onClick={() => void remove()} className={`press -ml-1 rounded px-1 hover:underline ${asking ? "font-medium text-bad" : "text-accent"}`}>
          {asking ? "Remove it from your plan?" : "Remove"}
        </button>
      )}
      {error && (
        <p role="alert" className="text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
