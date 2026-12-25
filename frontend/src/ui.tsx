import type { ReactNode } from "react";
import {
  AlertCircle,
  ArrowRight,
  FileText,
  Globe,
  LoaderCircle,
  LockKeyhole,
} from "lucide-react";

export type User = {
  id: string;
  role: string;
  email?: string;
  department_code?: string | null;
  regulation_year?: string | null;
};
export const today = () =>
  new Date().toLocaleDateString("en-IN", {
    weekday: "long",
    month: "long",
    day: "numeric",
  });
// Keep date-only API filters in the user's local calendar instead of turning
// local midnight into the previous UTC date (which happens in Asia/Kolkata).
export const localDate = (value: Date) => {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};
export const greeting = () =>
  new Date().getHours() < 12
    ? "Good morning"
    : new Date().getHours() < 18
      ? "Good afternoon"
      : "Good evening";
export const cap = (s?: string) =>
  s ? s.replaceAll("_", " ").replace(/\b\w/g, (x) => x.toUpperCase()) : "";
export const parseDate = (value: string) => {
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return dateOnly
    ? new Date(
        Number(dateOnly[1]),
        Number(dateOnly[2]) - 1,
        Number(dateOnly[3]),
      )
    : new Date(value);
};
export const date = (s?: string) =>
  s
    ? parseDate(s).toLocaleDateString("en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : "Date not listed";
export function Header({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {action}
    </div>
  );
}
export function Hint({ login }: { login: () => void }) {
  return (
    <div className="signin-hint">
      <LockKeyhole size={17} />
      <span>Sign in to see your class timetable.</span>
      <button onClick={login}>
        Sign in <ArrowRight size={14} />
      </button>
    </div>
  );
}
export function ErrorBox({
  error,
  retry,
}: {
  error: string;
  retry?: () => void;
}) {
  return (
    <div className="error-banner">
      <AlertCircle size={18} />
      <span>{error}</span>
      {retry && <button onClick={retry}>Try again</button>}
    </div>
  );
}
export function Empty({
  icon: Icon = FileText,
  title,
  description,
}: {
  icon?: any;
  title: string;
  description: string;
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">
        <Icon size={21} />
      </div>
      <b>{title}</b>
      <p>{description}</p>
    </div>
  );
}
export function Loading({
  label = "Loading campus information",
}: {
  label?: string;
}) {
  return (
    <div className="loading">
      <LoaderCircle size={18} className="spin" />
      {label}
    </div>
  );
}

/** Link to the page a document was retrieved from. Shown only for web addresses. */
export function OriginLink({ url }: { url?: string | null }) {
  if (!url || !/^https:\/\//i.test(url)) return null;
  return (
    <a
      className="link-btn"
      href={url}
      target="_blank"
      rel="noopener noreferrer"
    >
      <Globe size={13} /> {new URL(url).hostname}
    </a>
  );
}
