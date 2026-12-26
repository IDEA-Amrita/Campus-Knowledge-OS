"use client";

import { Bell, Check, LoaderCircle } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { daysUntil, deadline, fieldValue, morningBefore } from "@/lib/dates";
import { announceCounts } from "@/lib/useCounts";
import type { NoticeAction } from "@/types/api";

/** Nothing is saved until the reader chooses a time and confirms it. */
export function RemindMe({ noticeId, action }: { noticeId: string; action: NoticeAction }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [time, setTime] = useState("");
  const [opened, setOpened] = useState(0);
  const [state, setState] = useState<"idle" | "busy" | "saved">("idle");
  const [error, setError] = useState("");
  const day = action.deadline;
  if (!day || daysUntil(day) < 0) return null;

  const choices = [
    { name: "That morning", date: morningBefore(day, 0) },
    { name: "1 day before", date: morningBefore(day, 1) },
    { name: "3 days before", date: morningBefore(day, 3) },
    { name: "1 week before", date: morningBefore(day, 7) },
  ];

  function open() {
    const now = Date.now();
    const usual = [1, 0].map((days) => morningBefore(day!, days)).find((date) => date.getTime() > now);
    setTime(fieldValue(usual ?? new Date(now + 3_600_000)));
    setOpened(now);
    setError("");
    dialog.current?.showModal();
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setState("busy");
    try {
      const body = { action_id: action.id, remind_at: new Date(time).toISOString(), confirmed_by_user: true };
      await api(`/notices/${noticeId}/reminders`, { method: "POST", body: JSON.stringify(body) });
      setState("saved");
      dialog.current?.close();
      announceCounts();
    } catch (problem) {
      setError((problem as Error).message);
      setState("idle");
    }
  }

  return (
    <>
      <button
        onClick={open}
        disabled={state === "saved"}
        className="press flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-sm hover:border-accent hover:text-accent disabled:border-transparent disabled:text-good"
      >
        {state === "saved" ? <Check size={15} /> : <Bell size={15} />}
        {state === "saved" ? "Reminder set" : "Remind me"}
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={`remind-${action.id}`}
        className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-2xl border border-line bg-raised p-5 text-ink backdrop:bg-black/45"
      >
        <form onSubmit={(event) => void save(event)}>
          <h2 id={`remind-${action.id}`} className="font-semibold">
            When should we remind you?
          </h2>
          <p className="mt-1.5 text-sm text-soft">
            {action.action_description.replace(/\.$/, "")}. Last date {deadline(day, action.deadline_time)}
            {!action.deadline_verified && ", read automatically from the circular"}.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            {choices
              .filter((choice) => choice.date.getTime() > opened)
              .map((choice) => (
                <button
                  key={choice.name}
                  type="button"
                  aria-pressed={time === fieldValue(choice.date)}
                  onClick={() => setTime(fieldValue(choice.date))}
                  className="press rounded-full border border-line px-3 py-1.5 text-sm hover:border-accent aria-pressed:border-accent aria-pressed:bg-tint aria-pressed:text-accent"
                >
                  {choice.name}
                </button>
              ))}
          </div>
          <label className="mt-4 block text-sm font-medium">
            Date and time
            <input
              type="datetime-local"
              required
              value={time}
              onChange={(event) => setTime(event.target.value)}
              className="mt-1.5 h-10 w-full rounded-lg border border-line bg-page px-3 text-sm focus:border-accent focus:outline-none"
            />
          </label>
          <p className="mt-2 text-xs text-soft">Reminders show inside this website. No email is sent.</p>
          {error && (
            <p role="alert" className="mt-3 text-sm text-bad">
              {error}
            </p>
          )}
          <div className="mt-5 flex justify-end gap-2 text-sm">
            <button
              type="button"
              onClick={() => dialog.current?.close()}
              className="press rounded-lg px-3.5 py-2 hover:bg-hover"
            >
              Cancel
            </button>
            <button
              disabled={state === "busy"}
              className="press flex items-center gap-2 rounded-lg bg-accent px-3.5 py-2 font-medium text-on-accent hover:bg-accent-strong disabled:opacity-60"
            >
              {state === "busy" && <LoaderCircle size={15} className="animate-spin" />}
              Save reminder
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
