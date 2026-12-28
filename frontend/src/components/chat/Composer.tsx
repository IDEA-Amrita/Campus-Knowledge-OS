"use client";

import { ArrowUp, Square } from "lucide-react";
import type { RefObject } from "react";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  box: RefObject<HTMLTextAreaElement | null>;
  placeholder?: string;
}

export function Composer({ value, onChange, onSend, onStop, busy, box, placeholder = "Ask about your campus" }: Props) {
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSend();
      }}
      className="flex items-end gap-2 rounded-2xl border border-line bg-raised p-2 shadow-sm transition-[border-color,box-shadow] duration-200 focus-within:border-accent focus-within:shadow-md"
    >
      <textarea
        ref={box}
        rows={1}
        maxLength={2000}
        aria-label="Your question"
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            onSend();
          }
        }}
        className="field-sizing-content max-h-52 min-h-9 min-w-0 flex-1 resize-none bg-transparent px-2.5 py-1.5 text-[15.5px] leading-relaxed placeholder:text-soft focus:outline-none"
      />
      {busy ? (
        <button
          type="button"
          onClick={onStop}
          aria-label="Stop"
          title="Stop"
          className="press grid size-9 shrink-0 place-items-center rounded-xl bg-ink text-page"
        >
          <Square size={13} fill="currentColor" />
        </button>
      ) : (
        <button
          disabled={!value.trim()}
          aria-label="Send"
          title="Send"
          className="press grid size-9 shrink-0 place-items-center rounded-xl bg-accent text-on-accent hover:bg-accent-strong disabled:opacity-35"
        >
          <ArrowUp size={18} />
        </button>
      )}
    </form>
  );
}
