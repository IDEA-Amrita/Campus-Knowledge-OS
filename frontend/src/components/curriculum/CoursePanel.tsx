"use client";

import { ChevronDown, FileText, LoaderCircle, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import type { Source } from "@/components/chat/PagePreview";
import { hours } from "@/components/curriculum/CourseTable";
import { api } from "@/lib/api";
import type { CourseDetail, CourseItem, CoursePart } from "@/types/api";

const types: Partial<Record<CourseItem["course_type"], string>> = {
  PE: "Professional elective",
  NPE: "Open elective",
  audit: "Audit course",
  mandatory: "Mandatory course",
  project: "Project",
};

interface PartsProps {
  parts: CoursePart[];
  openFirst?: boolean;
  pageLink: (page: number) => ReactNode;
}

function Parts({ parts, openFirst = false, pageLink }: PartsProps) {
  return (
    <div className="mt-1.5">
      {parts.map((part, index) => (
        <details key={`${part.title}-${index}`} open={openFirst && index === 0} className="group border-b border-line py-2.5">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 text-[15px] font-medium [&::-webkit-details-marker]:hidden">
            {part.title}
            <ChevronDown size={16} className="shrink-0 transition-transform duration-200 group-open:rotate-180" />
          </summary>
          <p className={`rise mt-2 text-[15px] leading-relaxed ${openFirst ? "" : "whitespace-pre-line"}`}>
            {part.content}
          </p>
          <p className="mt-2">{pageLink(part.page)}</p>
        </details>
      ))}
    </div>
  );
}

interface Props {
  course: CourseItem;
  onClose: () => void;
  onOpenPage: (source: Source) => void;
}

export function CoursePanel({ course, onClose, onOpenPage }: Props) {
  const [detail, setDetail] = useState<CourseDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const loading = new AbortController();
    const filter = new URLSearchParams({
      department_code: course.department_code,
      regulation_year: course.regulation_year,
    });
    api<CourseDetail>(`/curriculum/courses/${course.course_code}?${filter}`, { signal: loading.signal })
      .then(setDetail)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    const escape = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", escape);
    return () => {
      loading.abort();
      window.removeEventListener("keydown", escape);
    };
  }, [course, onClose]);

  const pageLink = (page: number) =>
    detail && (
      <button
        onClick={() => onOpenPage({ document_id: course.document_id, document_name: detail.document_name, page })}
        className="press inline-flex items-center gap-1.5 text-[13px] text-accent hover:underline"
      >
        <FileText size={14} aria-hidden /> Page {page}
      </button>
    );
  const facts = [
    ["Credits", course.credits ?? "Not stated"],
    ["L-T-P", hours(course)],
    ["Semester", course.semester ?? "Not fixed"],
  ];
  return (
    <aside
      aria-label={course.course_name}
      className="panel-in fixed inset-0 z-30 overflow-y-auto bg-page px-5 py-5 lg:static lg:z-auto lg:w-[40%] lg:max-w-xl lg:shrink-0 lg:border-l lg:border-line"
    >
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-sm text-soft">
            {[course.course_code, types[course.course_type]].filter(Boolean).join(", ")}
          </p>
          <h2 className="mt-0.5 text-xl font-semibold leading-snug tracking-tight">{course.course_name}</h2>
        </div>
        <button onClick={onClose} aria-label="Close course" className="press rounded-lg p-1.5 hover:bg-hover">
          <X size={18} />
        </button>
      </div>
      <dl className="mt-5 grid grid-cols-3 border-y border-line py-3">
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt className="text-xs text-soft">{name}</dt>
            <dd className="mt-0.5 font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {course.other_load && (
        <p className="mt-3 text-sm text-warn">
          Page {course.other_load_page} of the same document prints L-T-P-C {course.other_load}. Confirm it with your
          department.
        </p>
      )}
      {course.ltpc_anomaly && (
        <p className="mt-3 text-sm text-warn">
          The printed hours and credits don&apos;t add up. Check the original page.
        </p>
      )}
      {error && (
        <p role="alert" className="mt-5 text-sm text-bad">
          {error}
        </p>
      )}
      {!detail && !error && <LoaderCircle className="mt-8 animate-spin text-soft" aria-label="Loading course" />}
      {detail && (
        <div className="rise">
          {course.source_page && <p className="mt-3">{pageLink(course.source_page)}</p>}
          <h3 className="mt-6 text-sm font-semibold">Prerequisites</h3>
          <p className="mt-1.5 text-[15px] text-soft">
            {detail.prerequisites_raw === "Nil"
              ? "None are needed."
              : (detail.prerequisites_raw ?? "None are stated in this curriculum.")}
          </p>
          <h3 className="mt-6 text-sm font-semibold">Syllabus</h3>
          {detail.units.length === 0 && (
            <p className="mt-1.5 text-[15px] text-soft">The units of this course could not be read separately.</p>
          )}
          <Parts parts={detail.units} openFirst pageLink={pageLink} />
          {detail.sections.length > 0 && (
            <>
              <h3 className="mt-6 text-sm font-semibold">More about this course</h3>
              <Parts parts={detail.sections} pageLink={pageLink} />
            </>
          )}
        </div>
      )}
    </aside>
  );
}
