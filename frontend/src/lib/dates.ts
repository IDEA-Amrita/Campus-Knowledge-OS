const DAY = 86_400_000;

/** "2026-10-23" as a local day. new Date() would read it as midnight in London. */
function local(day: string): Date {
  const [year = 0, month = 1, date = 1] = day.split("-").map(Number);
  return new Date(year, month - 1, date);
}

export function longDate(day: string): string {
  return local(day).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });
}

export function weekday(day: string): string {
  return local(day).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
}

export function clock(time: string | null): string {
  if (!time) return "";
  const [hour = 0, minute = 0] = time.split(":").map(Number);
  return new Date(2000, 0, 1, hour, minute).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
}

export function deadline(day: string, time: string | null): string {
  return [longDate(day), clock(time)].filter(Boolean).join(", ");
}

export function daysUntil(day: string): number {
  const now = new Date();
  return Math.round((local(day).getTime() - new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()) / DAY);
}

export function inDays(day: string): string {
  const left = daysUntil(day);
  if (left < 0) return "Closed";
  return left === 0 ? "Today" : left === 1 ? "Tomorrow" : `In ${left} days`;
}

/** The value a datetime-local field expects. */
export function fieldValue(date: Date): string {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/** Some days before a deadline, at nine in the morning. */
export function morningBefore(day: string, days: number): Date {
  const date = local(day);
  date.setDate(date.getDate() - days);
  date.setHours(9);
  return date;
}
