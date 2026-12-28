"use client";

import { ArrowLeft, Check, LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Composer } from "@/components/chat/Composer";
import type { Source } from "@/components/chat/PagePreview";
import { Thread } from "@/components/chat/Thread";
import { Printed } from "@/components/papers/Printed";
import { PastQuestion } from "@/components/study/PastQuestion";
import { AskGemini } from "@/components/AskGemini";
import { api } from "@/lib/api";
import { inDays } from "@/lib/dates";
import { lastDay, topicName } from "@/lib/study";
import type { Conversation } from "@/lib/useConversation";
import type { PaperQuestion, Practice, StudyStep, StudyTask } from "@/types/api";

interface Props {
  step: StudyStep | null;
  task: StudyTask | null;
  /** On a phone the desk takes the place of the plan once a topic is chosen. */
  opened: boolean;
  chat: Conversation;
  saving: boolean;
  onBack: () => void;
  /** Keeps this topic open when the plan changes under it. */
  onStay: () => void;
  onTick: (step: StudyStep, done: boolean) => Promise<void>;
  onSource: (source: Source) => void;
}

const LEARNS = /\b(?:teach|explain|solve|quiz|what is|define|example|difference)\b/i;
const POINTS_AT_IT = /\b(?:it|its|this|that|these|those|topic)\b/i;

