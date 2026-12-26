import type { Metadata } from "next";
import { Documents } from "@/components/admin/Documents";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Documents" };

export default function AdminPage() {
  return (
    <AppShell roles={["faculty", "department_admin", "platform_admin"]}>
      <Documents />
    </AppShell>
  );
}
