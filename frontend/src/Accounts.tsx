import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Search, UserRound, X } from "lucide-react";
import { api, asArray, messageOf, paths, query } from "./api";
import { Empty, ErrorBox, Header, Loading, cap, date, type User } from "./ui";

const blank = {
  email: "",
  password: "",
  role: "student",
  department_code: "",
  regulation_year: "",
};
export function Accounts({
  user,
  notify,
}: {
  user: User;
  notify: (s: string) => void;
}) {
  const platform = user.role === "platform_admin";
  const [items, setItems] = useState<any[]>([]),
    [total, setTotal] = useState(0),
    [q, setQ] = useState(""),
    [busy, setBusy] = useState(true),
    [error, setError] = useState(""),
    [form, setForm] = useState(blank);
  const load = useCallback(async () => {
    try {
      const d = await api<any>(`${paths.users}?${query({ q, limit: 100 })}`);
      setItems(asArray(d, "items"));
      setTotal(d.total);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [q]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 250);
    return () => clearTimeout(timer);
  }, [load]);
  const create = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await api(paths.users, {
        method: "POST",
        body: JSON.stringify({
          ...form,
          department_code: form.department_code.trim().toUpperCase() || null,
          regulation_year: form.regulation_year.trim() || null,
        }),
      });
      notify(`Account created for ${form.email}.`);
      setForm(blank);
      await load();
    } catch (x) {
      setError(messageOf(x));
    }
  };
  const toggle = async (u: any) => {
    setError("");
    try {
      await api(`${paths.userActive(u.id)}?active=${!u.is_active}`, {
        method: "PATCH",
      });
      await load();
    } catch (x) {
      setError(messageOf(x));
    }
  };
  const field = (
    key: keyof typeof blank,
    label: string,
    props: Record<string, any> = {},
  ) => (
    <label className="field">
      {label}
      <input
        value={form[key]}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
        {...props}
      />
    </label>
  );
  return (
    <>
      <Header
        eyebrow="ADMINISTRATION"
        title="Accounts"
        description={
          platform
            ? "Create accounts and control access."
            : `Accounts in ${user.department_code}.`
        }
      />
      {error && <ErrorBox error={error} />}
      <form className="surface-card review-card" onSubmit={create}>
        <h3>New account</h3>
        <div className="field-grid">
          {field("email", "Email", { type: "email", required: true })}
          {field("password", "Temporary password", {
            type: "password",
            required: true,
            minLength: 12,
            autoComplete: "new-password",
            placeholder: "At least 12 characters",
          })}
          <label className="field">
            Role
            <select
              value={form.role}
              onChange={(e) => setForm({ ...form, role: e.target.value })}
            >
              {[
                "student",
                "faculty",
                "department_admin",
                ...(platform ? ["platform_admin"] : []),
              ].map((r) => (
                <option key={r} value={r}>
                  {cap(r)}
                </option>
              ))}
            </select>
          </label>
          {platform &&
            field("department_code", "Department", {
              required: form.role !== "platform_admin",
            })}
          {form.role === "student" &&
            field("regulation_year", "Regulation year", { required: true })}
        </div>
        <button className="primary-btn">Create account</button>
      </form>
      <section className="surface-card review-card">
        <div className="card-heading">
          <h3>{total} accounts</h3>
          <label className="mini-search">
            <Search size={15} />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Find by email"
            />
          </label>
        </div>
        {busy ? (
          <Loading label="Loading accounts" />
        ) : items.length ? (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Department</th>
                  <th>Regulation</th>
                  <th>Added</th>
                  <th>Access</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((u) => (
                  <tr key={u.id}>
                    <td>{u.email}</td>
                    <td>{cap(u.role)}</td>
                    <td>{u.department_code || "—"}</td>
                    <td>{u.regulation_year || "—"}</td>
                    <td>{date(u.created_at)}</td>
                    <td>
                      <span className={`tag ${u.is_active ? "good" : "bad"}`}>
                        {u.is_active ? "Active" : "Deactivated"}
                      </span>
                    </td>
                    <td>
                      {u.id !== user.id && (
                        <button
                          className="link-btn"
                          onClick={() => void toggle(u)}
                        >
                          {u.is_active ? "Deactivate" : "Activate"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            icon={UserRound}
            title="No accounts match"
            description="Try another email."
          />
        )}
      </section>
    </>
  );
}
export function ChangePassword({
  close,
  notify,
}: {
  close: () => void;
  notify: (s: string) => void;
}) {
  const [current, setCurrent] = useState(""),
    [next, setNext] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api(paths.password, {
        method: "POST",
        body: JSON.stringify({ current_password: current, new_password: next }),
      });
      notify("Password changed. Other devices were signed out.");
      close();
    } catch (x) {
      setError(messageOf(x));
      setBusy(false);
    }
  };
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <form className="auth-modal" onSubmit={submit}>
        <button
          className="modal-close icon-btn"
          type="button"
          title="Close"
          onClick={close}
        >
          <X size={18} />
        </button>
        <h2>Change password</h2>
        {error && <ErrorBox error={error} />}
        <label>
          Current password
          <input
            type="password"
            required
            autoFocus
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </label>
        <label>
          New password (at least 12 characters)
          <input
            type="password"
            required
            minLength={12}
            autoComplete="new-password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
        </label>
        <button className="primary-btn full-btn" disabled={busy}>
          Change password
        </button>
      </form>
    </div>
  );
}
