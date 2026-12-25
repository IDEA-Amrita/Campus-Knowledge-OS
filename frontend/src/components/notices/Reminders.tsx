"use client";

import { BellRing, Check, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { longDate } from "@/lib/dates";
import { announceCounts } from "@/lib/useCounts";
import type { Reminder } from "@/types/api";

/** The reader's own reminders. Hidden while there are none. */
export function Reminders() {
  const [items, setItems] = useState<Reminder[]>([]);
  const [error, setError] = useState("");

  const load = useCallback((signal?: AbortSignal) => {
    api<{ items: Reminder[] }>("/notices/reminders/me", { signal })
      .then((result) => setItems(result.items))
      .catch((problem: Error) => !signal?.aborted && setError(problem.message));
  }, []);
  useEffect(() => {
    const loading = new AbortController();
    load(loading.signal);
    return () => loading.abort();
  }, [load]);

  async function finish(id: string, status: "completed" | "dismissed") {
    setError("");
    try {
      await api(`/notices/reminders/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
      setItems((all) => all.filter((item) => item.id !== id));
      announceCounts();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  if (!items.length && !error) return null;
  return (
    <section aria-labelledby="reminders" className="rise mt-7 rounded-xl bg-rail px-4 py-3.5">
      <h2 id="reminders" className="flex items-center gap-2 text-sm font-medium">
        <BellRing size={16} className="text-accent" aria-hidden /> Your reminders
      </h2>
      {error && (
        <p role="alert" className="mt-2 text-sm text-bad">
          {error}
        </p>
      )}
      <ul className="mt-1 divide-y divide-line">
        {items.map((item) => (
          <li key={item.id} className="flex items-start gap-3 py-2.5 text-sm">
            <div className="min-w-0 flex-1">
              <Link href={`/notices/${item.replaced_by?.id ?? item.notice_id}`} className="hover:underline">
                {item.title}
              </Link>
              {item.notice_changed ? (
                <p className="mt-0.5 text-warn">
                  {item.replaced_by
                    ? "This notice was replaced, so the date may have changed. Open the new one."
                    : "This notice was withdrawn."}
                </p>
              ) : (
                <p className={`mt-0.5 ${item.due ? "text-accent" : "text-soft"}`}>
                  {item.due
                    ? "Due now"
                    : new Date(item.remind_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}
                  {item.deadline && `, last date ${longDate(item.deadline)}`}
                </p>
              )}
            </div>
            <button
              onClick={() => void finish(item.id, "completed")}
              aria-label={`Mark as done: ${item.title}`}
              title="Done"
              className="press rounded-lg p-1.5 text-soft hover:bg-hover hover:text-good"
            >
              <Check size={16} />
            </button>
            <button
              onClick={() => void finish(item.id, "dismissed")}
              aria-label={`Remove reminder: ${item.title}`}
              title="Remove"
              className="press rounded-lg p-1.5 text-soft hover:bg-hover hover:text-ink"
            >
              <X size={16} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
