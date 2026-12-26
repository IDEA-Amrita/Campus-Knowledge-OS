import type { Metadata } from "next";
import { ClassUpdates } from "@/components/classes/ClassUpdates";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Class updates" };

export default function ClassPage() {
  return (
    <AppShell>
      <ClassUpdates />
    </AppShell>
  );
}
