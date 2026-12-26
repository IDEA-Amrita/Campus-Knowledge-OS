import type { ExamKind } from "@/types/api";

export const EXAMS: Record<ExamKind, string> = {
  mid_semester: "Mid semester",
  end_semester: "End semester",
  supplementary: "Supplementary",
  model: "Model paper",
  other: "Other exam",
};
