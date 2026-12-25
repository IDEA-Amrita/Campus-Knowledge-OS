import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Bell,
  Building2,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import { api, asArray, messageOf, paths, query } from "./api";
import { useSource } from "./SourceViewer";
import {
  Empty,
  ErrorBox,
  Header,
  Loading,
  OriginLink,
  date,
  type User,
} from "./ui";

export function Announcements({ user }: { user: User | null }) {
  const [items, setItems] = useState<any[]>([]),
    [total, setTotal] = useState(0),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [page, setPage] = useState(1),
    [input, setInput] = useState(""),
    [search, setSearch] = useState(""),
    [selected, setSelected] = useState<string | null>(null);
  const load = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.notices}?${query({ page, limit: 10, q: search })}`,
      );
      setItems(asArray(d, "notices"));
      setTotal(d.total);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, page, search]);
  useEffect(() => {
    void load();
  }, [load]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setPage(1);
    setSearch(input.trim());
  };
  return (
    <>
      <Header
        eyebrow="OFFICIAL CAMPUS UPDATES"
        title="Announcements"
        description="Official notices, checked by an administrator before they appear here."
      />
      <form className="list-search surface-card" onSubmit={submit}>
        <Search size={17} />
        <input
          aria-label="Search notices"
          value={input}
          onChange={(e) => {
            setInput(e.target.value);
            if (!e.target.value) setSearch("");
          }}
          placeholder="Search notices by topic or keyword"
        />
        <button className="primary-btn" disabled={busy}>
          Search
        </button>
      </form>
      {error && <ErrorBox error={error} retry={() => void load()} />}
      <div className="notice-list surface-card">
        {busy ? (
          <Loading label="Loading announcements" />
        ) : items.length ? (
          items.map((n, i) => (
            <button
              className="announcement-item"
              key={n.id}
              onClick={() => setSelected(n.id)}
            >
              <div className={`notice-icon large n-${i % 3}`}>
                <FileText size={19} />
              </div>
              <div className="announcement-content">
                <div className="announcement-meta">
                  <span className="official-badge">
                    <ShieldCheck size={12} /> Verified
                  </span>
                  <span>{date(n.issue_date || n.created_at)}</span>
                  {n.next_deadline && (
                    <span className="tag warn">
                      Due {date(n.next_deadline)}
                    </span>
                  )}
                  {n.supersedes_id && <span className="tag">Updated</span>}
                </div>
                <h3>{n.title}</h3>
                <div className="announcement-bottom">
                  <span>
                    <Building2 size={13} />
                    {n.issuing_authority || "Issuing office not listed"}
                  </span>
                </div>
              </div>
              <ChevronRight size={17} className="row-arrow" />
            </button>
          ))
        ) : (
          <Empty
            icon={Bell}
            title={search ? "No notices match" : "No current notices"}
            description={
              search
                ? "Try a different keyword."
                : "Verified notices appear here."
            }
          />
        )}
      </div>
      {total > 10 && (
        <div className="list-pagination">
          <span>Page {page}</span>
          <button
            className="icon-btn pager"
            title="Previous page"
            disabled={page === 1}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          <button
            className="icon-btn pager"
            title="Next page"
            disabled={page * 10 >= total}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
      {selected && (
        <NoticeDetail id={selected} close={() => setSelected(null)} />
      )}
    </>
  );
}
function NoticeDetail({ id, close }: { id: string; close: () => void }) {
  const open = useSource();
  const [data, setData] = useState<any>(null),
    [error, setError] = useState("");
  useEffect(() => {
    api(paths.notice(id))
      .then(setData)
      .catch((e) => setError(messageOf(e)));
  }, [id]);
  const n = data?.notice;
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <div
        className="detail-modal wide modal-scroll"
        role="dialog"
        aria-modal="true"
        aria-label="Notice"
      >
        <button
          className="modal-close icon-btn"
          title="Close"
          autoFocus
          onClick={close}
        >
          <X size={18} />
        </button>
        {error && <ErrorBox error={error} />}
        {!n ? (
          !error && <Loading label="Opening notice" />
        ) : (
          <>
            <span className="tag good">
              <ShieldCheck size={12} /> Verified {date(n.verified_at)}
            </span>
            <h2>{n.title}</h2>
            <p className="course-detail-code">
              {[
                n.issuing_authority,
                n.issue_date && `Issued ${date(n.issue_date)}`,
                n.effective_date && `Effective ${date(n.effective_date)}`,
                n.expiry_date && `Until ${date(n.expiry_date)}`,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {data.replaces && (
              <div className="notice-bar">
                Replaces “{data.replaces.title}”
                {data.replaces.issue_date &&
                  ` of ${date(data.replaces.issue_date)}`}
                .
              </div>
            )}
            {data.actions.length > 0 && (
              <>
                <h3 className="section-title">What to do</h3>
                <ul className="plain-list">
                  {data.actions.map((a: any) => (
                    <li key={a.id}>
                      {a.deadline && (
                        <span className="tag good">Due {date(a.deadline)}</span>
                      )}{" "}
                      {a.action_description}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {data.unverified_actions.length > 0 && (
              <>
                <h3 className="section-title">Not verified</h3>
                <ul className="plain-list">
                  {data.unverified_actions.map((a: any) => (
                    <li key={a.action_description}>
                      <span className="tag warn">Check the original</span>{" "}
                      {a.action_description}
                    </li>
                  ))}
                </ul>
              </>
            )}
            <h3 className="section-title">Notice text</h3>
            <div className="source-text">
              {data.content.map((c: any) => c.content).join("\n\n")}
            </div>
            <div className="button-row">
              <button
                className="primary-btn"
                onClick={() =>
                  open({
                    document_id: n.document_id,
                    document_name: n.document_name,
                  })
                }
              >
                <ExternalLink size={14} /> Open original
              </button>
              <OriginLink url={n.source?.url} />
              {n.source?.retrieved_at && (
                <small>Retrieved {date(n.source.retrieved_at)}</small>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
