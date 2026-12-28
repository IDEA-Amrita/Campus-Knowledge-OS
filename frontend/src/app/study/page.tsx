import type { Metadata } from "next";
import { AppShell } from "@/components/layout/AppShell";
import { Study } from "@/components/study/Study";

export const metadata: Metadata = { title: "Study" };

export default function StudyPage() {
  return (
    <AppShell roles={["student"]}>
      <Study />
    </AppShell>
  );
}
