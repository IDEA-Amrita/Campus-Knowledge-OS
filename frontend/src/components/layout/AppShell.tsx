"use client";

import {
  BadgeCheck,
  BookOpen,
  Calculator,
  CalendarDays,
  CalendarHeart,
  ClipboardList,
  FileQuestion,
  GraduationCap,
  FolderOpen,
  LoaderCircle,
  LogOut,
  Megaphone,
  Menu,
  ScrollText,
  SquarePen,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, useState, type ReactNode } from "react";
import { Conversations } from "@/components/chat/Conversations";
import { Brand } from "@/components/layout/Brand";
import { ThemeSwitch } from "@/components/layout/ThemeSwitch";
import { useAuth } from "@/lib/auth";
import { roleNames } from "@/lib/roles";
import { useCounts } from "@/lib/useCounts";
import type { Role, User } from "@/types/api";

interface Item {
  label: string;
  icon: LucideIcon;
  href: string;
  roles?: Role[];
  /** Which number to show beside it. */
  count?: "due" | "pending";
}
const main: Item[] = [
  { label: "New chat", icon: SquarePen, href: "/assistant" },
  { label: "Study", icon: GraduationCap, href: "/study", roles: ["student"] },
  { label: "Curriculum", icon: BookOpen, href: "/curriculum" },
  { label: "Class updates", icon: ClipboardList, href: "/class" },
  { label: "Notices", icon: Megaphone, href: "/notices", count: "due" },
  { label: "Events", icon: CalendarHeart, href: "/events" },
  { label: "Question papers", icon: FileQuestion, href: "/papers" },
  { label: "Timetables", icon: CalendarDays, href: "/timetables" },
  { label: "GPA calculator", icon: Calculator, href: "/gpa" },
];
const manage: Item[] = [
  { label: "Documents", icon: FolderOpen, href: "/admin", roles: ["faculty", "department_admin", "platform_admin"] },
  { label: "Manage notices", icon: BadgeCheck, href: "/admin/verify", count: "pending", roles: ["department_admin", "platform_admin"] },
  { label: "Audit log", icon: ScrollText, href: "/admin/audit", roles: ["platform_admin"] },
];

function isActive(path: string, href: string) {
  if (href === "/assistant") return false;
  return path === href || (href === "/notices" && path.startsWith("/notices/"));
}

function NavItem({ item, active, count, onNavigate }: { item: Item; active: boolean; count: number; onNavigate: () => void }) {
  const Icon = item.icon;
  const style = "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-sm";
  return (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={`${style} press ${active ? "bg-tint font-medium text-accent" : "hover:bg-hover"}`}
    >
      <Icon size={17} /> {item.label}
      {count > 0 && (
        <span className="ml-auto rounded-full bg-accent px-1.5 text-xs font-medium leading-5 text-on-accent">
          {count}
          <span className="sr-only">{item.count === "due" ? " reminders due" : " to check"}</span>
        </span>
      )}
    </Link>
  );
}

function Account({ user }: { user: User }) {
  const { signOut } = useAuth();
  const detail = [user.is_class_rep ? "Class representative" : roleNames[user.role], [user.department_code, user.section].filter(Boolean).join(" ")].filter(Boolean).join(", ");
  return (
    <div className="flex items-center gap-2 border-t border-line px-3 py-3">
      <Link href="/account" title="Your account" className="press -mx-1 min-w-0 flex-1 rounded-lg px-1 py-0.5 hover:bg-hover">
        <span className="block truncate text-sm font-medium">{user.full_name}</span>
        <span className="block truncate text-xs text-soft">{detail}</span>
      </Link>
      <ThemeSwitch />
      <button
        onClick={() => void signOut()}
        title="Sign out"
        aria-label="Sign out"
        className="press rounded-lg p-2 text-soft hover:bg-hover hover:text-ink"
      >
        <LogOut size={17} />
      </button>
    </div>
  );
}

export function AppShell({ children, roles }: { children: ReactNode; roles?: Role[] }) {
  const { status, user, retry } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const counts = useCounts(user?.role, path);

  useEffect(() => {
    if (status === "ready" && !user) router.replace("/login");
  }, [status, user, router]);

  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  if (status === "offline") {
    return (
      <main className="grid min-h-dvh place-content-center gap-3 px-5 text-center">
        <p>The server can&apos;t be reached.</p>
        <button onClick={retry} className="mx-auto rounded-lg border border-line px-4 py-2 text-sm hover:bg-hover">
          Try again
        </button>
      </main>
    );
  }
  if (!user) {
    return (
      <main className="grid min-h-dvh place-content-center text-soft">
        <LoaderCircle className="animate-spin" aria-label="Loading" />
      </main>
    );
  }

  const allowed = manage.filter((item) => item.roles?.includes(user.role));
  const nav = (items: Item[]) =>
    items.map((item) => (
      <NavItem key={item.label} item={item} active={isActive(path, item.href)} count={item.count ? counts[item.count] : 0} onNavigate={() => setOpen(false)} />
    ));

  return (
    <div className="flex h-dvh">
      {open && (
        <button
          aria-label="Close menu"
          onClick={() => setOpen(false)}
          className="fixed inset-0 z-10 bg-black/40 md:hidden"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-20 flex w-64 flex-col bg-rail transition-transform md:static md:visible md:translate-x-0 ${open ? "visible translate-x-0" : "invisible -translate-x-full"}`}
      >
        <div className="flex h-14 items-center justify-between px-4">
          <Brand />
          <button
            onClick={() => setOpen(false)}
            aria-label="Close menu"
            className="rounded-lg p-1.5 hover:bg-hover md:hidden"
          >
            <X size={18} />
          </button>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto px-2 py-2">
          {nav(main.filter((item) => !item.roles || item.roles.includes(user.role)))}
          {allowed.length > 0 && <h2 className="px-2.5 pb-1 pt-5 text-xs font-medium text-soft">Manage</h2>}
          {nav(allowed)}
          <Suspense>
            <Conversations onNavigate={() => setOpen(false)} />
          </Suspense>
        </nav>
        <Account user={user} />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-2 px-3 md:hidden">
          <button onClick={() => setOpen(true)} aria-label="Open menu" className="rounded-lg p-2 hover:bg-hover">
            <Menu size={20} />
          </button>
          <Brand />
        </header>
        <main className="relative min-h-0 flex-1 overflow-y-auto">
          {roles && !roles.includes(user.role) ? (
            <p className="p-8 text-soft">Your account does not have access to this page.</p>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
