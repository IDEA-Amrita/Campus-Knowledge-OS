import type { Metadata } from "next";
import { Welcome } from "@/components/chat/Welcome";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Assistant" };

export default function AssistantPage() {
  return (
    <AppShell>
      <Welcome />
    </AppShell>
  );
}
