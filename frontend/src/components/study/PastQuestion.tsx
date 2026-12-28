"use client";

import { CuttingsNearby } from "@/components/papers/Cuttings";
import { WorkedAnswer } from "@/components/papers/WorkedAnswer";
import { EXAMS } from "@/lib/papers";
import { needsPicture } from "@/lib/questionPicture";
import type { PaperQuestion } from "@/types/api";

interface Props {
  question: PaperQuestion;
  /** In a whole paper the number counts, and the paper is named above the list. */
  inPaper: boolean;
  onPrinted: () => void;
}

/** A past question. Where text can lose something, it is shown as it was printed. */
export function PastQuestion({ question, inPaper, onPrinted }: Props) {
  const where = inPaper ? `Question ${question.number}` : `${EXAMS[question.exam_type]} ${question.academic_year}`;
  const marks = question.marks !== null && `${question.marks} ${question.marks === 1 ? "mark" : "marks"}`;
  const printed = needsPicture(question);
  return (
    <li className="py-5">
      <p className="text-sm text-soft">{[where, marks, question.is_or_alternative && "choice (OR)"].filter(Boolean).join(", ")}</p>
      <div className="mb-3 mt-1">
        {printed ? (
          <>
            <p className="sr-only">{question.text}</p>
            <CuttingsNearby question={question} />
          </>
        ) : (
          <p className="whitespace-pre-line text-[15.5px] leading-relaxed [overflow-wrap:anywhere]">{question.text}</p>
        )}
      </div>
      <WorkedAnswer question={question}>
        <button onClick={onPrinted} className="press h-9 rounded-lg px-2 text-soft hover:bg-hover hover:text-ink">
          {printed ? "See the whole page" : "See the original"}
        </button>
      </WorkedAnswer>
    </li>
  );
}
