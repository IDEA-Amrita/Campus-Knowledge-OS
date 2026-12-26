"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { User } from "@/types/api";

/** Students say which section they are in, so they see what is posted for it. */
export function SectionChoice({ onSaved }: { onSaved?: () => void }) {
  const { user, update } = useAuth();
  const [error, setError] = useState("");
  if (!user) return null;

  async function choose(section: string) {
    setError("");
    try {
      const saved = await api<{ user: User }>("/auth/section", { method: "PUT", body: JSON.stringify({ section }) });
      update(saved.user);
      onSaved?.();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <>
      <select
        aria-label="Your section"
        value={user.section ?? ""}
        disabled={user.is_class_rep}
        onChange={(event) => void choose(event.target.value)}
        className="h-9 rounded-lg border border-line bg-raised px-2 text-sm hover:border-soft focus:border-accent focus:outline-none disabled:opacity-70"
      >
        <option value="" disabled>
          Choose
        </option>
        {[..."ABCDEFGHIJ"].map((name) => (
          <option key={name}>{name}</option>
        ))}
      </select>
      {error && (
        <p role="alert" className="mt-1 text-sm text-bad">
          {error}
        </p>
      )}
    </>
  );
}
