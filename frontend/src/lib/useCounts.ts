import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Reminder, Role } from "@/types/api";

const CHANGED = "campus-os.counts";

/** Tells the menu to count again after something was decided or finished. */
export function announceCounts() {
  window.dispatchEvent(new Event(CHANGED));
}

/** What waits for the reader: reminders that are due, and notices to check for administrators. */
export function useCounts(role: Role | undefined, path: string) {
  const [counts, setCounts] = useState({ due: 0, pending: 0 });
  useEffect(() => {
    if (!role) return;
    const loading = new AbortController();
    const signal = loading.signal;
    const load = async () => {
      const manages = role === "department_admin" || role === "platform_admin";
      const [mine, waiting] = await Promise.all([
        api<{ items: Reminder[] }>("/notices/reminders/me", { signal }),
        manages ? api<{ total: number }>("/admin/notices/pending?limit=1", { signal }) : { total: 0 },
      ]);
      if (!signal.aborted) setCounts({ due: mine.items.filter((item) => item.due).length, pending: waiting.total });
    };
    // The numbers are a convenience, so a failure is not worth a message.
    const count = () => void load().catch(() => undefined);
    count();
    const timer = setInterval(() => document.hidden || count(), 60_000);
    window.addEventListener(CHANGED, count);
    return () => {
      loading.abort();
      clearInterval(timer);
      window.removeEventListener(CHANGED, count);
    };
  }, [role, path]);
  return counts;
}
