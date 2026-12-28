"use client";

import { Check, Copy, FileText, SearchX } from "lucide-react";
import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AskGemini } from "@/components/AskGemini";
import type { Citation, Evidence } from "@/types/api";

interface Props {
  text: string;
  evidence: Evidence | null;
  onOpen: (citation: Citation) => void;
  onAsk?: (question: string) => void;
}

export function Answer({ text, evidence, onOpen: showPage, onAsk }: Props) {
  // A menu that was read from a website a moment ago has no stored page, so the website opens.
  const onOpen = (citation: Citation) =>
    citation.live && citation.source_url
      ? window.open(citation.source_url, "_blank", "noopener,noreferrer")
      : showPage(citation);
  const citations = evidence?.citations ?? [];
  // Only the question of a solution has a source. Later brackets belong to the code, such as dp[1].
  const solution = evidence?.intent === "solution";
  // The sources of a lesson stand below its last line across.
  const split = evidence?.intent === "tutor" ? text.lastIndexOf("\n\n---\n\n") : -1;
  const plain = evidence?.intent === "tutor" && split < 0 ? text.length : Math.max(split, 0);
  const [lesson, rest] = [text.slice(0, plain), text.slice(plain)];
  if (evidence?.abstained) {
    return (
      <div className="rise">
        <div className="flex gap-3 rounded-xl border border-warn/40 bg-warn/8 px-4 py-3 text-[15px] leading-relaxed">
          <SearchX size={18} className="mt-1 shrink-0 text-warn" aria-hidden />
          <p>{text}</p>
        </div>
        {citations.length > 0 && (
          <div className="mt-3">
            <p className="text-sm text-soft">These pages may help:</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Sources citations={citations} onOpen={onOpen} />
            </div>
          </div>
        )}
        <Choices evidence={evidence} onAsk={onAsk} />
        {evidence.for_gemini && <AskGemini text={evidence.for_gemini} question={evidence.gemini_question} />}
      </div>
    );
  }
  return (
    <div className="group/answer">
      <div className="answer">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            // Only source numbers are links. Anything else a model writes as a link stays plain text.
            a: ({ href, children }) => {
              const citation = citations.find((item) => href === `#source-${item.number}`);
              if (!citation) return <>{children}</>;
              return (
                <button
                  onClick={() => onOpen(citation)}
                  title={`${citation.document_name}, page ${citation.page}`}
                  aria-label={`Source ${citation.number}: ${citation.document_name}, page ${citation.page}`}
                  className="press mx-0.5 inline-grid h-[18px] min-w-[18px] place-items-center rounded-full bg-tint px-1 align-[2px] text-[11px] font-semibold text-accent hover:bg-accent hover:text-on-accent"
                >
                  {citation.number}
                </button>
              );
            },
            img: () => null,
            table: ({ children }) => (
              <div className="my-3 overflow-x-auto rounded-xl border border-line">
                <table>{children}</table>
              </div>
            ),
          }}
        >
          {evidence ? lesson + rest.replace(solution ? /\[(1)\]/ : /\[(\d{1,2})\](?!\()/g, "[$1](#source-$1)") : text}
        </Markdown>
      </div>
      {evidence?.confidence === "low" && (
        <p className="mt-2 text-sm text-warn">
          {evidence.partial
            ? "This is related information, not a direct answer."
            : "Check the source before relying on this answer."}
        </p>
      )}
      <Choices evidence={evidence} onAsk={onAsk} />
      {evidence?.for_gemini && <AskGemini text={evidence.for_gemini} question={evidence.gemini_question} />}
      {(citations.length > 0 || evidence?.intent === "tutor") && (
        <div className="rise mt-3 flex flex-wrap items-center gap-2">
          <Sources citations={citations} onOpen={onOpen} />
          <CopyButton text={solution ? text.replace(" [1]", "") : lesson + rest.replace(/\s*\[\d{1,2}\]/g, "")} />
        </div>
      )}
    </div>
  );
}

function Choices({ evidence, onAsk }: Pick<Props, "evidence" | "onAsk">) {
  if (!evidence || evidence.suggestions.length === 0 || !onAsk) return null;
  return (
    <div className="mt-3 flex flex-wrap gap-2">
      {evidence.suggestions.map((choice) => (
        <button
          key={choice}
          onClick={() => onAsk(choice)}
          className="press rounded-full border border-line px-3.5 py-1.5 text-sm hover:border-accent hover:text-accent"
        >
          {choice}
        </button>
      ))}
    </div>
  );
}

function Sources({ citations, onOpen }: Pick<Props, "onOpen"> & { citations: Citation[] }) {
  return citations.map((citation) => (
    <button
      key={citation.number}
      onClick={() => onOpen(citation)}
      className="press flex max-w-full items-center gap-2 rounded-lg border border-line px-2.5 py-1.5 text-left text-[13px] hover:border-accent"
    >
      <FileText size={14} className="shrink-0 text-accent" aria-hidden />
      <span className="truncate">{citation.document_name}</span>
      <span className="shrink-0 text-soft">{citation.live ? (citation.source_url?.startsWith("/") ? "open" : "website") : `p. ${citation.page}`}</span>
    </button>
  ));
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // The browser refused. The text can still be selected.
    }
  }
  return (
    <button
      onClick={() => void copy()}
      aria-label={copied ? "Copied" : "Copy answer"}
      title={copied ? "Copied" : "Copy answer"}
      className="press rounded-lg p-1.5 text-soft hover:bg-hover hover:text-ink"
    >
      {copied ? <Check size={15} className="text-good" /> : <Copy size={15} />}
    </button>
  );
}
