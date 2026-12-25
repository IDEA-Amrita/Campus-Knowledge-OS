import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Download, Globe, RefreshCw } from "lucide-react";
import { api, asArray, messageOf, paths, query } from "./api";
import { useSource } from "./SourceViewer";
import { Empty, ErrorBox, Header, Loading, OriginLink, date } from "./ui";

const stateLabels: Record<string, [string, string]> = {
  discovered: ["Not imported", ""],
  imported: ["Imported", "good"],
  failed: ["Failed", "bad"],
};
const categories: [string, string][] = [
  ["circulars", "Circulars"],
  ["exams", "Exams"],
  ["timetables", "Class timetables"],
  ["calendar", "Lab timetables and calendars"],
  ["campus", "Campus information"],
  ["curricula", "Curricula"],
  ["committees", "Committees"],
  ["newsletters", "Newsletters and new books"],
  ["events", "Events and reports"],
  ["doctoral", "Doctoral"],
  ["accreditation", "Accreditation"],
  ["earlier_circulars", "Earlier circulars"],
  ["archive", "Past years"],
];
const when = (value?: string | null) =>
  value ? new Date(value).toLocaleString("en-IN") : "never";

export function Sources({ notify }: { notify: (s: string) => void }) {
  const [data, setData] = useState<any>(null),
    [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setData(await api(paths.sources));
      setError("");
    } catch (e) {
      setError(messageOf(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  const busy = data?.sources.some((s: any) =>
    ["queued", "running"].includes(s.status),
  );
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => void load(), 2500);
    return () => clearInterval(timer);
  }, [busy, load]);
  return (
    <>
      <Header
        eyebrow="INSTITUTIONAL SOURCES"
        title="Sources"
        description="Official sites the platform reads. Circulars, exams, timetables, and campus information are imported on each sync, and circular dates wait for review. You choose the rest."
      />
      {error && <ErrorBox error={error} retry={() => void load()} />}
      {!data ? (
        !error && <Loading label="Loading sources" />
      ) : (
        <>
          {data.sources.map((s: any) => (
            <SourceCard key={s.key} source={s} reload={load} notify={notify} />
          ))}
          {data.unavailable.map((s: any) => (
            <article className="surface-card review-card" key={s.key}>
              <span className="tag warn">Access needed</span>
              <h3>{s.name}</h3>
              <p>{s.reason}</p>
            </article>
          ))}
        </>
      )}
    </>
  );
}
function SourceCard({
  source: s,
  reload,
  notify,
}: {
  source: any;
  reload: () => Promise<void>;
  notify: (s: string) => void;
}) {
  const [type, setType] = useState("circulars"),
    [items, setItems] = useState<any[] | null>(null),
    [error, setError] = useState("");
  const running = ["queued", "running"].includes(s.status);
  const load = useCallback(async () => {
    try {
      const d = await api<any>(
        `${paths.sourceItems(s.key)}?${query({ category: type, limit: 200 })}`,
      );
      setItems(asArray(d, "items"));
    } catch (e) {
      setError(messageOf(e));
    }
  }, [s.key, type]);
  useEffect(() => {
    void load();
  }, [load, s.status]);
  const act = async (work: () => Promise<unknown>, message: string) => {
    setError("");
    try {
      await work();
      notify(message);
      await reload();
    } catch (e) {
      setError(messageOf(e));
    }
  };
  const states = s.categories[type] || {},
    waiting = (states.discovered || 0) + (states.failed || 0),
    total = waiting + (states.imported || 0);
  return (
    <article className="surface-card review-card">
      <div className="button-row" style={{ marginTop: 0 }}>
        <span
          className={`tag ${s.status === "failed" ? "bad" : running ? "warn" : "good"}`}
        >
          {running
            ? "Syncing"
            : s.status === "failed"
              ? "Last sync failed"
              : s.last_succeeded_at
                ? "Up to date"
                : "Not synced yet"}
        </span>
        <OriginLink url={`https://${s.host}/`} />
      </div>
      <h3>{s.name}</h3>
      <p>
        Last successful sync: {when(s.last_succeeded_at)} ·{" "}
        {s.items.imported || 0} imported · {s.items.discovered || 0} available
        {s.items.failed ? ` · ${s.items.failed} failed` : ""}
      </p>
      {s.last_error && (
        <div className="notice-bar">
          <AlertCircle size={15} /> {s.last_error}
        </div>
      )}
      <div className="button-row">
        <button
          className="primary-btn"
          disabled={running}
          onClick={() =>
            void act(
              () => api(paths.syncSource(s.key), { method: "POST" }),
              "Sync started.",
            )
          }
        >
          <RefreshCw size={14} className={running ? "spin" : ""} /> Sync now
        </button>
        <label>
          <input
            type="checkbox"
            checked={s.enabled}
            onChange={(e) =>
              void act(
                () =>
                  api(paths.source(s.key), {
                    method: "PATCH",
                    body: JSON.stringify({
                      enabled: e.target.checked,
                      interval_hours: s.interval_hours,
                    }),
                  }),
                e.target.checked
                  ? "Daily sync turned on."
                  : "Automatic sync turned off.",
              )
            }
          />{" "}
          Sync automatically every {s.interval_hours} hours
        </label>
      </div>
      {error && <ErrorBox error={error} />}
      <div className="tab-row filter-pills" style={{ marginTop: 16 }}>
        {categories
          .filter(([value]) => s.categories[value])
          .map(([value, label]) => (
            <button
              key={value}
              className={`filter-pill ${type === value ? "active" : ""}`}
              onClick={() => {
                setItems(null);
                setType(value);
              }}
            >
              {label}
            </button>
          ))}
      </div>
      {total > 0 && (
        <div className="button-row">
          <span>
            {states.imported || 0} of {total} imported
            {total > 200 ? " · first 200 shown" : ""}
            {s.automatic.includes(type) ? " · imported on every sync" : ""}
          </span>
          {waiting > 0 && !s.automatic.includes(type) && (
            <button
              className="secondary-btn"
              onClick={() =>
                void act(async () => {
                  await api(paths.importCategory(s.key), {
                    method: "POST",
                    body: JSON.stringify({ category: type }),
                  });
                }, "Import started. It continues in the background.")
              }
            >
              <Download size={14} /> Import all
              {type === "curricula" ? " with a department and year" : ""}
            </button>
          )}
        </div>
      )}
      {!items ? (
        <Loading label="Loading items" />
      ) : items.length ? (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Document</th>
                {type === "curricula" ? (
                  <>
                    <th>Department</th>
                    <th>Regulation</th>
                  </>
                ) : (
                  <th>Listed on</th>
                )}
                <th>State</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <ItemRow
                  key={item.id}
                  item={item}
                  curriculum={item.doc_type === "curriculum"}
                  fail={setError}
                  reload={load}
                />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty
          icon={Globe}
          title="Nothing found yet"
          description="Run a sync to list what this source offers."
        />
      )}
    </article>
  );
}
function ItemRow({
  item,
  curriculum,
  fail,
  reload,
}: {
  item: any;
  curriculum: boolean;
  fail: (s: string) => void;
  reload: () => Promise<void>;
}) {
  const open = useSource();
  const [department, setDepartment] = useState(item.department_code || ""),
    [regulation, setRegulation] = useState(item.regulation_year || ""),
    [waiting, setWaiting] = useState(false);
  const imported = item.state === "imported";
  useEffect(() => {
    if (!waiting) return;
    if (item.state !== "discovered") return setWaiting(false);
    const timer = setInterval(() => void reload(), 2000);
    return () => clearInterval(timer);
  }, [waiting, item.state, reload]);
  const start = async () => {
    try {
      await api(paths.importItem(item.id), {
        method: "POST",
        body: JSON.stringify({
          department_code: department.trim() || null,
          regulation_year: regulation.trim() || null,
        }),
      });
      await reload();
      setWaiting(true);
    } catch (e) {
      fail(messageOf(e));
    }
  };
  return (
    <tr>
      <td>
        <a href={item.url} target="_blank" rel="noopener noreferrer">
          {item.title}
        </a>
        {item.error && <div style={{ color: "#a34836" }}>{item.error}</div>}
      </td>
      {curriculum ? (
        <>
          <td>
            {imported ? (
              item.department_code
            ) : (
              <input
                aria-label="Department"
                style={{ width: 150 }}
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              />
            )}
          </td>
          <td>
            {imported ? (
              item.regulation_year
            ) : (
              <input
                aria-label="Regulation year"
                style={{ width: 70 }}
                value={regulation}
                onChange={(e) => setRegulation(e.target.value)}
              />
            )}
          </td>
        </>
      ) : (
        <td>{date(item.published_on)}</td>
      )}
      <td>
        <span
          className={`tag ${waiting ? "warn" : stateLabels[item.state][1]}`}
        >
          {waiting ? "Importing" : stateLabels[item.state][0]}
        </span>
      </td>
      <td>
        {imported ? (
          <button
            className="link-btn"
            onClick={() =>
              open({ document_id: item.document_id, document_name: item.title })
            }
          >
            Open
          </button>
        ) : (
          <button
            className="link-btn"
            disabled={waiting || (curriculum && !(department && regulation))}
            onClick={() => void start()}
          >
            <Download size={13} /> Import
          </button>
        )}
      </td>
    </tr>
  );
}
