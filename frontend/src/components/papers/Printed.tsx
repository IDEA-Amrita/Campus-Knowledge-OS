"use client";

import { ExternalLink, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { origin } from "@/components/papers/Question";
import { api } from "@/lib/api";
import { usePageImage } from "@/lib/usePageImage";
import type { PaperQuestion, PaperQuestionDetail } from "@/types/api";

/** The question as it was printed, cut out of its page. */
export function Printed({ question, onClose }: { question: PaperQuestion; onClose: () => void }) {
  const box = question.bbox;
  const [whole, setWhole] = useState(!box);
  const [detail, setDetail] = useState<PaperQuestionDetail | null>(null);
  const region = box && !whole ? [box.x0, box.y0, box.x1, box.y1].join(",") : undefined;
  const { image, error } = usePageImage(question.document_id, question.page_number, region);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
    const loading = new AbortController();
    // Only the link and the syllabus come from here, so the picture is shown without waiting for it.
    api<PaperQuestionDetail>(`/pyq/questions/${question.id}`, { signal: loading.signal }).then(setDetail, () => null);
    return () => loading.abort();
  }, [question.id]);

  return (
    <dialog
      ref={dialog}
      aria-label="Original question"
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && dialog.current?.close()}
      className="rise m-auto max-h-[90dvh] w-[min(56rem,calc(100vw-2rem))] rounded-xl border border-line bg-page text-ink backdrop:bg-black/50"
    >
      <div className="flex max-h-[90dvh] flex-col">
        <header className="flex items-start gap-3 border-b border-line px-4 py-3">
          <p className="min-w-0 flex-1 text-sm font-medium leading-relaxed">{origin(question)}</p>
          <button onClick={() => dialog.current?.close()} aria-label="Close" className="press rounded-lg p-1.5 hover:bg-hover">
            <X size={18} />
          </button>
        </header>
        <div className="min-h-32 overflow-auto p-4">
          {error ? (
            <p role="alert" className="text-sm text-bad">
              {error}
            </p>
          ) : image ? (
            // eslint-disable-next-line @next/next/no-img-element -- a private picture held in memory
            <img
              src={image}
              alt={whole ? `Page ${question.page_number} of the paper` : `Question ${question.number} as printed`}
              className="rise w-full rounded-lg border border-line bg-white"
            />
          ) : (
            <LoaderCircle className="mx-auto my-10 animate-spin text-soft" aria-label="Loading picture" />
          )}
        </div>
        <footer className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line px-4 py-3 text-sm text-soft">
          {box && (
            <button onClick={() => setWhole(!whole)} className="press rounded-lg border border-line px-3 py-1.5 text-ink hover:bg-hover">
              {whole ? "Show the question" : "Show the whole page"}
            </button>
          )}
          <span>Page {question.page_number}</span>
          {detail?.source_url && (
            <a href={detail.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">
              Campus archive <ExternalLink size={13} aria-label="(opens in a new tab)" />
            </a>
          )}
          {detail?.units_from && <span>Unit matched automatically with {detail.units_from}</span>}
        </footer>
      </div>
    </dialog>
  );
}
