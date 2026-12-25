"use client";

import { FileText, LoaderCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PagePreview, type Source } from "@/components/chat/PagePreview";
import { Week } from "@/components/timetables/Week";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { ClassChoice, WeekView } from "@/types/api";

interface Choices {
  classes: ClassChoice[];
  teachers: string[];
}

const KEY = "campus-os.class";
const field =
  "press h-10 rounded-lg border border-line bg-raised px-3 text-sm hover:border-soft focus:border-accent focus:outline-none";
const same = (a: ClassChoice, b: ClassChoice) =>
  a.degree === b.degree && a.programme === b.programme && a.semester === b.semester && a.section === b.section;

function remembered(): ClassChoice | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "null");
  } catch {
    return null;
  }
}

/** The semester a batch is in now. The academic year starts in June. */
function semesterOf(batch: number, now = new Date()) {
  const month = now.getMonth() + 1;
  return (now.getFullYear() - batch) * 2 + (month >= 12 ? 2 : month >= 6 ? 1 : 0);
}

export function Timetables() {
  const { user } = useAuth();
  const [choices, setChoices] = useState<Choices | null>(null);
  const [view, setView] = useState<"class" | "teacher">("class");
  const [chosen, setChosen] = useState<ClassChoice | null>(null);
  const [teacher, setTeacher] = useState("");
  const [week, setWeek] = useState<{ path: string; data: WeekView } | null>(null);
  const [error, setError] = useState("");
  const [sheet, setSheet] = useState<Source | null>(null);
  const closeSheet = useCallback(() => setSheet(null), []);

  useEffect(() => {
    const loading = new AbortController();
    api<Choices>("/timetables/choices", { signal: loading.signal })
      .then((found) => {
        setChoices(found);
        const last = remembered();
        const own = found.classes.filter((item) => item.degree === "BTech" && item.programme === user?.department_code);
        const semester = user?.batch_year ? semesterOf(user.batch_year) : null;
        setChosen(
          (last && found.classes.find((item) => same(item, last))) ??
            own.find((item) => item.semester === semester) ??
            own[0] ??
            found.classes[0] ??
            null,
        );
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [user]);

  const known = choices?.teachers.includes(teacher);
  const path =
    view === "teacher"
      ? known
        ? `/timetables/teacher?${new URLSearchParams({ name: teacher })}`
        : ""
      : chosen
        ? `/timetables/class?${new URLSearchParams({ ...chosen, semester: String(chosen.semester) })}`
        : "";

  useEffect(() => {
    if (!path) return;
    const loading = new AbortController();
    api<WeekView>(path, { signal: loading.signal })
      .then((data) => {
        setWeek({ path, data });
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [path]);

  /** Changing one part keeps the others where such a class exists. */
  function choose(change: Partial<ClassChoice>) {
    if (!choices || !chosen) return;
    const wanted = { ...chosen, ...change };
    const fits = choices.classes.filter((item) => item.degree === wanted.degree && item.programme === wanted.programme);
    const inSemester = fits.filter((item) => item.semester === wanted.semester);
    const next = inSemester.find((item) => item.section === wanted.section) ?? inSemester[0] ?? fits[0];
    if (!next) return;
    setChosen(next);
    localStorage.setItem(KEY, JSON.stringify(next));
  }

  const classes = choices?.classes ?? [];
  const programmes = [...new Set(classes.map((item) => `${item.degree} ${item.programme}`))];
  const ofProgramme = classes.filter((item) => item.degree === chosen?.degree && item.programme === chosen.programme);
  const semesters = [...new Set(ofProgramme.map((item) => item.semester))];
  const sections = ofProgramme.filter((item) => item.semester === chosen?.semester).map((item) => item.section);
  const shown = week?.path === path ? week.data : null;

  return (
    <div className="flex h-full">
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-7xl px-4 py-8 md:px-8">
          <h1 className="text-2xl font-semibold tracking-tight">Timetables</h1>
          {choices?.classes.length === 0 && <p className="mt-6 text-soft">No timetable has been added yet.</p>}
          {chosen && (
            <div className="mt-5 flex flex-wrap gap-2.5">
              <div role="group" aria-label="Whose timetable" className="flex h-10 rounded-lg border border-line p-0.5">
                {(["class", "teacher"] as const).map((name) => (
                  <button
                    key={name}
                    aria-pressed={view === name}
                    onClick={() => setView(name)}
                    className={`press rounded-md px-3 text-sm ${view === name ? "bg-tint font-medium text-accent" : "text-soft hover:text-ink"}`}
                  >
                    {name === "class" ? "Class" : "Teacher"}
                  </button>
                ))}
              </div>
              {view === "class" ? (
                <>
                  <select
                    aria-label="Programme"
                    value={`${chosen.degree} ${chosen.programme}`}
                    onChange={(event) => {
                      const [degree = "", ...rest] = event.target.value.split(" ");
                      choose({ degree, programme: rest.join(" ") });
                    }}
                    className={field}
                  >
                    {programmes.map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                  <select
                    aria-label="Semester"
                    value={chosen.semester}
                    onChange={(event) => choose({ semester: Number(event.target.value) })}
                    className={field}
                  >
                    {semesters.map((number) => (
                      <option key={number} value={number}>
                        Semester {number}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Section"
                    value={chosen.section}
                    onChange={(event) => choose({ section: event.target.value })}
                    className={field}
                  >
                    {sections.map((name) => (
                      <option key={name} value={name}>
                        Section {name}
                      </option>
                    ))}
                  </select>
                </>
              ) : (
                <>
                  <input
                    type="search"
                    list="teachers"
                    aria-label="Teacher"
                    placeholder="Type a teacher's name"
                    value={teacher}
                    onChange={(event) => setTeacher(event.target.value)}
                    className={`${field} w-full sm:w-80`}
                  />
                  <datalist id="teachers">
                    {choices?.teachers.map((name) => (
                      <option key={name} value={name} />
                    ))}
                  </datalist>
                </>
              )}
              {shown?.document_id && (
                <button
                  onClick={() =>
                    setSheet({
                      document_id: shown.document_id ?? "",
                      document_name: `Class timetable of ${shown.title}`,
                      page: 1,
                      source_url: shown.source_url,
                    })
                  }
                  className="press flex h-10 items-center gap-2 rounded-lg border border-line px-3 text-sm hover:bg-hover"
                >
                  <FileText size={16} aria-hidden /> Printed sheet
                </button>
              )}
            </div>
          )}
          {error ? (
            <p role="alert" className="mt-6 text-bad">
              {error}
            </p>
          ) : shown ? (
            <div className="rise">
              <p className="mt-5 text-sm text-soft">
                <span className="font-medium text-ink">{shown.title}</span>
                {shown.academic_year && `, ${shown.academic_year}`}
                {shown.advisors.length > 0 && `. Class advisors: ${shown.advisors.join(", ")}`}
              </p>
              {view === "teacher" && (
                <p className="mt-1 text-sm text-soft">
                  Put together from the class timetables, so meetings and other duties are not shown.
                </p>
              )}
              <Week week={shown} />
            </div>
          ) : path || !choices ? (
            <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
          ) : (
            view === "teacher" && <p className="mt-6 text-soft">Choose a teacher to see when and where they teach.</p>
          )}
        </div>
      </div>
      {sheet && <PagePreview source={sheet} onClose={closeSheet} />}
    </div>
  );
}
