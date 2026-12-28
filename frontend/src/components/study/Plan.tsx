import { Check, ChevronRight, Flag } from "lucide-react";
import { clock, inDays, weekday } from "@/lib/dates";
import { lastDay, topicName } from "@/lib/study";
import type { StudyBoard, StudyStep, StudyTask } from "@/types/api";

interface Props {
  board: StudyBoard;
  only: string | null;
  open: StudyStep | null;
  saving: boolean;
  onOpen: (step: StudyStep) => void;
  onTick: (step: StudyStep, done: boolean) => Promise<void>;
}

/** Each day until the last test: what to study, and what is due. */
export function Plan({ board, only, open, saving, onOpen, onTick }: Props) {
  const tasks = board.tasks.filter((task) => !only || task.key === only);
  const steps = new Map(board.days.map((day) => [day.day, day.steps.filter((step) => !only || step.task === only)]));
  const days = [...new Set([...steps.keys(), ...tasks.map((task) => task.due)])].sort();
  const finished = tasks.flatMap((task) => task.parts.filter((part) => part.done).map((part) => ({ task, part })));
  const row = (step: StudyStep, task: StudyTask) => {
    const part = task.parts.find((item) => item.key === step.part);
    const active = open?.task === step.task && open.part === step.part;
    const name = part ? topicName(part) : lastDay(task);
    const label = part?.name.startsWith("Unit ") && part.covers.length ? `${part.name}: ${part.covers.join(", ")}` : name;
    return (
      <li key={`${step.task}|${step.part}`} className={`flex items-start rounded-lg ${active ? "bg-tint" : "hover:bg-hover"}`}>
        {part ? (
          <button
            role="checkbox"
            aria-checked={part.done}
            aria-label={`${part.name} is finished`}
            disabled={saving}
            onClick={() => void onTick(step, !part.done)}
            className="press group p-2.5"
          >
            <span className={`grid size-[18px] place-items-center rounded-full border ${part.done ? "border-accent bg-accent text-on-accent" : "border-soft text-transparent group-hover:border-accent group-hover:text-accent"}`}>
              <Check size={12} strokeWidth={3} aria-hidden />
            </span>
          </button>
        ) : (
          <span className="w-[38px]" />
        )}
        <button onClick={() => onOpen(step)} aria-current={active || undefined} className="flex min-w-0 flex-1 items-center gap-2 py-2 pr-2.5 text-left">
          <span className="min-w-0 flex-1">
            <span className={`line-clamp-2 text-[15px] leading-snug ${part?.done ? "text-soft line-through" : ""}`}>{label}</span>
            <span className="block truncate text-[13px] text-soft">{task.subject}</span>
          </span>
          <ChevronRight size={16} className="shrink-0 text-soft" aria-hidden />
        </button>
      </li>
    );
  };

  return (
    <section aria-label="Your plan" className="mt-8">
      <h2 className="text-sm font-medium text-soft">Your plan</h2>
      {board.moved.length > 0 && (
        <p className="mt-2 rounded-lg bg-warn/8 px-3 py-2 text-sm leading-relaxed">
          Not ticked in time, so moved to the days from today: {board.moved.slice(0, 4).join(", ")}
          {board.moved.length > 4 && ` and ${board.moved.length - 4} more`}.
        </p>
      )}
      <ol className="mt-3 space-y-5">
        {days.map((day) => {
          const doing = steps.get(day) ?? [];
          const due = tasks.filter((task) => task.due === day);
          if (!doing.length && !due.length) return null;
          return (
            <li key={day}>
              <h3 className="flex items-baseline gap-2 text-sm">
                <span className="font-medium">{day === board.today ? "Today" : weekday(day)}</span>
                {day !== board.today && <span className="text-soft">{inDays(day).toLowerCase()}</span>}
              </h3>
              {due.map((task) => (
                <p key={task.key} className="mt-1.5 flex items-start gap-2.5 rounded-lg border border-accent/30 px-2.5 py-2 text-sm">
                  <Flag size={15} className="mt-0.5 shrink-0 text-accent" aria-hidden />
                  <span>
                    <span className="font-medium">{task.subject}</span>, {task.kind === "exam" ? "exam" : task.title}
                    <span className="text-soft">{[clock(task.at), task.venue].filter(Boolean).map((text) => `, ${text}`)}</span>
                  </span>
                </p>
              ))}
              <ul className="mt-1.5 grid gap-0.5">
                {doing.map((step) => {
                  const task = board.tasks.find((item) => item.key === step.task);
                  return task && row(step, task);
                })}
              </ul>
            </li>
          );
        })}
      </ol>
      {finished.length > 0 && (
        <details className="mt-6">
          <summary className="cursor-pointer text-sm text-soft">Finished ({finished.length})</summary>
          <ul className="mt-1.5 grid gap-0.5">{finished.map(({ task, part }) => row({ task: task.key, part: part.key }, task))}</ul>
        </details>
      )}
    </section>
  );
}
