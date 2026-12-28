"use client";

import { LoaderCircle, RefreshCw } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { when } from "@/components/admin/DataPage";
import { api } from "@/lib/api";
import type { MailReport } from "@/types/api";

/** The mailbox that event mails arrive in: whether it works, whose mails are trusted, and what waits for a decision. */
export function EventMails() {
  const [report, setReport] = useState<MailReport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [address, setAddress] = useState("");

  useEffect(() => {
    const loading = new AbortController();
    const load = () =>
      api<MailReport>("/events/mail", { signal: loading.signal })
        .then(setReport)
        .catch((problem: Error) => !loading.signal.aborted && setError(problem.message));
    void load();
    const timer = setInterval(() => document.hidden || void load(), 15_000);
    return () => {
      loading.abort();
      clearInterval(timer);
    };
  }, []);

  async function change(path: string, method: string, body?: object) {
    setBusy(true);
    setError("");
    try {
      setReport(await api<MailReport>(`/events/mail${path}`, { method, body: body && JSON.stringify(body) }));
      return true;
    } catch (problem) {
      setError((problem as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  const decide = (sender: string, trusted: boolean) => change("/senders", "PUT", { address: sender, trusted });

  async function add(event: FormEvent) {
    event.preventDefault();
    if (await decide(address, true)) setAddress("");
  }

  if (!report) return error ? <p className="mt-6 text-sm text-bad">{error}</p> : null;
  const small = "press rounded-lg border border-line px-2.5 py-1 hover:bg-hover disabled:opacity-60";
  return (
    <section aria-label="Event mails" className="mt-4 rounded-xl border border-line p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold">Event mails</h2>
          <p className="mt-0.5 text-soft" role="status">
            {!report.configured ? (
              "No mailbox is set up yet. The README says how."
            ) : report.problem ? (
              <span className="text-bad">{report.problem}</span>
            ) : report.checked ? (
              <>
                Checked {when(report.checked)}. {report.published} events published
                {report.waiting > 0 && `, ${report.waiting} mails being read`}.
              </>
            ) : (
              "Waiting for the first check."
            )}
          </p>
          {report.quiet_days !== null && (
            <p className="mt-1 text-warn">No mail for {report.quiet_days} days. Check that the Outlook rule is still on.</p>
          )}
        </div>
        {report.configured && (
          <button type="button" onClick={() => void change("/check", "POST")} disabled={busy} className={`${small} flex items-center gap-2 px-3 py-1.5`}>
            {busy ? <LoaderCircle size={15} className="animate-spin" /> : <RefreshCw size={15} />}
            Check now
          </button>
        )}
      </div>
      {report.held.length > 0 && (
        <>
          <h3 className="mt-4 font-medium">Waiting for you ({report.held.length})</h3>
          <ul className="mt-1 divide-y divide-line">
            {report.held.map((mail) => (
              <li key={mail.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                <div className="min-w-0">
                  <p className="[overflow-wrap:anywhere]">{mail.subject}</p>
                  <p className="text-soft [overflow-wrap:anywhere]">
                    {mail.sender}, {when(mail.received_at)}. {mail.reason}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {mail.reason === "New sender" && (
                    <button type="button" disabled={busy} onClick={() => void decide(mail.sender, true)} className={small}>
                      Always publish this sender
                    </button>
                  )}
                  <button type="button" disabled={busy} onClick={() => void change(`/${mail.id}/publish`, "POST")} className={small}>
                    Publish once
                  </button>
                  <button type="button" disabled={busy} onClick={() => void change(`/${mail.id}`, "DELETE")} className={small}>
                    Drop
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      <details className="mt-3">
        <summary className="cursor-pointer text-soft hover:text-ink">Senders ({report.senders.length})</summary>
        <ul className="mt-2 space-y-1.5">
          {report.senders.map((sender) => (
            <li key={sender.address} className="flex items-center justify-between gap-3">
              <span className="[overflow-wrap:anywhere]">
                {sender.address} {!sender.trusted && <span className="text-soft">(left out)</span>}
              </span>
              <button
                type="button"
                disabled={busy}
                onClick={() => void change(`/senders/${encodeURIComponent(sender.address)}`, "DELETE")}
                className="press text-accent hover:underline"
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <form onSubmit={(event) => void add(event)} className="mt-3 flex gap-2">
          <input
            aria-label="Address to trust"
            required
            value={address}
            onChange={(event) => setAddress(event.target.value)}
            placeholder="club@amrita.edu, or @amrita.edu for everybody there"
            className="h-9 min-w-0 flex-1 rounded-lg border border-line bg-raised px-3 focus:border-accent focus:outline-none"
          />
          <button disabled={busy} className={small}>
            Trust
          </button>
        </form>
      </details>
      {error && (
        <p role="alert" className="mt-2 text-bad">
          {error}
        </p>
      )}
    </section>
  );
}
