import type { Metadata } from "next";
import { Audit } from "@/components/admin/Audit";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Audit log" };

export default function AuditPage() {
  return (
    <AppShell roles={["platform_admin"]}>
      <Audit />
    </AppShell>
  );
}
