import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  ExternalLink,
  FileCheck2,
  History,
  Plus,
} from "lucide-react";
import { api, asArray, messageOf, paths, query } from "./api";
import { useSource } from "./SourceViewer";
import { Empty, ErrorBox, Header, Loading, OriginLink, cap, date } from "./ui";

const tabs = ["pending", "approved", "rejected"] as const;
export function NoticeReview({ notify }: { notify: (s: string) => void }) {
  const [tab, setTab] = useState<(typeof tabs)[number]>("pending"),
    [items, setItems] = useState<any[]>([]),
    [approved, setApproved] = useState<any[]>([]),
    [busy, setBusy] = useState(true),
    [error, setError] = useState("");
  const load = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const [current, prior] = await Promise.all([
        api<any>(`${paths.reviewNotices}?${query({ status: tab, limit: 50 })}`),
        api<any>(
          `${paths.reviewNotices}?${query({ status: "approved", limit: 100 })}`,
        ),
      ]);
      setItems(asArray(current, "items"));
      setApproved(asArray(prior, "items").filter((n: any) => n.is_active));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [tab]);
  useEffect(() => {
    void load();
  }, [load]);
  return (
    <>
      <Header
        eyebrow="ADMINISTRATOR REVIEW"
        title="Notice review"
        description="Students see a notice, its actions and its dates only after you approve them."
      />
      <div className="tab-row filter-pills" role="tablist">
        {tabs.map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            className={`filter-pill ${tab === t ? "active" : ""}`}
            onClick={() => setTab(t)}
          >
            {t === "pending" ? "Waiting for review" : cap(t)}
          </button>
        ))}
      </div>
      {error && <ErrorBox error={error} retry={() => void load()} />}
      {busy ? (
        <Loading label="Loading notices" />
      ) : items.length ? (
        items.map((n) => (
          <ReviewCard
            key={n.id}
            notice={n}
            approved={approved}
            done={(message) => {
              notify(message);
              void load();
            }}
          />
        ))
      ) : (
        <div className="surface-card empty-wrap">
          <Empty
            icon={FileCheck2}
            title={tab === "pending" ? "Nothing to review" : `None ${tab}`}
            description={
              tab === "pending"
                ? "Upload a notice in the document library to start."
                : "Notices appear here after review."
            }
          />
        </div>
      )}
    </>
  );
}
function ReviewCard({
  notice: n,
  approved,
  done,
}: {
  notice: any;
  approved: any[];
  done: (message: string) => void;
}) {
  const open = useSource();
  const pending = n.review_status === "pending",
    candidates = n.candidates || {};
  const [form, setForm] = useState<any>({
      title: n.title || "",
      issuing_authority:
        n.issuing_authority || candidates.issuing_authority_candidate || "",
      issue_date: n.issue_date || candidates.issue_date_candidate || "",
      effective_date: n.effective_date || "",
      expiry_date: n.expiry_date || "",
      supersedes_id: n.supersedes_id || "",
    }),
    [actions, setActions] = useState<any[]>(
      n.actions.map((a: any) => ({ ...a, checked: a.deadline_verified })),
    ),
    [rejecting, setRejecting] = useState(false),
    [reason, setReason] = useState(""),
    [history, setHistory] = useState<any>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const send = async (body: any, message: string) => {
    setBusy(true);
    setError("");
    try {
      await api(paths.verifyNotice(n.id), {
        method: "POST",
        body: JSON.stringify(body),
      });
      done(message);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  };
  const approve = () =>
    send(
      {
        action: "approve",
        corrections: Object.fromEntries(
          Object.entries(form).map(([k, v]) => [k, v || null]),
        ),
        action_corrections: actions
          .filter((a) => !a.added)
          .map((a) => ({
            id: a.id,
            action_description: a.action_description,
            deadline: a.deadline || null,
          })),
        verified_action_ids: actions
          .filter((a) => a.checked && !a.added)
          .map((a) => a.id),
        added_actions: actions
          .filter((a) => a.added && a.checked && a.action_description.trim())
          .map((a) => ({
            action_description: a.action_description.trim(),
            deadline: a.deadline || null,
          })),
      },
      "Notice approved and visible to its audience.",
    );
  const field = (key: string, label: string, type = "text") => (
    <label className={`field ${key === "title" ? "full" : ""}`}>
      {label}
      <input
        type={type}
        value={form[key]}
        disabled={!pending}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
      />
    </label>
  );
  const change = (id: string, value: any) =>
    setActions(actions.map((a) => (a.id === id ? { ...a, ...value } : a)));
  return (
    <article className="surface-card review-card">
      <div className="button-row" style={{ marginTop: 0 }}>
        <span
          className={`tag ${pending ? "warn" : n.review_status === "approved" ? "good" : "bad"}`}
        >
          {pending
            ? "Not verified"
            : n.review_status === "approved"
              ? n.is_active
                ? "Approved"
                : "Replaced by a newer notice"
              : "Rejected"}
        </span>
        <span className="tag">{n.document_name}</span>
        <button
          className="link-btn"
          onClick={() =>
            open({ document_id: n.document_id, document_name: n.document_name })
          }
        >
          <ExternalLink size={13} /> Open original
        </button>
        <button
          className="link-btn"
          onClick={() =>
            history
              ? setHistory(null)
              : api(paths.noticeHistory(n.id))
                  .then(setHistory)
                  .catch((e) => setError(messageOf(e)))
          }
        >
          <History size={13} /> History
        </button>
        <OriginLink url={n.source?.url} />
      </div>
      {n.rejection_reason && (
        <div className="notice-bar">
          <AlertCircle size={15} /> {n.rejection_reason}
        </div>
      )}
      {pending && n.possible_conflicts.length > 0 && (
        <div className="notice-bar">
          <AlertCircle size={15} />
          <span>
            Similar to a current notice:{" "}
            {n.possible_conflicts
              .map((c: any) => `${c.title} (${date(c.issue_date)})`)
              .join("; ")}
            . If this one replaces it, choose it under “Replaces”.
          </span>
        </div>
      )}
      <div className="field-grid">
        {field("title", "Title")}
        {field("issuing_authority", "Issued by")}
        {field("issue_date", "Issued on", "date")}
        {field("effective_date", "Effective from", "date")}
        {field("expiry_date", "Expires on", "date")}
        <label className="field">
          Replaces
          <select
            value={form.supersedes_id}
            disabled={!pending}
            onChange={(e) =>
              setForm({ ...form, supersedes_id: e.target.value })
            }
          >
            <option value="">No earlier notice</option>
            {approved
              .filter((a) => a.id !== n.id)
              .map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
          </select>
        </label>
      </div>
      {actions.length > 0 && (
        <>
          <h3 className="section-title">
            Actions found {pending && "· tick each one you have checked"}
          </h3>
          {actions.map((a) => (
            <div className="review-action" key={a.id}>
              <input
                type="checkbox"
                aria-label="Verified against the original"
                checked={a.checked}
                disabled={!pending}
                onChange={(e) => change(a.id, { checked: e.target.checked })}
              />
              <label className="field">
                <input
                  aria-label="Action"
                  value={a.action_description}
                  disabled={!pending}
                  onChange={(e) =>
                    change(a.id, { action_description: e.target.value })
                  }
                />
              </label>
              <label className="field">
                <input
                  type="date"
                  aria-label="Deadline"
                  value={a.deadline || ""}
                  disabled={!pending}
                  onChange={(e) => change(a.id, { deadline: e.target.value })}
                />
              </label>
            </div>
          ))}
        </>
      )}
      {pending && (
        <button
          className="link-btn"
          onClick={() =>
            setActions([
              ...actions,
              {
                id: crypto.randomUUID?.() || String(Date.now()),
                added: true,
                checked: true,
                action_description: "",
                deadline: "",
              },
            ])
          }
        >
          <Plus size={13} /> Add an action
        </button>
      )}
      {history && (
        <ul className="plain-list">
          {history.history.map((h: any) => (
            <li key={h.id}>
              <b>{h.title}</b> · {cap(h.review_status)}
              {h.verified_at &&
                ` ${date(h.verified_at)} by ${h.verified_by_email}`}
            </li>
          ))}
          {history.events.map((e: any, i: number) => (
            <li key={i}>
              {new Date(e.created_at).toLocaleString("en-IN")} ·{" "}
              {cap(e.action.replace(".", " "))} · {e.actor || "System"}
              {e.context?.reason && ` · ${e.context.reason}`}
            </li>
          ))}
        </ul>
      )}
      {error && <ErrorBox error={error} />}
      {rejecting ? (
        <>
          <label className="field">
            {pending ? "Why is it rejected?" : "Why is it withdrawn?"}
            <input
              autoFocus
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <div className="button-row">
            <button
              className="danger-btn"
              disabled={busy || !reason.trim()}
              onClick={() =>
                void send(
                  { action: "reject", rejection_reason: reason.trim() },
                  pending ? "Notice rejected." : "Notice withdrawn.",
                )
              }
            >
              {pending ? "Reject notice" : "Withdraw notice"}
            </button>
            <button
              className="secondary-btn"
              onClick={() => setRejecting(false)}
            >
              Cancel
            </button>
          </div>
        </>
      ) : (
        <div className="button-row">
          {pending && (
            <button
              className="primary-btn"
              disabled={busy || !form.title.trim()}
              onClick={() => void approve()}
            >
              <Check size={15} /> Approve and publish
            </button>
          )}
          {(pending || n.is_active) && (
            <button
              className="danger-btn"
              disabled={busy}
              onClick={() => setRejecting(true)}
            >
              {pending ? "Reject" : "Withdraw"}
            </button>
          )}
        </div>
      )}
    </article>
  );
}
