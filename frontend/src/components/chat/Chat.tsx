"use client";

import { LoaderCircle } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Composer } from "@/components/chat/Composer";
import { PagePreview, type Source } from "@/components/chat/PagePreview";
import { Thread } from "@/components/chat/Thread";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useConversation, type Message } from "@/lib/useConversation";

const examples = [
  "Which days does CSE B semester 4 have labs?",
  "How many credits is Design and Analysis of Algorithms?",
  "When are the midterm exams of the 2025 CSE batch?",
  "What should I bring to the hostel?",
];

export function Chat() {
  const { user } = useAuth();
  const address = useSearchParams();
  const wanted = address.get("c");
  // A link from another page can bring a question. The reader sends it.
  const [draft, setDraft] = useState(address.get("q")?.slice(0, 500) ?? "");
  const [loading, setLoading] = useState(Boolean(wanted));
  const [source, setSource] = useState<Source | null>(null);
  const shown = useRef<string | null>(null);
  const chat = useConversation((id) => {
    if (shown.current === id) return;
    shown.current = id;
    window.history.replaceState(null, "", `/assistant?c=${id}`);
  });
  const { messages, status, writing, busy, error, open: show, fail } = chat;
  const box = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const closeSource = useCallback(() => setSource(null), []);

  // Open the conversation in the address, or start a new one.
  useEffect(() => {
    if (shown.current === wanted) return;
    shown.current = wanted;
    following.current = true;
    const opening = new AbortController();
    const open = async () => {
      show(wanted, []);
      setSource(null);
      setLoading(Boolean(wanted));
      if (!wanted) return box.current?.focus();
      try {
        const found = await api<{ messages: Message[] }>(`/chat/conversations/${wanted}`, { signal: opening.signal });
        show(wanted, found.messages);
      } catch (problem) {
        if (!opening.signal.aborted) fail((problem as Error).message);
      }
      if (!opening.signal.aborted) setLoading(false);
    };
    void open();
    return () => {
      opening.abort();
      // Development mode runs effects twice; the second run must load again.
      if (shown.current === wanted) shown.current = null;
    };
  }, [wanted, show, fail]);

  // Follow the answer, unless the reader has scrolled up.
  useEffect(() => {
    const view = scroller.current;
    if (view && following.current) view.scrollTop = view.scrollHeight;
  }, [messages, writing, status, error]);

  async function send(question = draft) {
    const text = question.trim();
    if (!text || chat.busy) return;
    following.current = true;
    setDraft("");
    // A question that was not saved goes back to the box.
    if (!(await chat.send(text))) setDraft((now) => now || text);
  }

  const composer = (
    <Composer
      box={box}
      value={draft}
      onChange={setDraft}
      busy={busy}
      onSend={() => void send()}
      onStop={chat.stop}
    />
  );
  const problem = error && (
    <p role="alert" className="rise mb-3 text-sm text-bad">
      {error}
    </p>
  );

  if (loading) {
    return <LoaderCircle className="mx-auto mt-24 animate-spin text-soft" aria-label="Loading conversation" />;
  }
  if (!messages.length) {
    return (
      <div className="rise mx-auto flex min-h-full w-full max-w-2xl flex-col justify-center px-4 pb-16 pt-6">
        <h1 className="mb-7 text-balance text-center text-[28px] font-semibold leading-tight tracking-tight">
          What do you want to know{user ? `, ${user.full_name}` : ""}?
        </h1>
        {problem}
        {composer}
        <ul className="mt-5">
          {examples.map((example) => (
            <li key={example} className="border-b border-line last:border-0">
              <button
                onClick={() => void send(example)}
                className="press w-full rounded-lg px-2.5 py-3 text-left text-[15px] text-soft hover:bg-hover hover:text-ink"
              >
                {example}
              </button>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  return (
    <div className="flex h-full">
      <div className="flex min-w-0 flex-1 flex-col">
        <div
          ref={scroller}
          onScroll={(event) => {
            const view = event.currentTarget;
            following.current = view.scrollHeight - view.scrollTop - view.clientHeight < 80;
          }}
          className="min-h-0 flex-1 overflow-y-auto"
        >
          <div className="mx-auto w-full max-w-3xl space-y-7 px-4 pb-8 pt-8" aria-live="polite" aria-busy={busy}>
            <Thread chat={chat} onOpen={setSource} onAsk={(choice) => void send(choice)} />
          </div>
        </div>
        <div className="mx-auto w-full max-w-3xl px-4 pb-4">
          {problem}
          {composer}
          <p className="mt-2 text-center text-xs text-soft">
            Campus facts come from campus documents, lessons are written by AI. Check anything important.
          </p>
        </div>
      </div>
      {source && <PagePreview key={`${source.document_id}-${source.page}`} source={source} onClose={closeSource} />}
    </div>
  );
}
