import type { Metadata } from "next";
import { AppShell } from "@/components/layout/AppShell";
import { Timetables } from "@/components/timetables/Timetables";

export const metadata: Metadata = { title: "Timetables" };

export default function TimetablesPage() {
  return (
    <AppShell>
      <Timetables />
    </AppShell>
  );
}
