"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ask, CHATS_CHANGED } from "@/lib/chat";
import type { Evidence, MessageItem } from "@/types/api";

export type Message = Pick<MessageItem, "id" | "role" | "content"> & { evidence: Evidence | null };
export type Conversation = ReturnType<typeof useConversation>;

/** One conversation with the assistant, on any page. */
export function useConversation(onSaved?: (id: string) => void) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [status, setStatus] = useState("");
  const [writing, setWriting] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const conversation = useRef<string | null>(null);
  const running = useRef<AbortController | null>(null);

  useEffect(() => () => running.current?.abort(), []);

  /** Shows a stored conversation, or an empty one. An answer that is still being written is dropped. */
  const open = useCallback((id: string | null, stored: Message[]) => {
    running.current?.abort();
    conversation.current = id;
    setMessages(stored);
    setError("");
  }, []);

  /** False when the question was not answered, so it can go back to the box. */
  async function send(text: string): Promise<boolean> {
    const task = new AbortController();
    running.current = task;
    const mine: Message = { id: crypto.randomUUID(), role: "user", content: text, evidence: null };
    setMessages((all) => [...all, mine]);
    setError("");
    setWriting("");
    setStatus("Understanding your question");
    setBusy(true);
    try {
      const onToken = (part: string) => setWriting((all) => all + part);
      const reply = await ask(text, conversation.current, { onStatus: setStatus, onToken }, task.signal);
      if (task.signal.aborted) return true;
      const content = reply.answer ?? reply.abstention_reason ?? "";
      setMessages((all) => [...all, { id: reply.message_id, role: "assistant", content, evidence: reply }]);
      conversation.current = reply.conversation_id;
      onSaved?.(reply.conversation_id);
      window.dispatchEvent(new Event(CHATS_CHANGED));
      return true;
    } catch (problem) {
      setMessages((all) => all.filter((item) => item.id !== mine.id));
      if (!task.signal.aborted) setError((problem as Error).message);
      return running.current !== task;
    } finally {
      if (running.current === task) {
        running.current = null;
        setBusy(false);
        setWriting("");
        setStatus("");
      }
    }
  }

  return { messages, status, writing, busy, error, open, send, fail: setError, stop: () => running.current?.abort() };
}
