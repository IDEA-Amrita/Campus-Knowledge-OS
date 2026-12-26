"use client";

import { useEffect, useState, type FormEvent } from "react";
import { field, primary } from "@/components/classes/fields";
import { api } from "@/lib/api";
import type { Representative } from "@/types/api";

/** The students who may post for their own class. */
export function Representatives() {
  const [people, setPeople] = useState<Representative[] | null>(null);
  const [turn, setTurn] = useState(0);
  const [error, setError] = useState("");
  const [asking, setAsking] = useState<string | null>(null);

  useEffect(() => {
    const loading = new AbortController();
    api<{ items: Representative[] }>("/classes/representatives", { signal: loading.signal })
      .then((found) => setPeople(found.items))
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [turn]);

  async function attempt(work: () => Promise<unknown>) {
    setError("");
    try {
      await work();
      setTurn((count) => count + 1);
      return true;
    } catch (problem) {
      setError((problem as Error).message);
      return false;
    }
  }

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const body = JSON.stringify({ email: values.get("email"), section: String(values.get("section")).toUpperCase() });
    if (await attempt(() => api("/classes/representatives", { method: "POST", body }))) form.reset();
  }

  return (
    <details className="mt-10 border-t border-line pt-5">
      <summary className="cursor-pointer font-medium">Class representatives{people ? ` (${people.length})` : ""}</summary>
      <p className="mt-2 text-sm text-soft">They can post updates to their own class, and to no other.</p>
      <ul className="mt-3 divide-y divide-line text-sm">
        {people?.map((person) => (
          <li key={person.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
            <span className="min-w-0 flex-1">
              <span className="font-medium">{person.full_name}</span>
              <span className="block break-all text-soft">{person.email}</span>
            </span>
            <span className="text-soft">
              Section {person.section}, {person.batch_year} batch
            </span>
            <button
              onClick={() => {
                if (asking !== person.id) return setAsking(person.id);
                setAsking(null);
                void attempt(() => api(`/classes/representatives/${person.id}`, { method: "DELETE" }));
              }}
              className={`press rounded-lg px-2 py-1 hover:bg-hover ${asking === person.id ? "font-medium text-bad" : "text-soft"}`}
            >
              {asking === person.id ? "Remove as representative?" : "Remove"}
            </button>
          </li>
        ))}
      </ul>
      <form onSubmit={(event) => void add(event)} className="mt-4 flex flex-wrap items-end gap-3 text-sm font-medium">
        <label className="min-w-0 flex-1 basis-56">
          Student&apos;s email
          <input name="email" type="email" required maxLength={255} className={field} />
        </label>
        <label className="w-24">
          Section
          <input name="section" required pattern="[A-Za-z]" maxLength={1} className={`${field} uppercase`} />
        </label>
        <button className={primary}>Add</button>
      </form>
      {error && (
        <p role="alert" className="mt-3 text-sm text-bad">
          {error}
        </p>
      )}
    </details>
  );
}
