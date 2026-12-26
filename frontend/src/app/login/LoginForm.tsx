"use client";

import { LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Brand } from "@/components/layout/Brand";
import { ThemeSwitch } from "@/components/layout/ThemeSwitch";
import { useAuth } from "@/lib/auth";

const showAccounts = process.env.NODE_ENV === "development" || process.env.NEXT_PUBLIC_SHOW_DEV_ACCOUNTS === "true";
const accounts = [
  ["CSE student", "student.cse@amrita.edu"],
  ["ECE student", "student.ece@amrita.edu"],
  ["CSE B student", "student.cseb@amrita.edu"],
  ["CSE B representative", "rep.cseb@amrita.edu"],
  ["CSE faculty", "faculty.cse@amrita.edu"],
  ["CSE administrator", "deptadmin.cse@amrita.edu"],
  ["Platform administrator", "admin@amrita.edu"],
] as const;

const field =
  "mt-1.5 h-11 w-full rounded-lg border border-line bg-raised px-3 text-[15px] placeholder:text-soft/70 focus:border-accent focus:outline-none";

export function LoginForm() {
  const { user, signIn } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user) router.replace("/assistant");
  }, [user, router]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await signIn(email, password);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Sign-in failed. Try again.");
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-sm flex-col justify-center px-5 py-10">
      <div className="flex items-center justify-between">
        <Brand />
        <ThemeSwitch />
      </div>
      <h1 className="mt-8 text-2xl font-semibold tracking-tight">Sign in</h1>
      <p className="mt-1.5 text-[15px] text-soft">Use your university email.</p>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <label className="block text-sm font-medium">
          Email
          <input
            className={field}
            type="email"
            autoComplete="username"
            placeholder="name@amrita.edu"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label className="block text-sm font-medium">
          Password
          <input
            className={field}
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
        <button
          disabled={busy}
          className="flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-accent text-[15px] font-medium text-on-accent press hover:bg-accent-strong disabled:opacity-70"
        >
          {busy && <LoaderCircle size={17} className="animate-spin" />}
          Sign in
        </button>
      </form>
      {showAccounts && (
        <section className="mt-8 border-t border-line pt-5">
          <h2 className="text-sm font-medium">Development accounts</h2>
          <ul className="mt-2 -mx-2">
            {accounts.map(([label, address]) => (
              <li key={address}>
                <button
                  type="button"
                  onClick={() => {
                    setEmail(address);
                    setPassword("CampusOS@123");
                    setError("");
                  }}
                  className="flex w-full flex-wrap justify-between gap-x-3 rounded-md px-2 py-1.5 text-left text-sm hover:bg-hover"
                >
                  {label} <span className="text-soft">{address}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
