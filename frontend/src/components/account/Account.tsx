"use client";

import { useState, type FormEvent } from "react";
import { api, saveTokens } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { roleNames } from "@/lib/roles";
import type { TokenResponse } from "@/types/api";

const MIN_LENGTH = 10;
const field =
  "mt-1.5 h-10 w-full rounded-lg border border-line bg-raised px-3 text-sm hover:border-soft focus:border-accent focus:outline-none";

export function Account() {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  if (!user) return null;

  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setDone(false);
    if (values.get("new_password") !== values.get("again")) {
      setError("The two new passwords are not the same.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const body = JSON.stringify({
        current_password: values.get("current_password"),
        new_password: values.get("new_password"),
      });
      // The answer holds new tokens, because all earlier ones stop working.
      saveTokens(await api<TokenResponse>("/auth/password", { method: "POST", body }));
      form.reset();
      setDone(true);
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const details = [
    ["Name", user.full_name],
    ["Email", user.email],
    ["Role", roleNames[user.role]],
    ["Department", user.department_code],
    ["Batch", user.batch_year],
    ["Section", user.section],
    ["Regulation", user.regulation_year],
  ].filter(([, value]) => value);

  return (
    <div className="mx-auto max-w-xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">Your account</h1>
      <dl className="mt-6 divide-y divide-line border-y border-line text-sm">
        {details.map(([name, value]) => (
          <div key={name} className="flex gap-4 py-2.5">
            <dt className="w-28 shrink-0 text-soft">{name}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
      <h2 className="mt-10 font-medium">Change your password</h2>
      <p className="mt-1 text-sm text-soft">You will be signed out on every other device.</p>
      <form onSubmit={(event) => void change(event)} className="mt-4 space-y-4 text-sm">
        <input type="email" name="email" autoComplete="username" value={user.email} readOnly hidden />
        <label className="block">
          Current password
          <input type="password" name="current_password" autoComplete="current-password" required className={field} />
        </label>
        <label className="block">
          New password, at least {MIN_LENGTH} characters
          <input type="password" name="new_password" autoComplete="new-password" minLength={MIN_LENGTH} maxLength={200} required className={field} />
        </label>
        <label className="block">
          New password again
          <input type="password" name="again" autoComplete="new-password" required className={field} />
        </label>
        {error && (
          <p role="alert" className="text-bad">
            {error}
          </p>
        )}
        {done && <p role="status">Your password is changed.</p>}
        <button
          disabled={busy}
          className="press h-10 rounded-lg bg-accent px-4 font-medium text-on-accent disabled:opacity-60"
        >
          {busy ? "Changing" : "Change password"}
        </button>
      </form>
    </div>
  );
}
