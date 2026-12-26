import type { ClassUpdate, UpdateKind } from "@/types/api";

export const field =
  "mt-1.5 h-10 w-full rounded-lg border border-line bg-raised px-3 text-sm font-normal hover:border-soft focus:border-accent focus:outline-none";
export const primary =
  "press flex h-10 items-center gap-2 rounded-lg bg-accent px-4 text-sm font-medium text-on-accent hover:bg-accent-strong disabled:opacity-60";
export const plain = "press h-10 rounded-lg border border-line px-4 text-sm hover:bg-hover";

export const KINDS: Record<UpdateKind, string> = {
  evaluation: "Evaluation or test",
  assignment: "Assignment",
  class_change: "Change of a class",
  other: "Other",
};

export const className = (item: Pick<ClassUpdate, "department_code" | "section" | "batch_year">) =>
  `${item.department_code}${item.section ? ` ${item.section}` : ", all sections"}, ${item.batch_year} batch`;
