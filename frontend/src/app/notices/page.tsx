import type { Metadata } from "next";
import { AppShell } from "@/components/layout/AppShell";
import { Feed } from "@/components/notices/Feed";

export const metadata: Metadata = { title: "Notices" };

export default function NoticesPage() {
  return (
    <AppShell>
      <Feed />
    </AppShell>
  );
}
