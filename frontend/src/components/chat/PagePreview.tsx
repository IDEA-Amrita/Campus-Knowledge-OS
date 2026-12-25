"use client";

import { ExternalLink, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";

export interface Source {
  document_id: string;
  document_name: string;
  page: number;
  excerpt?: string;
  source_url?: string | null;
}

/** The original page beside the answer, or over it on small screens. */
export function PagePreview({ source, onClose }: { source: Source; onClose: () => void }) {
  const [image, setImage] = useState<string | null>(null);
  const [error, setError] = useState("");
  const close = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    close.current?.focus();
    const escape = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [onClose]);

  useEffect(() => {
    const loading = new AbortController();
    let url: string | null = null;
    request(`/documents/${source.document_id}/page/${source.page}`, { signal: loading.signal })
      .then((response) => response.blob())
      .then((picture) => {
        if (loading.signal.aborted) return;
        url = URL.createObjectURL(picture);
        setImage(url);
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => {
      loading.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [source.document_id, source.page]);

  return (
    <aside
      aria-label="Original page"
      className="panel-in fixed inset-0 z-30 flex flex-col bg-page lg:static lg:z-auto lg:w-[44%] lg:max-w-2xl lg:shrink-0 lg:border-l lg:border-line"
    >
      <header className="flex items-start gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-medium">{source.document_name}</h2>
          <p className="mt-0.5 flex gap-3 text-xs text-soft">
            Page {source.page}
            {source.source_url && (
              <a
                href={source.source_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-accent hover:underline"
              >
                Campus intranet <ExternalLink size={12} aria-label="(opens in a new tab)" />
              </a>
            )}
          </p>
        </div>
        <button ref={close} onClick={onClose} aria-label="Close page" className="press rounded-lg p-1.5 hover:bg-hover">
          <X size={18} />
        </button>
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-4">
        {source.excerpt && (
          <blockquote className="mb-4 whitespace-pre-line rounded-lg bg-tint px-3 py-2.5 text-[13px] leading-relaxed">
            {source.excerpt}
          </blockquote>
        )}
        {error ? (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        ) : image ? (
          // eslint-disable-next-line @next/next/no-img-element -- a private picture held in memory
          <img
            src={image}
            alt={`Page ${source.page} of ${source.document_name}`}
            className="rise w-full rounded-lg border border-line bg-white"
          />
        ) : (
          <LoaderCircle className="mx-auto mt-16 animate-spin text-soft" aria-label="Loading page" />
        )}
      </div>
    </aside>
  );
}
