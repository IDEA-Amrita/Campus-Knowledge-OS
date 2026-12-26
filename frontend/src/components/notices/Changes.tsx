import { ArrowRight } from "lucide-react";
import { useState } from "react";
import type { NoticeReview } from "@/types/api";

/** What the newer version of a notice changes. */
export function Changes({ diff }: { diff: NonNullable<NoticeReview["diff"]> }) {
  const [open, setOpen] = useState(false);
  const venue = diff.changed_venue ? [{ what: "Venue", ...diff.changed_venue }] : [];
  const changes = [...diff.changed_dates, ...venue, ...diff.changed_other];
  return (
    <div>
      <ul className="space-y-2.5">
        {changes.map((change, index) => (
          <li key={index} className="text-sm">
            <span className="text-soft">{change.what}</span>
            <p className="mt-0.5 flex flex-wrap items-center gap-x-2">
              {change.old && <del className="text-bad decoration-1">{change.old}</del>}
              {change.old && change.new && <ArrowRight size={14} className="text-soft" aria-label="is now" />}
              {change.new && <ins className="font-medium text-good no-underline">{change.new}</ins>}
            </p>
          </li>
        ))}
      </ul>
      {diff.text_diff.length > 0 && (
        <>
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
            className="press mt-3 text-sm text-accent hover:underline"
          >
            {open ? "Hide the changed lines" : `Show ${diff.text_diff.length} changed lines`}
          </button>
          {open && (
            <div className="rise mt-2 max-h-72 overflow-auto rounded-lg border border-line bg-page p-3 text-[13px] leading-relaxed">
              {diff.text_diff.map((line, index) =>
                line.kind === "added" ? (
                  <ins key={index} className="block text-good no-underline">
                    + {line.text}
                  </ins>
                ) : (
                  <del key={index} className="block text-bad no-underline">
                    − {line.text}
                  </del>
                ),
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
