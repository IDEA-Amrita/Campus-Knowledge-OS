"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import type { ClassUpdate } from "@/types/api";

/** The topics of one evaluation with a tick for each. The next study plan leaves the ticked ones out. */
export function Topics({ item }: { item: ClassUpdate }) {
  const [topics, setTopics] = useState(item.study);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const done = topics.filter((topic) => topic.done).length;

  async function tick(topic: string, finished: boolean) {
    setSaving(true);
    setError("");
    try {
      const body = JSON.stringify({ topic, done: finished });
      setTopics((await api<ClassUpdate>(`/classes/updates/${item.id}/topics`, { method: "PUT", body })).study);
    } catch (problem) {
      setError((problem as Error).message);
    }
    setSaving(false);
  }

  return (
    <fieldset className="mt-2 text-sm">
      <legend className="text-soft">
        What to study, {done} of {topics.length} finished. Only you see your ticks.
      </legend>
      <ul className="mt-1.5 grid gap-1">
        {topics.map((topic) => (
          <li key={topic.name}>
            <label className="flex cursor-pointer items-start gap-2.5 rounded-lg px-2 py-1.5 hover:bg-hover">
              <input type="checkbox" checked={topic.done} disabled={saving} onChange={(event) => void tick(topic.name, event.target.checked)} className="mt-0.5 size-4 shrink-0 accent-accent" />
              <span className="min-w-0">
                <span className={topic.done ? "text-soft line-through" : ""}>{topic.name}</span>
                {topic.covers.length > 0 && <span className="block text-[13px] text-soft">{topic.covers.join(", ")}</span>}
              </span>
            </label>
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="mt-1 text-bad">
          {error}
        </p>
      )}
    </fieldset>
  );
}
