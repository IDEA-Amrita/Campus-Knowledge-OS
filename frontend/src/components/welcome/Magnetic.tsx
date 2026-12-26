"use client";

import { useEffect, useRef, type ReactNode } from "react";

const REACH = 70;

/** Leans what is inside towards a mouse that comes near. For the one main action of a page. */
export function Magnetic({ children }: { children: ReactNode }) {
  const box = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const item = box.current;
    if (!item || !matchMedia("(hover: hover) and (prefers-reduced-motion: no-preference)").matches) return;
    const move = (event: PointerEvent) => {
      const { left, top, width, height } = item.getBoundingClientRect();
      const x = event.clientX - left - width / 2;
      const y = event.clientY - top - height / 2;
      const near = Math.abs(x) < width / 2 + REACH && Math.abs(y) < height / 2 + REACH;
      item.style.setProperty("--x", near ? `${x * 0.14}px` : "0px");
      item.style.setProperty("--y", near ? `${y * 0.22}px` : "0px");
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, []);

  // The outer element stays still, so the pull is always measured from the same place.
  return (
    <span ref={box} className="inline-block">
      <span className="magnetic inline-block">{children}</span>
    </span>
  );
}
