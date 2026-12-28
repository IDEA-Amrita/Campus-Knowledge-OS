"use client";

import { LoaderCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { usePageImage } from "@/lib/usePageImage";
import type { PaperQuestion } from "@/types/api";

/** The question cut out of its page. A long one goes on in a second picture. */
export function Cuttings({ question }: { question: PaperQuestion }) {
  const box = question.bbox;
  if (!box) return null;
  const pieces = [{ ...box, page: question.page_number }, ...box.rest];
  return (
    <div className="space-y-2">
      {pieces.map((piece, index) => (
        <Cutting
          key={piece.page}
          document={question.document_id}
          page={piece.page}
          region={[piece.x0, piece.y0, piece.x1, piece.y1].join(",")}
          name={`Question ${question.number} as printed${index ? ", continued" : ""}`}
        />
      ))}
    </div>
  );
}

function Cutting({ document, page, region, name }: { document: string; page: number; region: string; name: string }) {
  const { image, error } = usePageImage(document, page, region);
  if (error) {
    return (
      <p role="alert" className="text-sm text-bad">
        {error}
      </p>
    );
  }
  if (!image) return <LoaderCircle className="mx-auto my-6 animate-spin text-soft" aria-label="Loading picture" />;
  return (
    <div className="rise overflow-x-auto rounded-lg border border-line bg-white" tabIndex={0} role="group" aria-label={name}>
      {/* eslint-disable-next-line @next/next/no-img-element -- a private picture held in memory */}
      <img src={image} alt={name} className="w-full min-w-[24rem]" />
    </div>
  );
}

/** Loads the pictures only when the reader comes near them. */
export function CuttingsNearby({ question }: { question: PaperQuestion }) {
  const place = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    if (!place.current) return;
    const watcher = new IntersectionObserver(([entry]) => entry?.isIntersecting && setNear(true), { rootMargin: "300px" });
    watcher.observe(place.current);
    return () => watcher.disconnect();
  }, []);
  return (
    <div ref={place} className="min-h-12">
      {near && <Cuttings question={question} />}
    </div>
  );
}
