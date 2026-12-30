"use client";

import { FileText, LoaderCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PagePreview, type Source } from "@/components/chat/PagePreview";
import { GpaResultPanel } from "@/components/gpa/GpaResultPanel";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { GpaPlan, GpaResult, GpaSource } from "@/types/api";

export const field =
  "press h-10 rounded-lg border border-line bg-raised px-3 text-sm hover:border-soft focus:border-accent focus:outline-none";

interface Entries {
  mode: "grades" | "marks";
  grades: Record<string, string>;
  marks: Record<string, string>;
}
export interface Averages {
  cgpa: string;
  credits: string;
  target: string;
}

const nothing: Entries = { mode: "grades", grades: {}, marks: {} };
const noAverages: Averages = { cgpa: "", credits: "", target: "" };

/** Grades are private, so they stay in this browser tab and are gone when it closes. */
function kept<T>(key: string, otherwise: T): T {
  try {
    return { ...otherwise, ...JSON.parse(sessionStorage.getItem(key) ?? "{}") };
  } catch {
    return otherwise;
  }
}

function numberIn(value: string, most: number) {
  const number = Number(value.replace(",", "."));
  return value.trim() && Number.isFinite(number) && number >= 0 && number <= most ? number : null;
}

export function GpaCalculator() {
  const { user } = useAuth();
  const [wanted, setWanted] = useState<{ programme?: string; regulation?: string; semester?: number }>({});
  const [plan, setPlan] = useState<GpaPlan | null>(null);
  const [entries, setEntries] = useState<Entries>(nothing);
  const [averages, setAverages] = useState<Averages>(noAverages);
  const [result, setResult] = useState<GpaResult | null>(null);
  const [error, setError] = useState("");
  const [sheet, setSheet] = useState<Source | null>(null);
  const closeSheet = useCallback(() => setSheet(null), []);

  const own = `campus-os.gpa.${user?.id ?? ""}`;
  const place = plan?.programme ? `${own}.${plan.programme}.${plan.regulation}.${plan.semester}` : null;

  useEffect(() => {
    const loading = new AbortController();
    const asked = new URLSearchParams(
      Object.entries(wanted).flatMap(([name, value]) => (value ? [[name, String(value)]] : [])),
    );
    api<GpaPlan>(`/gpa?${asked}`, { signal: loading.signal })
      .then((next) => {
        const at = `${own}.${next.programme}.${next.regulation}.${next.semester}`;
        setPlan(next);
        setEntries(kept(at, nothing));
        setAverages(kept(own, noAverages));
        setResult(null);
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [wanted, own]);

  useEffect(() => {
    if (!plan?.programme || !place) return;
    sessionStorage.setItem(place, JSON.stringify(entries));
    sessionStorage.setItem(own, JSON.stringify(averages));
    const marks = Object.fromEntries(
      Object.entries(entries.marks).flatMap(([key, value]) => {
        const number = numberIn(value, 100);
        return number === null ? [] : [[key, number]];
      }),
    );
    const asked = {
      programme: plan.programme,
      regulation: plan.regulation,
      semester: plan.semester,
      grades: entries.mode === "grades" ? entries.grades : {},
      marks: entries.mode === "marks" ? marks : {},
      cgpa: numberIn(averages.cgpa, 10),
      credits_before: numberIn(averages.credits, 400),
      target: numberIn(averages.target, 10),
    };
    const loading = new AbortController();
    const soon = setTimeout(() => {
      api<GpaResult>("/gpa", { method: "POST", body: JSON.stringify(asked), signal: loading.signal })
        .then((next) => {
          setResult(next);
          setError("");
        })
        .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    }, 200);
    return () => {
      clearTimeout(soon);
      loading.abort();
    };
  }, [plan, place, own, entries, averages]);

  const byKey = new Map(result?.lines.map((line) => [line.key, line]));
  const programme = plan?.programmes.find((item) => item.code === plan.programme);

  function setAll(grade: string) {
    const grades = Object.fromEntries((plan?.courses ?? []).filter((one) => !one.optional).map((one) => [one.key, grade]));
    setEntries({ ...entries, grades: grade ? grades : {} });
  }
  function source(of: GpaSource | null, label: string) {
    return (
      of && (
        <button
          onClick={() => setSheet(of)}
          className="press flex items-center gap-1.5 text-left text-sm text-accent hover:underline"
        >
          <FileText size={15} className="shrink-0" aria-hidden /> {label}, page {of.page}
        </button>
      )
    );
  }

  return (
    <div className="flex h-full">
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="@container mx-auto max-w-6xl px-4 py-8 md:px-8">
          <h1 className="text-2xl font-semibold tracking-tight">GPA calculator</h1>
          <p className="mt-1.5 max-w-2xl text-sm text-soft">
            Choose the grades you have or expect. Nothing is stored: the entries are gone when you close this tab.
          </p>
          {error && (
            <p role="alert" className="mt-5 text-bad">
              {error}
            </p>
          )}
          {!plan && !error && <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />}
          {plan && !plan.programme && (
            <p className="mt-6 text-soft">No curriculum was found for your account. Choose a programme below.</p>
          )}
          {plan && (
            <div className="mt-5 flex flex-wrap gap-2.5">
              <select
                aria-label="Programme"
                value={plan.programme ?? ""}
                onChange={(event) => setWanted({ programme: event.target.value })}
                className={`${field} w-full sm:w-auto sm:max-w-sm`}
              >
                {!plan.programme && <option value="">Programme</option>}
                {plan.programmes.map((item) => (
                  <option key={item.code} value={item.code}>
                    {item.title}
                  </option>
                ))}
              </select>
              {programme && (
                <>
                  <select
                    aria-label="Regulation"
                    value={plan.regulation ?? ""}
                    onChange={(event) =>
                      setWanted({ programme: programme.code, regulation: event.target.value, semester: plan.semester ?? undefined })
                    }
                    className={field}
                  >
                    {programme.regulations.map((year) => (
                      <option key={year} value={year}>
                        Regulation {year}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Semester"
                    value={plan.semester ?? ""}
                    onChange={(event) =>
                      setWanted({
                        programme: programme.code,
                        regulation: plan.regulation ?? undefined,
                        semester: Number(event.target.value),
                      })
                    }
                    className={field}
                  >
                    {plan.semesters.map((number) => (
                      <option key={number} value={number}>
                        Semester {number}
                      </option>
                    ))}
                  </select>
                </>
              )}
            </div>
          )}
          {plan?.programme && (
            <div className="rise mt-6 grid gap-8 @4xl:grid-cols-[minmax(0,1fr)_22rem]">
              <section aria-label="Courses">
                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div role="group" aria-label="What you enter" className="flex h-10 rounded-lg border border-line p-0.5">
                    {(["grades", "marks"] as const).map((mode) => (
                      <button
                        key={mode}
                        aria-pressed={entries.mode === mode}
                        onClick={() => setEntries({ ...entries, mode })}
                        className={`press rounded-md px-3 text-sm ${entries.mode === mode ? "bg-tint font-medium text-accent" : "text-soft hover:text-ink"}`}
                      >
                        {mode === "grades" ? "Grades" : "Marks"}
                      </button>
                    ))}
                  </div>
                  {entries.mode === "grades" && (
                    <select
                      aria-label="Same grade for all courses"
                      value=""
                      onChange={(event) => setAll(event.target.value === "-" ? "" : event.target.value)}
                      className={field}
                    >
                      <option value="">Same grade for all</option>
                      {Object.keys(plan.grades).map((grade) => (
                        <option key={grade}>{grade}</option>
                      ))}
                      <option value="-">Clear all</option>
                    </select>
                  )}
                </div>
                <table className="mt-3 w-full text-sm">
                  <thead>
                    <tr className="border-b border-line text-left text-soft">
                      <th className="py-2 pr-3 font-medium">Course</th>
                      <th className="w-16 py-2 pr-3 text-right font-medium">Credits</th>
                      <th className="w-28 py-2 pr-3 font-medium">{entries.mode === "grades" ? "Grade" : "Marks"}</th>
                      <th className="hidden w-28 py-2 text-right font-medium @xl:table-cell">Credits × points</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.courses.map((course) => {
                      const line = byKey.get(course.key);
                      return (
                        <tr key={course.key} className="border-b border-line">
                          <td className="py-2.5 pr-3">
                            {course.name}
                            <span className="block text-xs text-soft">
                              {course.code ?? "Elective place"}
                              {course.optional && ", optional"}
                            </span>
                          </td>
                          <td className="py-2.5 pr-3 text-right tabular-nums">{course.credits}</td>
                          <td className="py-2.5 pr-3">
                            {entries.mode === "grades" ? (
                              <select
                                aria-label={`Grade in ${course.name}`}
                                value={entries.grades[course.key] ?? ""}
                                onChange={(event) => {
                                  const grades = { ...entries.grades, [course.key]: event.target.value };
                                  if (!event.target.value) delete grades[course.key];
                                  setEntries({ ...entries, grades });
                                }}
                                className={`${field} w-24`}
                              >
                                <option value="">–</option>
                                {Object.entries(plan.grades).map(([grade, points]) => (
                                  <option key={grade} value={grade}>
                                    {grade} ({points})
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <span className="flex items-center gap-2">
                                <input
                                  inputMode="decimal"
                                  aria-label={`Marks in ${course.name}, out of 100`}
                                  placeholder="0–100"
                                  value={entries.marks[course.key] ?? ""}
                                  onChange={(event) =>
                                    setEntries({
                                      ...entries,
                                      marks: { ...entries.marks, [course.key]: event.target.value },
                                    })
                                  }
                                  aria-invalid={
                                    !!entries.marks[course.key]?.trim() && numberIn(entries.marks[course.key] ?? "", 100) === null
                                  }
                                  className={`${field} w-20 aria-invalid:border-bad`}
                                />
                                <span className="w-6 text-soft">{line?.grade}</span>
                              </span>
                            )}
                          </td>
                          <td className="hidden py-2.5 text-right tabular-nums @xl:table-cell">
                            {line ? `${line.credits} × ${line.points} = ${line.product}` : ""}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {plan.choose && (
                  <p className="mt-3 text-sm text-soft">
                    The page prints {plan.credits} credits for this semester and lists more courses than that. Fill in only the
                    ones you take.
                  </p>
                )}
                {plan.ungraded.length > 0 && (
                  <p className="mt-3 text-sm text-soft">Pass or fail only, so not counted: {plan.ungraded.join(", ")}.</p>
                )}
                <div className="mt-4 flex flex-col gap-1.5">
                  {source(plan.curriculum, "Credits from the curriculum")}
                  {source(plan.rules, "Grade points from the regulations")}
                  {source(plan.formula, "Formula from the regulations")}
                </div>
              </section>
              <GpaResultPanel plan={plan} result={result} averages={averages} onChange={setAverages} />
            </div>
          )}
        </div>
      </div>
      {sheet && <PagePreview source={sheet} onClose={closeSheet} />}
    </div>
  );
}
