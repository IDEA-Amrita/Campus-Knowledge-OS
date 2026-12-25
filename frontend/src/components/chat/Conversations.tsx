"use client";

import { Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { CHATS_CHANGED } from "@/lib/chat";
import type { ConversationItem } from "@/types/api";

export function Conversations({ onNavigate }: { onNavigate: () => void }) {
  const [items, setItems] = useState<ConversationItem[]>([]);
  const [failed, setFailed] = useState(false);
  const open = useSearchParams().get("c");
  const router = useRouter();

  useEffect(() => {
    const load = () =>
      api<{ items: ConversationItem[] }>("/chat/conversations")
        .then((page) => setItems(page.items))
        .catch(() => undefined); // The list is a convenience; the chat reports its own problems.
    void load();
    window.addEventListener(CHATS_CHANGED, load);
    return () => window.removeEventListener(CHATS_CHANGED, load);
  }, []);

  async function remove(item: ConversationItem) {
    if (!window.confirm(`Delete “${item.title}”? This can't be undone.`)) return;
    try {
      await api(`/chat/conversations/${item.id}`, { method: "DELETE" });
      setFailed(false);
      setItems((all) => all.filter((other) => other.id !== item.id));
      if (open === item.id) router.push("/assistant");
    } catch {
      setFailed(true);
    }
  }

  if (!items.length) return null;
  return (
    <section>
      <h2 className="px-2.5 pb-1 pt-5 text-xs font-medium text-soft">Your chats</h2>
      {failed && (
        <p role="alert" className="px-2.5 pb-1 text-xs text-bad">
          The chat wasn&apos;t deleted. Try again.
        </p>
      )}
      <ul className="space-y-0.5">
        {items.map((item) => (
          <li
            key={item.id}
            className={`group press flex items-center rounded-lg ${open === item.id ? "bg-hover" : "hover:bg-hover"}`}
          >
            <Link
              href={`/assistant?c=${item.id}`}
              onClick={onNavigate}
              title={item.title}
              className="min-w-0 flex-1 truncate py-2 pl-2.5 text-sm"
            >
              {item.title}
            </Link>
            <button
              onClick={() => void remove(item)}
              aria-label={`Delete ${item.title}`}
              className="press p-2 text-soft opacity-0 hover:text-bad focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100"
            >
              <Trash2 size={15} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
