import type { Metadata } from "next";
import { AppShell } from "@/components/layout/AppShell";
import { Papers } from "@/components/papers/Papers";

export const metadata: Metadata = { title: "Question papers" };

export default function PapersPage() {
  return (
    <AppShell>
      <Papers />
    </AppShell>
  );
}
