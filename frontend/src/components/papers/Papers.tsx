"use client";

import { LoaderCircle, Search } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Printed } from "@/components/papers/Printed";
import { Question } from "@/components/papers/Question";
import { api } from "@/lib/api";
import { EXAMS } from "@/lib/papers";
import type { PaperChoices, PaperQuestion, QuestionPage } from "@/types/api";

const SIZE = 20;
const none = { subject: "", branch: "", from: "", to: "", exam: "", unit: "", marks: "" };
type Filters = typeof none;
const select =
  "press h-10 w-full min-w-0 rounded-lg border border-line bg-raised px-3 text-sm hover:border-soft focus:border-accent focus:outline-none";

function Choice({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: [string, string][];
}) {
  return (
    <select aria-label={label} value={value} onChange={(event) => onChange(event.target.value)} className={select}>
      <option value="">{label}</option>
      {options.map(([key, name]) => (
        <option key={key} value={key}>
          {name}
        </option>
      ))}
    </select>
  );
}

export function Papers() {
  const [choices, setChoices] = useState<PaperChoices | null>(null);
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<Filters>(none);
  const [limit, setLimit] = useState(SIZE);
  const [data, setData] = useState<QuestionPage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<PaperQuestion | null>(null);
  const close = useCallback(() => setOpen(null), []);

  useEffect(() => {
    const loading = new AbortController();
    api<PaperChoices>("/pyq/choices", { signal: loading.signal })
      .then(setChoices)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, []);

  // A search starts once typing pauses.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(typed.trim());
      setLimit(SIZE);
    }, 350);
    return () => clearTimeout(timer);
  }, [typed]);

  const filled = Boolean(choices?.papers);
  useEffect(() => {
    if (!filled) return;
    const loading = new AbortController();
    const number = (value: string) => (value ? Number(value) : null);
    const body = JSON.stringify({
      query,
      subject: filters.subject || null,
      branches: filters.branch ? [filters.branch] : [],
      year_from: number(filters.from),
      year_to: number(filters.to),
      exam_type: filters.exam || null,
      unit_number: number(filters.unit),
      marks_min: number(filters.marks),
      limit,
    });
    // eslint-disable-next-line react-hooks/set-state-in-effect -- shows that the list below is being replaced
    setBusy(true);
    api<QuestionPage>("/pyq/search", { method: "POST", body, signal: loading.signal })
      .then((page) => {
        setData(page);
        setError("");
        setBusy(false);
      })
      .catch((problem: Error) => {
        if (loading.signal.aborted) return;
        setError(problem.message);
        setBusy(false);
      });
    return () => loading.abort();
  }, [filled, query, filters, limit]);

  function set(name: keyof Filters, value: string) {
    setFilters({ ...filters, [name]: value });
    setLimit(SIZE);
  }

  const years = (choices?.years ?? []).map((year): [string, string] => [String(year), String(year)]);
  const filtered = Object.values(filters).some(Boolean);

  return (
    <div className="mx-auto max-w-4xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">Question papers</h1>
      <p className="mt-1 text-[15px] text-soft">
        Search the questions of past exams. Each one opens as it was printed.
      </p>
      {choices && !filled && (
        <p className="mt-8 text-soft">No question papers have been added yet. They appear here as soon as they are.</p>
      )}
      {filled && (
        <>
          <label className="relative mt-6 block">
            <Search size={17} className="absolute left-3.5 top-3.5 text-soft" aria-hidden />
            <input
              type="search"
              aria-label="Search questions"
              placeholder="Try “deadlocks in DBMS”"
              value={typed}
              maxLength={300}
              onChange={(event) => setTyped(event.target.value)}
              className="h-11 w-full rounded-lg border border-line bg-raised pl-10 pr-3 text-[15px] hover:border-soft focus:border-accent focus:outline-none"
            />
          </label>
          <div className="mt-2.5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="col-span-2">
              <Choice
                label="Every course"
                value={filters.subject}
                onChange={(value) => set("subject", value)}
                options={[...new Set(choices?.subjects.map((item) => item.name))].map((name) => [name, name])}
              />
            </div>
            <Choice
              label="Every branch"
              value={filters.branch}
              onChange={(value) => set("branch", value)}
              options={(choices?.branches ?? []).map((code) => [code, code])}
            />
            <Choice
              label="Every exam"
              value={filters.exam}
              onChange={(value) => set("exam", value)}
              options={Object.entries(EXAMS)}
            />
            <Choice label="From year" value={filters.from} onChange={(value) => set("from", value)} options={years} />
            <Choice label="To year" value={filters.to} onChange={(value) => set("to", value)} options={years} />
            <Choice
              label="Every unit"
              value={filters.unit}
              onChange={(value) => set("unit", value)}
              options={["1", "2", "3", "4", "5"].map((unit) => [unit, `Unit ${unit}`])}
            />
            <Choice
              label="Any marks"
              value={filters.marks}
              onChange={(value) => set("marks", value)}
              options={["5", "8", "10", "15"].map((marks) => [marks, `${marks} marks or more`])}
            />
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="mt-8 text-bad">
          {error}
        </p>
      )}
      {!error && (!choices || (filled && !data)) && (
        <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
      )}
      {filled && data && !error && (
        <div className={`transition-opacity ${busy ? "opacity-60" : ""}`}>
          {data.topics.length > 0 && (
            <section className="mt-6">
              <h2 className="text-sm font-medium text-soft">Asked most in {data.subject}</h2>
              <ul className="mt-2 flex flex-wrap gap-2">
                {data.topics.map((item) => (
                  <li key={item.topic}>
                    <button
                      onClick={() => {
                        set("subject", data.subject ?? "");
                        setTyped(item.topic);
                      }}
                      title={`Asked in ${item.years.join(", ")}`}
                      className="press rounded-full border border-line px-3 py-1 text-sm hover:bg-hover"
                    >
                      {item.topic} <span className="text-soft">{item.questions}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <div className="mt-6 flex items-center justify-between gap-4 text-sm text-soft">
            <p role="status">
              {data.total === 0
                ? "No question matches this search."
                : `${data.total} ${data.total === 1 ? "question" : "questions"}${data.subject ? ` in ${data.subject}` : ""}`}
            </p>
            {filtered && (
              <button onClick={() => setFilters(none)} className="press text-accent hover:underline">
                Clear filters
              </button>
            )}
          </div>
          <ul className="mt-1 divide-y divide-line">
            {data.items.map((question) => (
              <Question key={question.id} question={question} onOpen={() => setOpen(question)} />
            ))}
          </ul>
          {data.total > data.items.length && (
            <button
              onClick={() => setLimit(Math.min(limit + SIZE, 50))}
              hidden={limit >= 50}
              className="press mt-6 rounded-lg border border-line px-4 py-2 text-sm hover:bg-hover"
            >
              Show more
            </button>
          )}
          {limit >= 50 && data.total > 50 && (
            <p className="mt-6 text-sm text-soft">The first 50 are shown. Use the filters to narrow them down.</p>
          )}
        </div>
      )}
      {open && <Printed key={open.id} question={open} onClose={close} />}
    </div>
  );
}