/** One topic: past questions with answers, and the assistant beside them. */
export function Desk({ step, task, opened, chat, saving, onBack, onStay, onTick, onSource }: Props) {
  const part = task?.parts.find((item) => item.key === step?.part) ?? null;
  // Without a course there are no papers to look in.
  const practises = Boolean(task?.course) && task?.kind !== "assignment";
  const [tab, setTab] = useState<"questions" | "ask">(practises ? "questions" : "ask");
  const [draft, setDraft] = useState("");
  const [printed, setPrinted] = useState<PaperQuestion | null>(null);
  const [asked, setAsked] = useState(false);
  const [failed, setFailed] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const topic = part ? (part.name.startsWith("Unit ") ? part.covers.slice(0, 3).join(", ") : part.name) : null;
  const course = task?.course;
  const about = [topic, course].filter(Boolean).join(" in ");

  // The last question goes to the top, so its answer is read from the beginning.
  const last = chat.messages.findLast((message) => message.role === "user")?.id;
  useEffect(() => {
    if (tab !== "ask" || !last) return;
    const mine = scroller.current?.querySelectorAll("[data-mine]");
    mine?.[mine.length - 1]?.scrollIntoView({ block: "start" });
  }, [tab, last]);

  async function send(question = draft) {
    let text = question.trim();
    if (!text || chat.busy) return;
    // "Explain this" says nothing to the assistant before the topic was named once.
    if (!asked && topic && POINTS_AT_IT.test(text) && !text.toLowerCase().includes(topic.toLowerCase())) text += ` (${about})`;
    onStay();
    setAsked(true);
    setDraft("");
    setTab("ask");
    if (await chat.send(text)) return;
    setDraft((now) => now || text);
    setFailed(text);
  }

  const starters = [
    ...(about ? [`Teach me ${about}`] : []),
    ...(topic && course ? [`Quiz me on ${about}`] : []),
    ...(course ? [`Which topics are asked most in ${course}?`] : []),
    "Which evaluations are coming up?",
  ];
  const heading = part ? topicName(part) : task ? lastDay(task) : "Ask while you study";

  return (
    <section aria-label={heading} className={`min-w-0 flex-1 flex-col lg:flex lg:border-l lg:border-line ${opened ? "flex" : "hidden"}`}>
      <header className="mx-auto w-full max-w-3xl px-4 pt-5 md:px-6 lg:pt-8">
        <button onClick={onBack} className="press -ml-2 mb-2 flex items-center gap-1.5 rounded-lg px-2 py-1 text-sm text-soft hover:bg-hover lg:hidden">
          <ArrowLeft size={16} aria-hidden /> Your plan
        </button>
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            {task && (
              <p className="text-sm text-soft">
                {task.subject}, {task.kind === "exam" ? "exam" : task.title}, {inDays(task.due).toLowerCase()}
              </p>
            )}
            <h2 className="mt-0.5 text-xl font-semibold tracking-tight">{heading}</h2>
            {part && part.covers.length > 0 && (
              <p className="mt-1 text-sm leading-relaxed text-soft">
                {part.unit && !part.name.startsWith("Unit ") ? `Syllabus unit ${part.unit}: ` : ""}
                {part.covers.join(", ")}
              </p>
            )}
          </div>
          {step && part && (
            <button
              disabled={saving}
              aria-pressed={part.done}
              onClick={() => {
                onStay();
                void onTick(step, !part.done);
              }}
              className={`press flex h-9 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium ${part.done ? "bg-tint text-accent" : "bg-accent text-on-accent hover:bg-accent-strong"}`}
            >
              <Check size={16} aria-hidden /> {part.done ? "Finished" : "Mark finished"}
            </button>
          )}
        </div>
        {step && practises && (
          <div role="group" aria-label="What to show" className="mt-4 flex w-fit rounded-lg bg-rail p-1 text-sm">
            {(["questions", "ask"] as const).map((name) => (
              <button key={name} aria-pressed={tab === name} onClick={() => setTab(name)} className={`press rounded-md px-3 py-1 ${tab === name ? "bg-raised font-medium shadow-sm" : "text-soft"}`}>
                {name === "questions" ? (part ? "Past questions" : "Full paper") : "Ask and learn"}
              </button>
            ))}
          </div>
        )}
      </header>
      <div ref={scroller} className="relative min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl px-4 pb-8 pt-4 md:px-6">
          {/* Hidden and not removed, so opened answers stay. */}
          {step && practises && (
            <div hidden={tab !== "questions"}>
              <Questions step={step} course={course ?? null} onPrinted={setPrinted} />
            </div>
          )}
          <div hidden={tab !== "ask"} className="space-y-7" aria-live="polite" aria-busy={chat.busy}>
            {chat.messages.length === 0 && !chat.busy && (
              <ul className="rise">
                {starters.map((text) => (
                  <li key={text} className="border-b border-line last:border-0">
                    <button onClick={() => void send(text)} className="press w-full rounded-lg px-2.5 py-3 text-left text-[15px] text-soft hover:bg-hover hover:text-ink">
                      {text}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <Thread chat={chat} onOpen={onSource} onAsk={(choice) => void send(choice)} />
            {chat.messages.length > 0 && !chat.busy && !asked && about && (
              <button onClick={() => void send(starters[0])} className="press rounded-full border border-line px-3.5 py-1.5 text-sm hover:border-accent hover:text-accent">
                {starters[0]}
              </button>
            )}
            {/* Room to bring a short last answer to the top. */}
            {last && <div className="h-[45vh]" aria-hidden />}
          </div>
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4 md:px-6">
        {chat.error && (
          <p role="alert" className="rise mb-3 text-sm text-bad">
            {chat.error}
          </p>
        )}
        {/* Only for a lesson: what is coming up or finished is known here alone. */}
        {chat.error && LEARNS.test(failed) && (
          <div className="mb-3">
            <AskGemini key={failed} text={failed} />
          </div>
        )}
        <Composer
          box={box}
          value={draft}
          onChange={setDraft}
          busy={chat.busy}
          onSend={() => void send()}
          onStop={chat.stop}
          placeholder={topic ? "Ask about this topic, or tell me what you finished" : "Ask about your tests or any topic"}
        />
      </div>
      {printed && <Printed key={printed.id} question={printed} onClose={() => setPrinted(null)} />}
    </section>
  );
}

function Questions({ step, course, onPrinted }: { step: StudyStep; course: string | null; onPrinted: (question: PaperQuestion) => void }) {
  const [found, setFound] = useState<Practice | null>(null);
  const [error, setError] = useState("");
  const { task, part } = step;

  useEffect(() => {
    const loading = new AbortController();
    const asked = new URLSearchParams({ task, ...(part === null ? {} : { part }) });
    api<Practice>(`/study/questions?${asked}`, { signal: loading.signal })
      .then(setFound)
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [task, part]);

  if (error) {
    return (
      <p role="alert" className="text-bad">
        {error}
      </p>
    );
  }
  if (!found) return <LoaderCircle className="mt-6 animate-spin text-soft" aria-label="Loading questions" />;
  if (!found.items.length) {
    return (
      <p className="text-[15px] leading-relaxed text-soft">
        {course ? `No past paper of ${course} has ${part === null ? "been added yet" : "a question on this topic"}.` : "This has no course, so no past questions can be found for it."}{" "}
        Ask to be taught the topic below, or look through all <Link href="/papers" className="text-accent hover:underline">question papers</Link>.
      </p>
    );
  }
  return (
    <>
      {found.paper && <p className="text-sm leading-relaxed text-soft">{found.paper}. Solve it in one go, then check your answers.</p>}
      <ol className="mt-1 divide-y divide-line">
        {found.items.map((question) => (
          <PastQuestion key={question.id} question={question} inPaper={Boolean(found.paper)} onPrinted={() => onPrinted(question)} />
        ))}
      </ol>
    </>
  );
}
