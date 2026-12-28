"use client";

import { ChevronDown, LoaderCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { AskGemini } from "@/components/AskGemini";
import { Answer } from "@/components/chat/Answer";
import { api, ApiError } from "@/lib/api";
import type { PaperQuestion, WorkedAnswer as Worked } from "@/types/api";

const nothing = () => undefined;
const SLOW = 60_000; // After this the reader needn't wait for us.

function wanted({ marks, text }: PaperQuestion): string {
  return `Solve this exam question${marks ? ` for ${marks} marks` : ""} step by step.\n\n${text}`;
}

/** The answer to a past question. It is written when somebody asks for it. */
export function WorkedAnswer({ question, children }: { question: PaperQuestion; children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<Worked | null>(null);
  const [error, setError] = useState("");
  const [stuck, setStuck] = useState(false);

  useEffect(() => {
    if (!busy) return;
    const timer = setTimeout(() => setStuck(true), SLOW);
    return () => clearTimeout(timer);
  }, [busy]);

  async function load() {
    setBusy(true);
    setError("");
    setStuck(false);
    try {
      setAnswer(await api<Worked>(`/study/solutions/${question.id}`, { method: "POST" }));
      setOpen(true);
      setStuck(false);
    } catch (problem) {
      setError((problem as Error).message);
      // Signing in again or a question that is gone is nothing Gemini can help with.
      setStuck(!(problem instanceof ApiError) || problem.status === 0 || problem.status === 429 || problem.status >= 500);
    }
    setBusy(false);
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button
          onClick={() => (answer ? setOpen(!open) : void load())}
          disabled={busy}
          aria-expanded={open}
          className="press flex h-9 items-center gap-1.5 rounded-lg border border-line px-3 hover:border-accent hover:text-accent disabled:opacity-70"
        >
          {busy ? <LoaderCircle size={15} className="animate-spin" aria-hidden /> : <ChevronDown size={15} className={`transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />}
          {open ? "Hide answer" : "Show answer"}
        </button>
        {children}
      </div>
      {busy && !answer && <p className="working mt-3 w-fit text-sm">Working it out and checking it. This can take a minute or two.</p>}
      {error && (
        <p role="alert" className="mt-3 text-sm text-bad">
          {error}
        </p>
      )}
      {stuck && <AskGemini text={wanted(question)} question={question} />}
      {open && answer && (
        <div className="rise mt-4 rounded-xl bg-rail p-4 md:p-5">
          <Answer text={[...answer.notes, answer.text].join("\n\n")} evidence={null} onOpen={nothing} />
        </div>
      )}
    </>
  );
}
