"use client";

import { LoaderCircle, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { PagePreview, type Source } from "@/components/chat/PagePreview";
import { CoursePanel } from "@/components/curriculum/CoursePanel";
import { CourseTable } from "@/components/curriculum/CourseTable";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { CourseItem, ElectiveGroup, Programme } from "@/types/api";

const select =
  "press h-10 rounded-lg border border-line bg-raised px-3 text-sm hover:border-soft focus:border-accent focus:outline-none";

export function Explorer() {
  const { user } = useAuth();
  const [programmes, setProgrammes] = useState<Programme[] | null>(null);
  const [chosen, setChosen] = useState<{ department: string; year: string } | null>(null);
  const [view, setView] = useState<"semesters" | "electives">("semesters");
  const [search, setSearch] = useState("");
  const [courses, setCourses] = useState<CourseItem[] | null>(null);
  const [groups, setGroups] = useState<ElectiveGroup[]>([]);
  const [error, setError] = useState("");
  const [course, setCourse] = useState<CourseItem | null>(null);
  const [source, setSource] = useState<Source | null>(null);
  const closeCourse = useCallback(() => setCourse(null), []);
  const closeSource = useCallback(() => setSource(null), []);

  useEffect(() => {
    const loading = new AbortController();
    api<{ items: Programme[] }>("/curriculum/programmes", { signal: loading.signal })
      .then(({ items }) => {
        setProgrammes(items);
        const own = items.find((item) => item.department_code === user?.department_code) ?? items[0];
        if (!own) return;
        const year = own.regulation_years.find((item) => item === user?.regulation_year) ?? own.regulation_years[0] ?? "";
        setChosen({ department: own.department_code, year });
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [user]);

  useEffect(() => {
    if (!chosen) return;
    const loading = new AbortController();
    const filter = new URLSearchParams({ department_code: chosen.department, regulation_year: chosen.year });
    const all = async () => {
      const found: CourseItem[] = [];
      for (;;) {
        const page = await api<{ items: CourseItem[]; total: number }>(
          `/curriculum/courses?${filter}&limit=200&offset=${found.length}`,
          { signal: loading.signal },
        );
        found.push(...page.items);
        if (!page.items.length || found.length >= page.total) return found;
      }
    };
    Promise.all([all(), api<{ items: ElectiveGroup[] }>(`/curriculum/electives?${filter}`, { signal: loading.signal })])
      .then(([found, electives]) => {
        setCourses(found);
        setGroups(electives.items);
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [chosen]);

  const term = search.trim().toLowerCase();
  const sections = useMemo(() => {
    const matches = (item: CourseItem) =>
      !term || item.course_name.toLowerCase().includes(term) || item.course_code.toLowerCase().includes(term);
    if (view === "electives") {
      return groups.map((group) => ({ title: group.name, courses: group.courses.filter(matches) }));
    }
    const semesters = [...new Set((courses ?? []).map((item) => item.semester))].filter((item) => item !== null);
    return semesters
      .sort((a, b) => a - b)
      .map((number) => ({
        title: `Semester ${number}`,
        courses: (courses ?? []).filter((item) => item.semester === number && matches(item)),
      }));
  }, [courses, groups, term, view]);
  const filled = sections.filter((section) => section.courses.length);
  const programme = programmes?.find((item) => item.department_code === chosen?.department);

  function choose(department: string, year: string) {
    setCourses(null);
    setCourse(null);
    setChosen({ department, year });
  }

  return (
    <div className="flex h-full">
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-5xl px-4 py-8 md:px-8">
          <h1 className="text-2xl font-semibold tracking-tight">Curriculum</h1>
          {error && (
            <p role="alert" className="mt-4 text-bad">
              {error}
            </p>
          )}
          {programmes?.length === 0 && <p className="mt-6 text-soft">No curriculum has been added yet.</p>}
          {chosen && programme && (
            <div className="mt-5 flex flex-wrap gap-2.5">
              <select
                aria-label="Programme"
                value={chosen.department}
                onChange={(event) => {
                  const next = programmes?.find((item) => item.department_code === event.target.value);
                  if (next) choose(next.department_code, next.regulation_years[0] ?? "");
                }}
                className={`${select} w-full min-w-0 sm:w-auto sm:max-w-md`}
              >
                {programmes?.map((item) => (
                  <option key={item.department_code} value={item.department_code}>
                    {item.title}
                  </option>
                ))}
              </select>
              <select
                aria-label="Regulation"
                value={chosen.year}
                onChange={(event) => choose(chosen.department, event.target.value)}
                className={select}
              >
                {programme.regulation_years.map((year) => (
                  <option key={year} value={year}>
                    {year} regulation
                  </option>
                ))}
              </select>
              <div role="group" aria-label="View" className="flex rounded-lg border border-line p-0.5">
                {(["semesters", "electives"] as const).map((name) => (
                  <button
                    key={name}
                    aria-pressed={view === name}
                    onClick={() => setView(name)}
                    className={`press rounded-md px-3 text-sm ${view === name ? "bg-tint font-medium text-accent" : "text-soft hover:text-ink"}`}
                  >
                    {name === "semesters" ? "Semesters" : "Electives"}
                  </button>
                ))}
              </div>
              <label className="relative min-w-44 flex-1">
                <Search size={16} className="absolute left-3 top-3 text-soft" aria-hidden />
                <input
                  type="search"
                  aria-label="Find a course"
                  placeholder="Find a course"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  className={`${select} w-full pl-9`}
                />
              </label>
            </div>
          )}
          {!error && (programmes === null || (chosen && courses === null)) ? (
            <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
          ) : (
            chosen &&
            !error && (
              <div className="rise mt-8 space-y-9" key={`${chosen.department}-${chosen.year}-${view}`}>
                {filled.map((section) => (
                  <CourseTable key={section.title} {...section} open={course?.id} onOpen={setCourse} />
                ))}
                {filled.length === 0 && (
                  <p className="text-soft">
                    {term
                      ? `No course here matches “${search.trim()}”.`
                      : view === "electives"
                        ? "This curriculum lists no elective groups."
                        : "The semesters of this curriculum could not be read."}
                  </p>
                )}
              </div>
            )
          )}
        </div>
      </div>
      {source ? (
        <PagePreview key={`${source.document_id}-${source.page}`} source={source} onClose={closeSource} />
      ) : (
        course && <CoursePanel key={course.id} course={course} onClose={closeCourse} onOpenPage={setSource} />
      )}
    </div>
  );
}
