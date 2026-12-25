import type { Metadata } from "next";
import { Explorer } from "@/components/curriculum/Explorer";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Curriculum" };

export default function CurriculumPage() {
  return (
    <AppShell>
      <Explorer />
    </AppShell>
  );
}
