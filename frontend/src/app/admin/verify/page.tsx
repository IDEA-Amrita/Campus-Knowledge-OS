import type { Metadata } from "next";
import { AppShell } from "@/components/layout/AppShell";
import { Queue } from "@/components/notices/Queue";

export const metadata: Metadata = { title: "Manage notices" };

export default function VerifyPage() {
  return (
    <AppShell roles={["department_admin", "platform_admin"]}>
      <Queue />
    </AppShell>
  );
}
