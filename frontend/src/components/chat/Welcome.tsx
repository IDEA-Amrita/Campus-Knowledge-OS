"use client";

import { ArrowUp } from "lucide-react";
import { useRef, useState } from "react";
import { useAuth } from "@/lib/auth";

const examples = [
  "Which days do I have lab classes?",
  "How many credits is Design and Analysis of Algorithms?",
  "What are the prerequisites for Operating Systems?",
  "When do my mid-term exams start?",
];

export function Welcome() {
  const { user } = useAuth();
  const [question, setQuestion] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);

  return (
    <div className="mx-auto flex min-h-full w-full max-w-2xl flex-col justify-center px-4 pb-16 pt-6">
      <h1 className="text-balance text-center text-[28px] font-semibold leading-tight tracking-tight">
        What do you want to know{user ? `, ${user.full_name}` : ""}?
      </h1>
      <div className="mt-7 rounded-2xl border border-line bg-raised p-2 shadow-sm focus-within:border-accent">
        <textarea
          ref={box}
          rows={2}
          aria-label="Your question"
          placeholder="Ask about courses, notices, exams or campus life"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          className="field-sizing-content block max-h-52 w-full resize-none bg-transparent px-2.5 py-2 text-[15px] leading-relaxed placeholder:text-soft focus:outline-none"
        />
        <div className="flex items-center justify-between gap-3 pl-2.5">
          <span className="text-xs text-soft">Answers will switch on in the next milestone.</span>
          <button
            disabled
            aria-label="Send"
            title="Answers are not switched on yet"
            className="grid size-9 shrink-0 place-items-center rounded-xl bg-accent text-on-accent disabled:opacity-40"
          >
            <ArrowUp size={18} />
          </button>
        </div>
      </div>
      <ul className="mt-5">
        {examples.map((example) => (
          <li key={example} className="border-b border-line last:border-0">
            <button
              onClick={() => {
                setQuestion(example);
                box.current?.focus();
              }}
              className="w-full rounded-lg px-2.5 py-3 text-left text-[15px] text-soft transition-colors hover:bg-hover hover:text-ink"
            >
              {example}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
