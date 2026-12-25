"use client";

import { switchTheme } from "@/lib/theme";

export function ThemeSwitch() {
  return (
    <button
      type="button"
      aria-label="Switch between light and dark mode"
      title="Light or dark mode"
      onClick={(event) => {
        const box = event.currentTarget.getBoundingClientRect();
        switchTheme(box.left + box.width / 2, box.top + box.height / 2);
      }}
      className="press grid size-9 shrink-0 place-items-center rounded-full border border-line hover:border-soft"
    >
      <svg viewBox="0 0 24 24" width={18} height={18} aria-hidden>
        <g className="sun" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round">
          <circle cx={12} cy={12} r={4.2} fill="currentColor" />
          <path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6" />
        </g>
        <path className="moon" fill="currentColor" d="M20.5 14.6A8.5 8.5 0 0 1 9.4 3.5a8.5 8.5 0 1 0 11.1 11.1Z" />
      </svg>
    </button>
  );
}
