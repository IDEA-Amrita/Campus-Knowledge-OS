import { Image as Picture, ScanLine } from "lucide-react";
import { EXAMS } from "@/lib/papers";
import type { PaperQuestion } from "@/types/api";

/** Which paper a question comes from, in one line. */
export function origin(question: PaperQuestion) {
  const code = question.subject_code === question.subject_name ? null : question.subject_code;
  return [
    [code, question.subject_name].filter(Boolean).join(" "),
    `${EXAMS[question.exam_type]} ${question.academic_year}`,
    question.branches.join(", "),
    `Question ${question.number}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function Question({ question, onOpen }: { question: PaperQuestion; onOpen: () => void }) {
  const about = [question.unit_number && `Unit ${question.unit_number}`, question.topic].filter(Boolean).join(": ");
  return (
    <li>
      <button onClick={onOpen} className="press group -mx-3 block w-[calc(100%+1.5rem)] rounded-xl px-3 py-4 text-left hover:bg-rail">
        <span className="flex items-start gap-4">
          <span className="line-clamp-5 min-w-0 flex-1 whitespace-pre-line leading-relaxed">{question.text}</span>
          {question.marks !== null && (
            <span className="shrink-0 rounded-full bg-tint px-2.5 py-0.5 text-sm text-accent">
              {question.marks} {question.marks === 1 ? "mark" : "marks"}
            </span>
          )}
        </span>
        <span className="mt-1.5 block text-sm text-soft">{origin(question)}</span>
        <span className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-soft empty:hidden">
          {about && <span>{about}</span>}
          {question.is_or_alternative && <span>Choice (OR)</span>}
          {question.has_diagram && (
            <span className="inline-flex items-center gap-1.5">
              <Picture size={14} aria-hidden /> Has a figure
            </span>
          )}
          {question.scanned && (
            <span className="inline-flex items-center gap-1.5">
              <ScanLine size={14} aria-hidden /> Read from a scan
            </span>
          )}
        </span>
      </button>
    </li>
  );
}
