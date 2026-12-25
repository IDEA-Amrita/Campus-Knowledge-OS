"use client";

import { ChevronLeft, ChevronRight, ExternalLink, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { usePageImage } from "@/lib/usePageImage";

interface Props {
  documentId: string;
  pages: number;
  sourceUrl: string | null;
  /** Another number opens that page. */
  page?: number;
}

/** The official document, page by page. */
export function Original({ documentId, pages, sourceUrl, page: first = 1 }: Props) {
  const [page, setPage] = useState(first);
  const { image, error } = usePageImage(documentId, page);
  const step = "press rounded-lg p-1.5 hover:bg-hover disabled:opacity-35";
  return (
    <section aria-label="Original document">
      <header className="flex h-9 items-center justify-between gap-3">
        <h2 className="text-sm font-medium">Original</h2>
        <div className="flex items-center gap-1 text-sm text-soft">
          {sourceUrl && (
            <a
              href={sourceUrl}
              target="_blank"
              rel="noreferrer"
              className="mr-2 inline-flex items-center gap-1 text-accent hover:underline"
            >
              Campus intranet <ExternalLink size={13} aria-label="(opens in a new tab)" />
            </a>
          )}
          {pages > 1 && (
            <>
              <button className={step} disabled={page === 1} onClick={() => setPage(page - 1)} aria-label="Previous page">
                <ChevronLeft size={17} />
              </button>
              <span className="tabular-nums">
                {page} of {pages}
              </span>
              <button className={step} disabled={page === pages} onClick={() => setPage(page + 1)} aria-label="Next page">
                <ChevronRight size={17} />
              </button>
            </>
          )}
        </div>
      </header>
      <div className="mt-2">
        {error ? (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        ) : image ? (
          // eslint-disable-next-line @next/next/no-img-element -- a private picture held in memory
          <img
            src={image}
            alt={`Page ${page} of the original`}
            className="rise w-full rounded-lg border border-line bg-white"
          />
        ) : (
          <LoaderCircle className="mx-auto my-24 animate-spin text-soft" aria-label="Loading page" />
        )}
      </div>
    </section>
  );
}
