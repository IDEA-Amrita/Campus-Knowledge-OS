"use client";

import { ArrowRight, MapPin } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Brand } from "@/components/layout/Brand";
import { Magnetic } from "@/components/welcome/Magnetic";
import { useAuth } from "@/lib/auth";
import "@fontsource/zilla-slab/latin-600.css";
import "./welcome.css";

const loose = [1, 2, 3];

/** The logo is a closed book. It opens, a few pages turn, and the way in is on the page behind them. Always red on black. */
export function Welcome() {
  const { status, user } = useAuth();
  const [visible, setVisible] = useState(false);
  const [hurried, setHurried] = useState(false);

  // A browser draws no frames for a hidden tab, so the book waits until somebody is looking.
  useEffect(() => {
    const frame = requestAnimationFrame(() => setVisible(true));
    return () => cancelAnimationFrame(frame);
  }, []);

  if (status === "loading" || !visible) return null;
  return (
    <main className="welcome flex min-h-dvh flex-col overflow-hidden">
      <header className="flex h-18 shrink-0 items-center px-4 sm:px-8">
        <Brand />
      </header>
      <div onClick={() => setHurried(true)} className={`book ${hurried ? "hurried" : ""}`}>
        <div className="spread">
          <div aria-hidden className="board" />
          <section className="sheet right">
            <div className="written">
              <h1 className="text-balance text-4xl font-semibold leading-[1.08] sm:text-[2.75rem]">Welcome to Campus Knowledge</h1>
              <p className="mt-4 text-pretty text-[17px] leading-relaxed text-soft">
                Ask about your courses, timetable, exams, notices or the way to a classroom. Every answer shows where it comes from.
              </p>
              <div className="mt-8">
                <Magnetic>
                  <Link href={user ? "/assistant" : "/login"} className="start press">
                    <span className="start-dot">
                      <ArrowRight size={20} aria-hidden />
                    </span>
                    <span className="relative">Get started</span>
                  </Link>
                </Magnetic>
              </div>
            </div>
            <p className="written absolute inset-x-0 bottom-6 text-center text-[13px] text-soft">Amrita Vishwa Vidyapeetham, Coimbatore</p>
          </section>
          {loose.map((page) => (
            <div key={page} aria-hidden className="leaf" style={{ "--n": page } as React.CSSProperties}>
              <div className="sheet front ruled" />
              <div className="sheet back">{page === loose.length ? <Sample /> : null}</div>
            </div>
          ))}
          <div aria-hidden className="leaf cover" style={{ "--n": 0 } as React.CSSProperties}>
            <div className="sheet front">
              <svg viewBox="0 0 32 32" className="emblem">
                <path pathLength={1} d="M16 11.4c-2.3-1.8-5-2.1-8-.9v11c3-1.2 5.7-.9 8 .9" />
                <path pathLength={1} d="M16 11.4c2.3-1.8 5-2.1 8-.9v11c-3-1.2-5.7-.9-8 .9" />
                <path pathLength={1} d="M16 11.4v11" />
              </svg>
              <span className="cover-title">Campus Knowledge</span>
            </div>
            <div className="sheet back" />
          </div>
        </div>
      </div>
    </main>
  );
}

/** The page beside the welcome: one real question and its answer. */
function Sample() {
  return (
    <div className="written grid h-full content-center gap-4 px-9 text-[15px]">
      <p className="ml-auto w-fit rounded-2xl rounded-br-md bg-hover px-4 py-2.5">Where is the library?</p>
      <p className="leading-relaxed">
        The <strong className="font-semibold">Central Library</strong> is right next to Academic Block 2, the block with the ECE and EEE
        departments. A covered bridge joins the two buildings.
      </p>
      <p className="flex w-fit items-center gap-2 rounded-lg border border-line px-3 py-1.5 text-[13px]">
        <MapPin size={14} className="text-accent" /> 3D campus map
      </p>
    </div>
  );
}
