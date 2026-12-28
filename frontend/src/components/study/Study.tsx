"use client";

import { LoaderCircle, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { PagePreview, type Source } from "@/components/chat/PagePreview";
import { SectionChoice } from "@/components/classes/SectionChoice";
import { AddTest } from "@/components/study/AddTest";
import { Desk } from "@/components/study/Desk";
import { Plan } from "@/components/study/Plan";
import { Tests } from "@/components/study/Tests";
import { api } from "@/lib/api";
import { inDays } from "@/lib/dates";
import { useConversation } from "@/lib/useConversation";
import type { StudyBoard, StudyStep } from "@/types/api";

/** What is ahead, the plan until then, and a desk to study each topic at. */
export function Study() {
  const [board, setBoard] = useState<StudyBoard | null>(null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  const [only, setOnly] = useState<string | null>(null);
  const [chosen, setChosen] = useState<StudyStep | null>(null);
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [source, setSource] = useState<Source | null>(null);
  const reload = useCallback(() => setTurn((count) => count + 1), []);
  const closeSource = useCallback(() => setSource(null), []);
  // "I finished joins" in the conversation changes the plan too.
  const chat = useConversation(reload);

  useEffect(() => {
    const loading = new AbortController();
    api<StudyBoard>("/study", { signal: loading.signal })
      .then((found) => {
        setBoard(found);
        setError("");
      })
      .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    return () => loading.abort();
  }, [turn]);

  async function tick(step: StudyStep, done: boolean) {
    setSaving(true);
    setError("");
    try {
      setBoard(await api<StudyBoard>("/study/parts", { method: "PUT", body: JSON.stringify({ ...step, done }) }));
    } catch (problem) {
      setError((problem as Error).message);
    }
    setSaving(false);
  }

  if (!board) {
    return error ? (
      <p role="alert" className="p-8 text-bad">
        {error}
      </p>
    ) : (
      <LoaderCircle className="mx-auto mt-24 animate-spin text-soft" aria-label="Loading" />
    );
  }

  // The desk shows the first topic of the test that was chosen.
  const choose = (key: string | null) => {
    setOnly(key);
    setChosen(null);
  };
  const exists = (step: StudyStep | null) => {
    const task = step && board.tasks.find((item) => item.key === step.task);
    return Boolean(task && (step.part === null || task.parts.some((part) => part.key === step.part)));
  };
  const selected = board.tasks.some((task) => task.key === only) ? only : null;
  const first = board.days.flatMap((day) => day.steps).find((step) => !selected || step.task === selected);
  const step = exists(chosen) ? chosen : (first ?? null);
  const task = step && board.tasks.find((item) => item.key === step.task);
  const opened = exists(chosen);
  const tests = board.tasks.filter((item) => item.kind !== "assignment");
  const next = tests[0] ?? board.tasks[0];

  return (
    <div className="flex h-full">
      <div className={`relative min-w-0 flex-1 overflow-y-auto lg:block lg:max-w-[30rem] xl:max-w-[34rem] ${opened ? "hidden" : ""}`}>
        <div className="mx-auto max-w-2xl px-4 py-8 md:px-6">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h1 className="text-2xl font-semibold tracking-tight">Study</h1>
              <p className="mt-1 text-[15px] text-soft">
                {next
                  ? `${tests.length === 1 ? "1 test" : `${tests.length} tests`} ahead. Next: ${next.subject}, ${inDays(next.due).toLowerCase()}.`
                  : "Your tests, a plan until then, and past questions with answers."}
              </p>
            </div>
            <button
              onClick={() => setAdding(!adding)}
              aria-expanded={adding}
              className="press flex h-9 shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 text-sm hover:border-accent hover:text-accent"
            >
              <Plus size={16} aria-hidden /> Add a test
            </button>
          </div>
          {board.needs_section && (
            <div className="mt-5 flex flex-wrap items-center gap-3 rounded-xl border border-warn/40 bg-warn/8 p-4 text-sm">
              <span>Which section are you in? You see its tests once you choose.</span>
              <SectionChoice onSaved={reload} />
            </div>
          )}
          {adding && (
            <AddTest
              onCancel={() => setAdding(false)}
              onAdded={() => {
                setAdding(false);
                reload();
              }}
            />
          )}
          {error && (
            <p role="alert" className="mt-4 text-sm text-bad">
              {error}
            </p>
          )}
          {board.tasks.length === 0 ? (
            <div className="mt-8 rounded-xl border border-line p-5 text-[15px] leading-relaxed">
              <p className="font-medium">No test is posted for your class.</p>
              <p className="mt-1 text-soft">
                Add one that you know of and I&apos;ll plan the days until then. Only you will see it. You can also practise
                with the <Link href="/papers" className="text-accent hover:underline">question papers</Link>.
              </p>
            </div>
          ) : (
            <>
              <Tests tasks={board.tasks} only={selected} onOnly={choose} onChanged={reload} />
              <Plan board={board} only={selected} open={step} saving={saving} onOpen={setChosen} onTick={tick} />
            </>
          )}
        </div>
      </div>
      <Desk
        key={step ? `${step.task}|${step.part}` : "none"}
        step={step}
        task={task ?? null}
        opened={opened}
        chat={chat}
        saving={saving}
        onBack={() => setChosen(null)}
        onStay={() => setChosen(step)}
        onTick={tick}
        onSource={setSource}
      />
      {source && (
        <div className="fixed inset-0 z-30 flex justify-end bg-black/40 [&>aside]:lg:w-[min(42rem,60vw)]">
          <PagePreview key={`${source.document_id}-${source.page}`} source={source} onClose={closeSource} />
        </div>
      )}
    </div>
  );
}
