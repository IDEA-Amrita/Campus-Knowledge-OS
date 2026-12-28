import type { StudyPart, StudyTask } from "@/types/api";

/** A topic as it was typed, with a capital, and short forms such as DP and SQL in capitals. */
export function topicName({ name }: StudyPart): string {
  const words = name.replace(/\b(?:[b-df-hj-np-tv-xz]{2,4}|er|cpu|bcnf)\b/g, (word) => word.toUpperCase());
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** What to do on the last day before a test. */
export function lastDay(task: StudyTask): string {
  if (task.kind === "assignment") return `Finish and check ${task.title}`;
  return task.course ? "Revise and solve a full paper" : `Revise for ${task.title}`;
}
