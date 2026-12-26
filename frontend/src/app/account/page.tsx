import type { Metadata } from "next";
import { Account } from "@/components/account/Account";
import { AppShell } from "@/components/layout/AppShell";

export const metadata: Metadata = { title: "Your account" };

export default function AccountPage() {
  return (
    <AppShell>
      <Account />
    </AppShell>
  );
}
