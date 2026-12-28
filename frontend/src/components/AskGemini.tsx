"use client";

import { ExternalLink } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { needsPicture, questionPicture } from "@/lib/questionPicture";
import type { PaperQuestion } from "@/types/api";

const GEMINI = "https://gemini.google.com/app";
const SAID = {
  text: "The question is copied. Paste it in Gemini.",
  picture: "The whole question is copied as a picture. Paste it in Gemini.",
  refused: "Your browser didn't let us copy the question. Copy this text into Gemini:",
};

interface Props {
  text: string;
  /** The past question it is about, or its id. */
  question?: PaperQuestion | string | null;
}

/** Only for when our own AI can't answer. The reader pastes the question into Gemini, in their own account. */
export function AskGemini({ text, question = null }: Props) {
  const [copied, setCopied] = useState<keyof typeof SAID | null>(null);
  const picture = useRef<Promise<Blob | null>>(Promise.resolve(null));

  // Made before the click, because a browser lets a page copy only right after one.
  useEffect(() => {
    if (!question) return;
    picture.current = (async () => {
      const found = typeof question === "string" ? await api<PaperQuestion>(`/pyq/questions/${question}`) : question;
      return needsPicture(found) ? questionPicture(found, text.split("\n")[0] ?? "") : null;
    })().catch(() => null);
  }, [question, text]);

  async function copy(): Promise<keyof typeof SAID> {
    const printed = await picture.current;
    if (printed) {
      try {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": printed })]);
        return "picture";
      } catch {
        // This browser copies no pictures, so the text has to do.
      }
    }
    try {
      await navigator.clipboard.writeText(text);
      return "text";
    } catch {
      return "refused";
    }
  }

  async function open() {
    setCopied(await copy());
    window.open(GEMINI, "_blank", "noopener,noreferrer");
  }

  return (
    <div className="mt-3 text-sm">
      <button
        onClick={() => void open()}
        className="press flex h-9 items-center gap-1.5 rounded-lg border border-line px-3 hover:border-accent hover:text-accent"
      >
        Ask Gemini <ExternalLink size={14} aria-label="(opens in a new tab)" />
      </button>
      <p className={copied ? "mt-2 text-soft" : "sr-only"} aria-live="polite">
        {copied && SAID[copied]}
      </p>
      {copied === "refused" && (
        <p className="mt-2 max-w-prose select-all whitespace-pre-line rounded-lg border border-line p-3 [overflow-wrap:anywhere]">{text}</p>
      )}
    </div>
  );
}
