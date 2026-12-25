import type { Metadata } from "next";
import { AppShell } from "@/components/layout/AppShell";
import { Detail } from "@/components/notices/Detail";

export const metadata: Metadata = { title: "Notice" };

export default async function NoticePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <AppShell>
      <Detail key={id} id={id} />
    </AppShell>
  );
}
