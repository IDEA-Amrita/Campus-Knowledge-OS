import { AlertCircle, ExternalLink, FileText, ShieldCheck } from "lucide-react";
import { asArray } from "./api";
import { useSource } from "./SourceViewer";
import { OriginLink, date } from "./ui";

const labels: Record<string, string> = {
  structured: "From course records",
  timetable: "From the class timetable",
  exam: "From the exam schedule",
  generated: "Answer from campus sources",
  sources: "Matching sources",
};
function Schedule({ rows }: { rows: any[] }) {
  const days = Array.from(new Set(rows.map((r) => r.day)));
  return (
    <div className="answer-schedule">
      {days.map((day) => (
        <section key={day}>
          <h4>{day}</h4>
          <ul>
            {rows
              .filter((r) => r.day === day)
              .map((r) => (
                <li key={`${r.starts_at || r.time}${r.title}`}>
                  <time>
                    {r.starts_at ? `${r.starts_at} – ${r.ends_at}` : r.time}
                  </time>
                  <span>
                    <b>{r.title}</b>
                    <small>
                      {[r.course_code, r.room].filter(Boolean).join(" · ")}
                    </small>
                  </span>
                </li>
              ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
export function Answer({
  data,
  ask,
}: {
  data: any;
  ask?: (question: string) => void;
}) {
  const open = useSource();
  const suggestions = asArray(data, "suggestions"),
    schedule = asArray(data, "schedule"),
    citations = asArray(data, "citations"),
    deadlines = asArray(data, "notices").flatMap((n: any) =>
      n.verified_actions.filter((a: any) => a.deadline),
    );
  return (
    <div className="answer-card">
      <div className="answer-head">
        <span className="answer-badge">
          <ShieldCheck size={13} />
          {suggestions.length
            ? "One more detail needed"
            : labels[data.mode] || "Campus sources"}
        </span>
        {data.confidence && (
          <span className={`confidence ${data.confidence}`}>
            {data.confidence} confidence
          </span>
        )}
      </div>
      {data.abstained ? (
        <div className="abstain-copy">
          {!suggestions.length && <b>No confirmed answer</b>}
          <p>{data.abstention_reason}</p>
          {data.keyword_only && (
            <p>
              Search is matching exact words right now, so other wording may
              help.
            </p>
          )}
        </div>
      ) : (
        <p className="answer-copy">{data.headline || data.answer}</p>
      )}
      {schedule.length > 0 && <Schedule rows={schedule} />}
      {ask && suggestions.length > 0 && (
        <div className="suggestions answer-options">
          {suggestions.map((s: string) => (
            <button key={s} onClick={() => ask(s)}>
              {s}
            </button>
          ))}
        </div>
      )}
      {asArray(data, "warnings").map((w: string) => (
        <div className="notice-bar" key={w}>
          <AlertCircle size={15} /> {w}
        </div>
      ))}
      {deadlines.length > 0 && (
        <ul className="plain-list">
          {deadlines.map((a: any) => (
            <li key={a.action}>
              <span className="tag good">
                <ShieldCheck size={12} /> Verified · {date(a.deadline)}
              </span>{" "}
              {a.action}
            </li>
          ))}
        </ul>
      )}
      {citations.length > 0 && (
        <div className="citation-list">
          {data.abstained && (
            <small className="citation-hint">Possibly related pages</small>
          )}
          {citations.map((c: any, i: number) => (
            <div className="citation-item" key={c.chunk_id || i}>
              <div className="citation-icon">
                <FileText size={15} />
              </div>
              <div className="citation-body">
                <b>{c.document_name}</b>
                <small>
                  {[c.section, c.page && `Page ${c.page}`]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
                <p>{c.excerpt}</p>
                <OriginLink url={c.source_url} />
              </div>
              <button
                className="icon-btn cite-open"
                title="Open the original page"
                onClick={() => open(c)}
              >
                <ExternalLink size={15} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
