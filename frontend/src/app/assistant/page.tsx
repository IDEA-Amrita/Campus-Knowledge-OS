import type { Metadata } from "next";
import { Suspense } from "react";
import { Chat } from "@/components/chat/Chat";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Assistant" };

export default function AssistantPage() {
  return (
    <AppShell>
      <Suspense>
        <Chat />
      </Suspense>
    </AppShell>
  );
}
