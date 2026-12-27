import type { Metadata } from "next";
import { Events } from "@/components/events/Events";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Events" };

export default function EventsPage() {
  return (
    <AppShell>
      <Events />
    </AppShell>
  );
}
