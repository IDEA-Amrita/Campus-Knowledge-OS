import type { Metadata } from "next";
import { GpaCalculator } from "@/components/gpa/GpaCalculator";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "GPA calculator" };

export default function GpaPage() {
  return (
    <AppShell>
      <GpaCalculator />
    </AppShell>
  );
}
