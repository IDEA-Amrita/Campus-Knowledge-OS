import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  Bell,
  BookMarked,
  BookOpen,
  Building2,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Clock3,
  Command,
  Compass,
  ExternalLink,
  FileCheck2,
  FileText,
  Filter,
  GraduationCap,
  LayoutDashboard,
  LoaderCircle,
  LockKeyhole,
  LogIn,
  LogOut,
  MapPin,
  Menu,
  MessageCircle,
  RefreshCw,
  Search,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Upload,
  UserRound,
  X,
} from "lucide-react";
import { api, asArray, messageOf, paths, query, session } from "./api";
type User = {
  id: string;
  role: string;
  department_code?: string | null;
  regulation_year?: string | null;
};
type View =
  | "Overview"
  | "Ask campus"
  | "Curriculum"
  | "Announcements"
  | "Question papers"
  | "Campus guide"
  | "Timetable"
  | "Calendar"
  | "Document library"
  | "Admin tools";
const nav: { label: View; icon: any; group: string }[] = [
  { label: "Overview", icon: LayoutDashboard, group: "Workspace" },
  { label: "Ask campus", icon: MessageCircle, group: "Workspace" },
  { label: "Curriculum", icon: GraduationCap, group: "Explore" },
  { label: "Announcements", icon: Bell, group: "Explore" },
  { label: "Question papers", icon: BookOpen, group: "Explore" },
  { label: "Campus guide", icon: MapPin, group: "Explore" },
  { label: "Timetable", icon: Clock3, group: "Your campus" },
  { label: "Calendar", icon: CalendarDays, group: "Your campus" },
  { label: "Document library", icon: FileText, group: "Manage" },
  { label: "Admin tools", icon: Settings2, group: "Manage" },
];
const today = () =>
  new Date().toLocaleDateString("en-IN", {
    weekday: "long",
    month: "long",
    day: "numeric",
  });
// Keep date-only API filters in the user's local calendar instead of turning
// local midnight into the previous UTC date (which happens in Asia/Kolkata).
const localDate = (value: Date) => {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};
const greeting = () =>
  new Date().getHours() < 12
    ? "Good morning"
    : new Date().getHours() < 18
      ? "Good afternoon"
      : "Good evening";
const cap = (s?: string) =>
  s ? s.replaceAll("_", " ").replace(/\b\w/g, (x) => x.toUpperCase()) : "";
const parseDate = (value: string) => {
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return dateOnly
    ? new Date(Number(dateOnly[1]), Number(dateOnly[2]) - 1, Number(dateOnly[3]))
    : new Date(value);
};
const date = (s?: string) =>
  s
    ? parseDate(s).toLocaleDateString("en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : "Date not listed";
export default function App() {
  const [view, setView] = useState<View>("Overview"),
    [user, setUser] = useState<User | null>(null),
    [auth, setAuth] = useState(false),
    [mobile, setMobile] = useState(false),
    [health, setHealth] = useState("checking"),
    [healthError, setHealthError] = useState(""),
    [toast, setToast] = useState(""),
    [refresh, setRefresh] = useState(0);
  const admin =
    user?.role === "department_admin" || user?.role === "platform_admin";
  const notify = useCallback((s: string) => {
    setToast(s);
    setTimeout(() => setToast(""), 4000);
  }, []);
  useEffect(() => {
    setHealth("checking");
    setHealthError("");
    api<any>(paths.health)
      .then((r) => {
        if (r.status === "ok") setHealth("online");
        else {
          setHealth("offline");
          setHealthError(
            "The API responded, but PostgreSQL is unavailable. Start the database and API.",
          );
        }
      })
      .catch((error) => {
        setHealth("offline");
        setHealthError(messageOf(error));
      });
  }, [refresh]);
  useEffect(() => {
    if (session.token())
      api<any>(paths.me)
        .then((r) => setUser(r.user))
        .catch(() => session.save(null));
  }, []);
  useEffect(() => {
    const expireSession = () => {
      setUser(null);
      notify("Your session expired. Sign in again to continue.");
    };
    window.addEventListener("campus-os-session-expired", expireSession);
    return () =>
      window.removeEventListener("campus-os-session-expired", expireSession);
  }, [notify]);
  useEffect(() => setMobile(false), [view]);
  const logout = async () => {
    try {
      await api(paths.logout, { method: "POST" });
    } catch {}
    session.save(null);
    setUser(null);
    notify("You’re signed out.");
  };
  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobile ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-mark">
            <Compass size={20} />
          </div>
          <span>
            campus<span className="brand-light">OS</span>
          </span>
          <button
            className="icon-btn sidebar-close"
            onClick={() => setMobile(false)}
          >
            <X size={18} />
          </button>
        </div>
        <div className="workspace-switch">
          <div className="workspace-avatar">A</div>
          <div>
            <b>Your campus</b>
            <small>Student workspace</small>
          </div>
          <ChevronDown size={15} />
        </div>
        <nav className="side-nav">
          {[
            "Workspace",
            "Explore",
            "Your campus",
            ...(admin ? ["Manage"] : []),
          ].map((g) => (
            <section className="nav-group" key={g}>
              <div className="nav-label">{g}</div>
              {nav
                .filter(
                  (n) =>
                    n.group === g && (n.label !== "Document library" || admin),
                )
                .map(({ label, icon: Icon }) => (
                  <button
                    key={label}
                    className={`nav-link ${view === label ? "active" : ""}`}
                    onClick={() => setView(label)}
                  >
                    <Icon size={18} />
                    <span>{label}</span>
                  </button>
                ))}
            </section>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className={`api-status ${health}`} title={healthError}>
            <span className="status-dot" />
            <div>
              <b>
                {health === "online"
                  ? "Campus API connected"
                  : health === "checking"
                    ? "Checking campus API"
                    : "Campus API unavailable"}
              </b>
              <small>
                {health === "online"
                  ? "Services are responding"
                  : health === "checking"
                    ? "Checking API connection"
                    : healthError || "API connection failed"}
              </small>
            </div>
            <button
              title="Check connection"
              onClick={() => setRefresh((x) => x + 1)}
            >
              <RefreshCw size={14} />
            </button>
          </div>
          <button
            className="help-link"
            onClick={() =>
              notify(
                "For official decisions, contact the relevant university office.",
              )
            }
          >
            <CircleHelp size={17} />
            Help & support
          </button>
          <div className="profile-row">
            <div className="profile-avatar">
              {user?.department_code?.slice(0, 2) || "S"}
            </div>
            <div className="profile-meta">
              <b>{user ? cap(user.role) : "Student guest"}</b>
              <small>
                {user?.department_code
                  ? `${user.department_code}${user.regulation_year ? ` · ${user.regulation_year} regulation` : ""}`
                  : "Sign in to your account"}
              </small>
            </div>
            <button
              className="icon-btn profile-action"
              title={user ? "Sign out" : "Sign in"}
              onClick={() => (user ? void logout() : setAuth(true))}
            >
              {user ? <LogOut size={17} /> : <LogIn size={17} />}
            </button>
          </div>
        </div>
      </aside>
      {mobile && (
        <button
          className="mobile-scrim"
          onClick={() => setMobile(false)}
          aria-label="Close menu"
        />
      )}
      <main className="main-panel">
        <header className="topbar">
          <button
            className="icon-btn mobile-menu"
            onClick={() => setMobile(true)}
          >
            <Menu size={21} />
          </button>
          <div className="breadcrumb">
            <span>Campus OS</span>
            <ChevronRight size={14} />
            <b>{view}</b>
          </div>
          <div className="top-actions">
            <button
              className="top-search"
              onClick={() => setView("Ask campus")}
            >
              <Search size={16} />
              <span>Search anything...</span>
              <kbd>
                <Command size={12} /> K
              </kbd>
            </button>
            <button
              className="icon-btn top-bell"
              onClick={() => setView("Announcements")}
            >
              <Bell size={18} />
              <i />
            </button>
            <button
              className="top-avatar"
              onClick={() =>
                user ? notify(`Signed in as ${cap(user.role)}.`) : setAuth(true)
              }
            >
              {user ? (
                user.department_code?.slice(0, 2) || "S"
              ) : (
                <UserRound size={17} />
              )}
            </button>
          </div>
        </header>
        <div className="page-content" key={view}>
          {view === "Overview" && (
            <Overview
              user={user}
              health={health}
              go={setView}
              login={() => setAuth(true)}
            />
          )}
          {view === "Ask campus" && (
            <Ask user={user} login={() => setAuth(true)} notify={notify} />
          )}
          {view === "Curriculum" && (
            <Curriculum user={user} login={() => setAuth(true)} />
          )}
          {view === "Announcements" && (
            <Announcements user={user} login={() => setAuth(true)} />
          )}
          {view === "Question papers" && (
            <Papers user={user} login={() => setAuth(true)} />
          )}
          {view === "Campus guide" && <Guide />}
          {view === "Timetable" && (
            <Timetable user={user} login={() => setAuth(true)} />
          )}
          {view === "Calendar" && (
            <CalendarPage user={user} login={() => setAuth(true)} />
          )}
          {view === "Document library" && (
            <Documents
              user={user}
              admin={admin}
              login={() => setAuth(true)}
              notify={notify}
            />
          )}
          {view === "Admin tools" && admin && <AdminTools user={user} />}
        </div>
      </main>
      {auth && (
        <Auth
          close={() => setAuth(false)}
          success={(u) => {
            setUser(u);
            setAuth(false);
            setRefresh((x) => x + 1);
            notify("Welcome to your campus workspace.");
          }}
        />
      )}
      {toast && (
        <div className="toast">
          <Check size={16} />
          {toast}
        </div>
      )}
    </div>
  );
}
function Header({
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
function Hint({ login }: { login: () => void }) {
  return (
    <div className="signin-hint">
      <LockKeyhole size={17} />
      <span>Sign in to access your personal campus workspace.</span>
      <button onClick={login}>
        Sign in <ArrowRight size={14} />
      </button>
    </div>
  );
}
function ErrorBox({ error, retry }: { error: string; retry?: () => void }) {
  return (
    <div className="error-banner">
      <AlertCircle size={18} />
      <span>{error}</span>
      {retry && <button onClick={retry}>Try again</button>}
    </div>
  );
}
function Empty({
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
function Loading({ label = "Loading campus information" }: { label?: string }) {
  return (
    <div className="loading">
      <LoaderCircle size={18} className="spin" />
      {label}
    </div>
  );
}
function Overview({
  user,
  health,
  go,
  login,
}: {
  user: User | null;
  health: string;
  go: (v: View) => void;
  login: () => void;
}) {
  const [notices, setNotices] = useState<any[]>([]),
    [courses, setCourses] = useState<any[]>([]),
    [events, setEvents] = useState<any[]>([]),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    if (!user) return;
    setLoading(true);
    const end = new Date();
    end.setDate(end.getDate() + 8);
    Promise.allSettled([
      api(`${paths.notices}?page=1&limit=4`),
      api(`${paths.courses}?page=1&limit=4`),
      api(
        `${paths.calendar}?${query({ from_date: localDate(new Date()), to_date: localDate(end) })}`,
      ),
    ])
      .then((r) => {
        if (r[0].status === "fulfilled")
          setNotices(asArray(r[0].value, "items", "notices"));
        if (r[1].status === "fulfilled")
          setCourses(asArray(r[1].value, "courses", "items"));
        if (r[2].status === "fulfilled")
          setEvents(asArray(r[2].value, "events", "items"));
        const e = r.find((x) => x.status === "rejected");
        if (e?.status === "rejected") setError(messageOf(e.reason));
      })
      .finally(() => setLoading(false));
  }, [user?.id]);
  return (
    <>
      <div className="welcome-row">
        <div>
          <div className="eyebrow">
            {today()} <span>·</span> YOUR CAMPUS, CONNECTED
          </div>
          <h1>
            {greeting()}
            {user ? `, ${user.department_code || "student"}` : ""}
            <i>.</i>
          </h1>
          <p>Clarity for campus life starts here.</p>
        </div>
        <div className="welcome-orb">
          <div className="orb-ring ring-one" />
          <div className="orb-ring ring-two" />
          <div className="orb-center">
            <Compass size={29} />
          </div>
          <span className="orb-spark spark-a">✦</span>
          <span className="orb-spark spark-b">✧</span>
        </div>
      </div>
      {!user && <Hint login={login} />}
      <section className="hero-card">
        <div className="hero-content">
          <div className="hero-pill">
            <Sparkles size={13} /> YOUR CAMPUS KNOWLEDGE, CONNECTED
          </div>
          <h2>
            Find the clarity
            <br />
            you’re looking for.
          </h2>
          <p>
            Ask a question and explore the official campus sources behind the
            answer.
          </p>
          <button className="hero-search" onClick={() => go("Ask campus")}>
            <Search size={18} />
            <span>Ask anything about campus...</span>
            <kbd>↵</kbd>
          </button>
          <div className="hero-foot">
            <span>
              <ShieldCheck size={15} /> Evidence from campus sources
            </span>
            <span>
              <i className={`mini-dot ${health === "online" ? "green" : ""}`} />
              {health === "online" ? "Live connection" : "Connection status"}
            </span>
          </div>
        </div>
        <div className="hero-art">
          <div className="hero-sun" />
          <div className="hero-arch arch-outer" />
          <div className="hero-arch arch-inner" />
          <div className="hero-book book-one">
            <BookOpen size={24} />
          </div>
          <div className="hero-book book-two">
            <FileCheck2 size={22} />
          </div>
          <div className="hero-note note-one">
            <span>
              <Check size={12} />
            </span>
            <div>
              <b>Source checked</b>
              <small>Campus source material</small>
            </div>
          </div>
          <div className="hero-note note-two">
            <span>
              <Sparkles size={14} />
            </span>
            <div>
              <b>Clear next steps</b>
              <small>Context you can trust</small>
            </div>
          </div>
          <div className="art-star star-one">✦</div>
          <div className="art-star star-two">✧</div>
        </div>
      </section>
      {error && <ErrorBox error={error} />}
      <div className="section-heading">
        <div>
          <div className="eyebrow">MADE FOR YOUR CAMPUS DAY</div>
          <h2>Jump back in</h2>
        </div>
        <button className="text-button" onClick={() => go("Ask campus")}>
          Explore all <ArrowRight size={15} />
        </button>
      </div>
      <section className="feature-grid">
        <Feature
          icon={MessageCircle}
          tint="mint"
          label="Ask campus"
          desc="Find answers in trusted campus sources."
          hint="Search with evidence"
          click={() => go("Ask campus")}
        />
        <Feature
          icon={GraduationCap}
          tint="lavender"
          label="Curriculum"
          desc="Explore courses, credits and study plans."
          hint={
            courses.length
              ? `${courses.length} courses found`
              : "Course information"
          }
          click={() => go("Curriculum")}
        />
        <Feature
          icon={Bell}
          tint="peach"
          label="Announcements"
          desc="Keep up with current campus updates."
          hint={
            notices.length
              ? `${notices.length} current updates`
              : "Latest updates"
          }
          click={() => go("Announcements")}
        />
        <Feature
          icon={BookMarked}
          tint="blue"
          label="Question papers"
          desc="Search past papers and topic questions."
          hint="Find practice material"
          click={() => go("Question papers")}
        />
      </section>
      <section className="overview-bottom">
        <div className="surface-card updates-card">
          <div className="card-heading">
            <div>
              <span className="card-kicker">STAY IN THE LOOP</span>
              <h3>Recent announcements</h3>
            </div>
            <button
              className="icon-btn subtle"
              onClick={() => go("Announcements")}
            >
              <ArrowRight size={17} />
            </button>
          </div>
          {!user ? (
            <div className="compact-empty">
              <Bell size={17} />
              <span>Sign in to see the latest campus updates.</span>
              <button onClick={login}>Sign in</button>
            </div>
          ) : loading ? (
            <Loading label="Fetching updates" />
          ) : notices.length ? (
            notices.slice(0, 3).map((n, i) => (
              <div className="notice-row" key={n.id || i}>
                <div className={`notice-icon n-${i % 3}`}>
                  <FileText size={17} />
                </div>
                <div className="notice-copy">
                  <b>{n.title || n.document_name || "Campus announcement"}</b>
                  <small>
                    {n.issuing_authority || "Campus update"} ·{" "}
                    {date(n.issue_date || n.created_at)}
                  </small>
                </div>
                <ArrowUpRight size={15} className="row-arrow" />
              </div>
            ))
          ) : (
            <Empty
              icon={Bell}
              title="No current announcements"
              description="New campus updates appear here when available."
            />
          )}
        </div>
        <div className="surface-card day-card">
          <div className="card-heading">
            <div>
              <span className="card-kicker">YOUR CAMPUS DAY</span>
              <h3>Coming up</h3>
            </div>
            <button className="icon-btn subtle" onClick={() => go("Calendar")}>
              <ArrowRight size={17} />
            </button>
          </div>
          {!user ? (
            <div className="compact-empty">
              <CalendarDays size={17} />
              <span>Sign in to view upcoming campus events.</span>
              <button onClick={login}>Sign in</button>
            </div>
          ) : loading ? (
            <Loading label="Checking your calendar" />
          ) : events.length ? (
            events.slice(0, 3).map((e, i) => (
              <div className="event-row" key={e.id || i}>
                <div className="event-date">
                  <b>{parseDate(e.starts_at || e.date).getDate()}</b>
                  <small>
                    {parseDate(e.starts_at || e.date).toLocaleDateString("en", {
                      month: "short",
                    })}
                  </small>
                </div>
                <div>
                  <b>{e.title || "Campus event"}</b>
                  <small>
                    {e.event_type || "Campus event"} ·{" "}
                    {e.starts_at
                      ? new Date(e.starts_at).toLocaleTimeString("en-IN", {
                          hour: "numeric",
                          minute: "2-digit",
                        })
                      : "Time not listed"}
                  </small>
                </div>
              </div>
            ))
          ) : (
            <Empty
              icon={CalendarDays}
              title="No upcoming events listed"
              description="Your campus calendar is clear for now."
            />
          )}
        </div>
      </section>
      <div className="dashboard-footer">
        <span>Campus OS brings campus information into focus.</span>
        <span>
          <ShieldCheck size={14} /> Campus sources, clearer decisions
        </span>
      </div>
    </>
  );
}
function Feature({
  icon: Icon,
  tint,
  label,
  desc,
  hint,
  click,
}: {
  icon: any;
  tint: string;
  label: string;
  desc: string;
  hint: string;
  click: () => void;
}) {
  return (
    <button className="feature-card" onClick={click}>
      <div className={`feature-icon ${tint}`}>
        <Icon size={19} />
      </div>
      <div className="feature-arrow">
        <ArrowUpRight size={17} />
      </div>
      <b>{label}</b>
      <p>{desc}</p>
      <div className="feature-hint">
        <i className={`feature-dot ${tint}`} />
        {hint}
      </div>
    </button>
  );
}
function Auth({
  close,
  success,
}: {
  close: () => void;
  success: (u: User) => void;
}) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api<any>(paths.login, {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      session.save(r.access_token, r.expires_in);
      success(r.user);
    } catch (x) {
      setError(messageOf(x));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <form className="auth-modal" onSubmit={submit}>
        <button className="modal-close icon-btn" type="button" onClick={close}>
          <X size={18} />
        </button>
        <div className="auth-logo">
          <Compass size={20} />
        </div>
        <div className="eyebrow">WELCOME TO CAMPUS OS</div>
        <h2>Sign in to your campus</h2>
        <p>Use the account provided by your campus administrator.</p>
        {error && <ErrorBox error={error} />}
        <label>
          Email address
          <input
            type="email"
            autoFocus
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@campus.edu"
          />
        </label>
        <label>
          Password
          <input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Your password"
          />
        </label>
        <button className="primary-btn full-btn" disabled={busy}>
          {busy ? (
            <>
              <LoaderCircle className="spin" size={17} /> Signing in…
            </>
          ) : (
            <>
              Continue <ArrowRight size={16} />
            </>
          )}
        </button>
        <div className="auth-foot">
          <LockKeyhole size={13} /> Campus credentials stay private
        </div>
      </form>
    </div>
  );
}
function Answer({
  data,
  module,
  notify,
}: {
  data: any;
  module: string;
  notify: (s: string) => void;
}) {
  const cur = module === "curriculum",
    cit = asArray(data, "citations"),
    res = asArray(data, "results"),
    sources = cur ? cit : res;
  return (
    <div className="answer-card">
      <div className="answer-head">
        <span className="answer-badge">
          <ShieldCheck size={13} />
          {cur ? "Curriculum response" : "Campus source results"}
        </span>
        {cur && data.confidence && (
          <span className={`confidence ${data.confidence}`}>
            {data.confidence} confidence
          </span>
        )}
      </div>
      {cur ? (
        data.abstained ? (
          <div className="abstain-copy">
            <b>We couldn’t confirm an answer from available evidence.</b>
            <p>
              {data.abstention_reason ||
                "Try a more specific query or contact your academic office."}
            </p>
          </div>
        ) : (
          <p className="answer-copy">{data.answer}</p>
        )
      ) : res.length ? (
        <p className="answer-copy">
          I found {res.length} source passages related to your question. Review
          the passages below to see the original evidence.
        </p>
      ) : (
        <div className="abstain-copy">
          <b>No matching campus sources found.</b>
          <p>Try different keywords or choose a specific source area.</p>
        </div>
      )}
      {sources.length > 0 && (
        <div className="citation-list">
          {sources.map((s: any, i: number) => (
            <div
              className="citation-item"
              key={s.chunk_id || s.document_id || i}
            >
              <div className="citation-icon">
                <FileText size={15} />
              </div>
              <div className="citation-body">
                <b>{s.document_name || "Campus document"}</b>
                <small>
                  {[
                    s.section,
                    s.page
                      ? `Page ${s.page}`
                      : s.page_number
                        ? `Page ${s.page_number}`
                        : null,
                  ]
                    .filter(Boolean)
                    .join(" · ") || "Campus source"}
                </small>
                <p>{s.excerpt || s.content}</p>
              </div>
              <button
                className="icon-btn cite-open"
                title="Source location"
                onClick={() =>
                  notify(
                    "The source excerpt is shown. Full document links are not exposed by this API yet.",
                  )
                }
              >
                <ExternalLink size={14} />
              </button>
            </div>
          ))}
        </div>
      )}
      {cur && cit.length > 0 && (
        <div className="evidence-foot">
          <ShieldCheck size={13} /> Check that the source scope matches your
          course and regulation.
        </div>
      )}
    </div>
  );
}
function Ask({
  user,
  login,
  notify,
}: {
  user: User | null;
  login: () => void;
  notify: (s: string) => void;
}) {
  const [input, setInput] = useState(""),
    [module, setModule] = useState("auto"),
    [msgs, setMsgs] = useState<any[]>([]),
    [busy, setBusy] = useState(false);
  const send = async (text = input) => {
    if (!text.trim()) return;
    if (!user) {
      login();
      return;
    }
    setInput("");
    setMsgs((m) => [...m, { role: "user", text, id: Date.now() }]);
    setBusy(true);
    try {
      const data =
        module === "curriculum"
          ? await api(paths.curriculumQuery, {
              method: "POST",
              body: JSON.stringify({
                query: text.trim(),
                department_code: user.department_code,
                regulation_year: user.regulation_year,
              }),
            })
          : await api(paths.search, {
              method: "POST",
              body: JSON.stringify({ query: text.trim(), module, limit: 8 }),
            });
      setMsgs((m) => [
        ...m,
        { role: "assistant", data, module, id: Date.now() + 1 },
      ]);
    } catch (e) {
      setMsgs((m) => [
        ...m,
        { role: "error", text: messageOf(e), id: Date.now() + 1 },
      ]);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Header
        eyebrow="CAMPUS KNOWLEDGE, WITH CONTEXT"
        title="Ask campus"
        description="Search authorized campus sources and inspect the evidence behind every result."
      />
      <div className="ask-shell">
        <div className="ask-intro">
          <div className="ask-orb">
            <Sparkles size={20} />
          </div>
          <h2>What would you like to know?</h2>
          <p>
            Start with a question. We’ll look for relevant campus material and
            show where it came from.
          </p>
          <div className="chip-row">
            {[
              ["curriculum", "Curriculum"],
              ["notice", "Announcements"],
              ["pyq", "Question papers"],
            ].map(([v, l]) => (
              <button
                key={v}
                className={`topic-chip ${module === v ? "selected" : ""}`}
                onClick={() => setModule(v)}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
        <div className="chat-thread">
          {msgs.map((m) => (
            <div className={`chat-message ${m.role}`} key={m.id}>
              {m.role === "user" ? (
                <>
                  <div className="message-avatar user-avatar">
                    {user?.department_code?.slice(0, 2) || "S"}
                  </div>
                  <div className="message-bubble">{m.text}</div>
                </>
              ) : m.role === "error" ? (
                <div className="message-error">
                  <AlertCircle size={16} />
                  {m.text}
                </div>
              ) : (
                <>
                  <div className="message-avatar assistant-avatar">
                    <Sparkles size={16} />
                  </div>
                  <Answer data={m.data} module={m.module} notify={notify} />
                </>
              )}
            </div>
          ))}
          {busy && (
            <div className="chat-message assistant">
              <div className="message-avatar assistant-avatar">
                <Sparkles size={16} />
              </div>
              <div className="message-bubble typing">
                <LoaderCircle className="spin" size={16} /> Searching campus
                sources…
              </div>
            </div>
          )}
        </div>
        {!user && (
          <div className="chat-login">
            <LockKeyhole size={16} /> Sign in to search sources for your campus.{" "}
            <button onClick={login}>Sign in</button>
          </div>
        )}
        <form
          className="ask-composer"
          onSubmit={(e) => {
            e.preventDefault();
            void send();
          }}
        >
          <textarea
            rows={2}
            placeholder="Ask a question about your campus…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void send();
              }
            }}
          />
          <div className="composer-bottom">
            <label className="module-select">
              <Filter size={14} />
              <select
                value={module}
                onChange={(e) => setModule(e.target.value)}
              >
                <option value="auto">All sources</option>
                <option value="curriculum">Curriculum answer</option>
                <option value="notice">Announcements</option>
                <option value="pyq">Question papers</option>
              </select>
              <ChevronDown size={13} />
            </label>
            <span className="composer-tip">
              Enter to send · Shift + Enter for a new line
            </span>
            <button className="send-btn" disabled={!input.trim() || busy}>
              <Send size={16} />
            </button>
          </div>
        </form>
        {!msgs.length && (
          <div className="suggestions">
            {[
              "What are the prerequisites for a course?",
              "Find the latest academic announcements",
              "Show campus services and facilities",
            ].map((s) => (
              <button key={s} onClick={() => void send(s)}>
                {s}
                <ArrowUpRight size={13} />
              </button>
            ))}
          </div>
        )}
        <div className="source-note">
          <ShieldCheck size={14} /> Evidence depends on available campus
          sources. Confirm high-impact decisions with the responsible university
          office.
        </div>
      </div>
    </>
  );
}
function Curriculum({ user, login }: { user: User | null; login: () => void }) {
  const [courses, setCourses] = useState<any[]>([]),
    [total, setTotal] = useState(0),
    [page, setPage] = useState(1),
    [semester, setSemester] = useState(""),
    [search, setSearch] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [selected, setSelected] = useState<any>(null),
    [question, setQuestion] = useState(""),
    [answer, setAnswer] = useState<any>(null),
    [asking, setAsking] = useState(false);
  const load = useCallback(async () => {
    if (!user) return;
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.courses}?${query({ page, limit: 12, semester: semester || undefined, department_code: user.department_code || undefined, regulation_year: user.regulation_year || undefined })}`,
      );
      setCourses(asArray(d, "courses", "items"));
      setTotal(d.total || d.count || 0);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, page, semester]);
  useEffect(() => {
    void load();
  }, [load]);
  const filtered = useMemo(
    () =>
      courses.filter((c) =>
        `${c.course_code} ${c.course_name}`
          .toLowerCase()
          .includes(search.toLowerCase()),
      ),
    [courses, search],
  );
  const ask = async (e: FormEvent) => {
    e.preventDefault();
    if (!user || !question.trim()) return;
    setAsking(true);
    setAnswer(null);
    try {
      setAnswer(
        await api(paths.curriculumQuery, {
          method: "POST",
          body: JSON.stringify({
            query: question,
            department_code: user.department_code,
            regulation_year: user.regulation_year,
            semester: semester ? Number(semester) : undefined,
          }),
        }),
      );
    } catch (x) {
      setError(messageOf(x));
    } finally {
      setAsking(false);
    }
  };
  return (
    <>
      <Header
        eyebrow="ACADEMIC EXPLORER"
        title="Curriculum"
        description="Explore your courses and ask evidence-based questions about academic requirements."
        action={
          <span className="term-chip">
            <GraduationCap size={15} />
            {user?.regulation_year
              ? `${user.regulation_year} regulation`
              : "Course catalogue"}
          </span>
        }
      />
      {!user && <Hint login={login} />}
      <section className="curriculum-query surface-card">
        <div className="query-title">
          <div className="feature-icon lavender">
            <Sparkles size={19} />
          </div>
          <div>
            <h3>Ask about your curriculum</h3>
            <p>
              Get an answer grounded in the curriculum documents available to
              your account.
            </p>
          </div>
        </div>
        <form className="inline-query" onSubmit={ask}>
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g. What are the prerequisites for this course?"
            disabled={!user}
          />
          <button
            className="primary-btn"
            disabled={!user || !question.trim() || asking}
          >
            {asking ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <>
                <Search size={15} /> Ask
              </>
            )}
          </button>
        </form>
        {answer && (
          <div className="curriculum-answer">
            <Answer data={answer} module="curriculum" notify={() => {}} />
          </div>
        )}
      </section>
      <section className="surface-card courses-card">
        <div className="card-heading">
          <div>
            <span className="card-kicker">YOUR PROGRAMME</span>
            <h3>
              Course catalogue{" "}
              <span className="result-count">{total || courses.length}</span>
            </h3>
          </div>
          <div className="course-filters">
            <label className="mini-search">
              <Search size={15} />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Find a course"
              />
            </label>
            <select
              value={semester}
              onChange={(e) => {
                setSemester(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All semesters</option>
              {Array.from({ length: 12 }, (_, i) => (
                <option key={i + 1} value={i + 1}>
                  Semester {i + 1}
                </option>
              ))}
            </select>
          </div>
        </div>
        {error && <ErrorBox error={error} retry={() => void load()} />}
        {busy ? (
          <Loading label="Loading curriculum" />
        ) : !user ? (
          <div className="locked-empty">
            <LockKeyhole size={20} />
            <b>Sign in to browse course information</b>
            <span>
              Course access follows your department and regulation scope.
            </span>
            <button onClick={login}>Sign in</button>
          </div>
        ) : filtered.length ? (
          <>
            <div className="course-table">
              <div className="course-table-head">
                <span>COURSE</span>
                <span>SEMESTER</span>
                <span>TYPE</span>
                <span>CREDITS</span>
                <span />
              </div>
              {filtered.map((c, i) => (
                <button
                  className="course-table-row"
                  key={c.course_code || i}
                  onClick={() => setSelected(c)}
                >
                  <div className="course-name">
                    <div className={`course-code-icon ci-${i % 4}`}>
                      <BookOpen size={16} />
                    </div>
                    <div>
                      <b>{c.course_name}</b>
                      <small>
                        {c.course_code}
                        {c.prerequisites_raw
                          ? ` · Prerequisite: ${c.prerequisites_raw}`
                          : ""}
                      </small>
                    </div>
                  </div>
                  <span>{c.semester ? `Semester ${c.semester}` : "—"}</span>
                  <span>
                    <i
                      className={`type-pill ${String(c.course_type || "").toLowerCase()}`}
                    >
                      {c.course_type || "Course"}
                    </i>
                  </span>
                  <span className="credits-cell">
                    {c.credits ?? "—"} <small>cr</small>
                  </span>
                  <ChevronRight size={16} className="table-arrow" />
                </button>
              ))}
            </div>
            <div className="table-footer">
              <span>
                Showing {filtered.length} of {total || filtered.length}{" "}
                available courses
              </span>
              <div>
                <button
                  className="icon-btn pager"
                  onClick={() => setPage(Math.max(1, page - 1))}
                  disabled={page === 1}
                >
                  <ChevronLeft size={16} />
                </button>
                <span>Page {page}</span>
                <button
                  className="icon-btn pager"
                  onClick={() => setPage(page + 1)}
                  disabled={courses.length < 12}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            </div>
          </>
        ) : (
          <Empty
            icon={GraduationCap}
            title="No courses in this view"
            description="Try another semester or check back when curriculum data is available."
          />
        )}
      </section>
      {selected && (
        <div
          className="modal-backdrop"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setSelected(null);
          }}
        >
          <div className="detail-modal">
            <button
              className="modal-close icon-btn"
              onClick={() => setSelected(null)}
            >
              <X size={18} />
            </button>
            <div className="feature-icon lavender">
              <BookOpen size={19} />
            </div>
            <div className="eyebrow">COURSE DETAILS</div>
            <h2>{selected.course_name}</h2>
            <p className="course-detail-code">
              {selected.course_code} ·{" "}
              {selected.semester
                ? `Semester ${selected.semester}`
                : "Semester not specified"}
            </p>
            <div className="detail-stats">
              <div>
                <small>CREDITS</small>
                <b>{selected.credits ?? "—"}</b>
              </div>
              <div>
                <small>COURSE TYPE</small>
                <b>{selected.course_type || "—"}</b>
              </div>
              <div>
                <small>REGULATION</small>
                <b>
                  {selected.regulation_year || user?.regulation_year || "—"}
                </b>
              </div>
            </div>
            {selected.prerequisites_raw && (
              <div className="prereq-box">
                <b>Prerequisites</b>
                <p>{selected.prerequisites_raw}</p>
              </div>
            )}
            <p className="detail-disclaimer">
              Course information reflects the campus catalogue. Verify
              requirements with the campus curriculum source.
            </p>
          </div>
        </div>
      )}
    </>
  );
}
function Announcements({
  user,
  login,
}: {
  user: User | null;
  login: () => void;
}) {
  const [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [page, setPage] = useState(1),
    [search, setSearch] = useState(""),
    [results, setResults] = useState<any[] | null>(null);
  const load = useCallback(async () => {
    if (!user) return;
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(`${paths.notices}?page=${page}&limit=20`);
      setItems(asArray(d, "items", "notices"));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, page]);
  useEffect(() => {
    void load();
  }, [load]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!user) {
      login();
      return;
    }
    if (!search.trim()) {
      setResults(null);
      return;
    }
    setBusy(true);
    try {
      const d = await api<any>(paths.noticeQuery, {
        method: "POST",
        body: JSON.stringify({ query: search, module: "notice", limit: 20 }),
      });
      setResults(asArray(d, "results", "items"));
    } catch (x) {
      setError(messageOf(x));
    } finally {
      setBusy(false);
    }
  };
  const list = results ?? items;
  return (
    <>
      <Header
        eyebrow="OFFICIAL CAMPUS UPDATES"
        title="Announcements"
        description="Current notices and circulars scoped to your campus access."
        action={
          <span className="live-label">
            <i className="status-dot green" /> CURRENT SOURCES
          </span>
        }
      />
      {!user && <Hint login={login} />}
      <form className="list-search surface-card" onSubmit={submit}>
        <Search size={17} />
        <input
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            if (!e.target.value) setResults(null);
          }}
          placeholder="Search notices by topic, date or keyword"
          disabled={!user}
        />
        <button
          className="primary-btn"
          disabled={!user || !search.trim() || busy}
        >
          Search
        </button>
      </form>
      {error && <ErrorBox error={error} retry={() => void load()} />}
      <div className="notice-list surface-card">
        {busy ? (
          <Loading label="Loading current announcements" />
        ) : !user ? (
          <div className="locked-empty">
            <LockKeyhole size={20} />
            <b>Sign in to see scoped announcements</b>
            <span>Only notices available to your account are shown.</span>
            <button onClick={login}>Sign in</button>
          </div>
        ) : list.length ? (
          list.map((n, i) => (
            <article className="announcement-item" key={n.id || i}>
              <div className={`notice-icon large n-${i % 3}`}>
                <FileText size={19} />
              </div>
              <div className="announcement-content">
                <div className="announcement-meta">
                  <span className="official-badge">
                    <ShieldCheck size={12} />
                    Campus notice
                  </span>
                  <span>{date(n.issue_date || n.created_at)}</span>
                  {n.expiry_date && (
                    <span className="expiry-label">
                      Until {date(n.expiry_date)}
                    </span>
                  )}
                </div>
                <h3>{n.title || n.document_name || "Campus notice"}</h3>
                <p>
                  {n.summary ||
                    n.description ||
                    `Issued by ${n.issuing_authority || "the university"}. Open the source document for full details and applicable conditions.`}
                </p>
                <div className="announcement-bottom">
                  <span>
                    <Building2 size={13} />
                    {n.issuing_authority || "University office"}
                  </span>
                  {n.document_name && (
                    <span>
                      <FileText size={13} />
                      {n.document_name}
                    </span>
                  )}
                </div>
              </div>
              <ChevronRight size={17} className="row-arrow" />
            </article>
          ))
        ) : (
          <Empty
            icon={Bell}
            title="Nothing to show yet"
            description="No current notices match this view. Search a topic or check back later."
          />
        )}
      </div>
      {user && (
        <div className="list-pagination">
          <span>Page {page}</span>
          <button
            className="icon-btn pager"
            disabled={page === 1}
            onClick={() => {
              setResults(null);
              setPage(page - 1);
            }}
          >
            <ChevronLeft size={16} />
          </button>
          <button
            className="icon-btn pager"
            disabled={items.length < 20}
            onClick={() => {
              setResults(null);
              setPage(page + 1);
            }}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
    </>
  );
}
function Papers({ user, login }: { user: User | null; login: () => void }) {
  const [term, setTerm] = useState(""),
    [branch, setBranch] = useState(""),
    [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [searched, setSearched] = useState(false);
  const search = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!user) {
      login();
      return;
    }
    setBusy(true);
    setError("");
    setSearched(true);
    try {
      const d = await api<any>(paths.pyqSearch, {
        method: "POST",
        body: JSON.stringify({
          query: term.trim() || "past examination questions",
          branches: branch ? [branch] : undefined,
          limit: 30,
        }),
      });
      setItems(asArray(d, "results", "questions", "items"));
    } catch (x) {
      setError(messageOf(x));
      setItems([]);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (user) void search();
  }, [user?.id]);
  return (
    <>
      <Header
        eyebrow="PRACTICE WITH CONTEXT"
        title="Question papers"
        description="Search authorized past papers and question-level results by topic or subject."
        action={
          <span className="coming-label">
            <BookOpen size={14} /> PILOT COLLECTION
          </span>
        }
      />
      {!user && <Hint login={login} />}
      <div className="pyq-hero">
        <div className="pyq-decoration">
          <div className="pyq-circle c1" />
          <div className="pyq-circle c2" />
          <BookOpen size={36} />
        </div>
        <div>
          <div className="eyebrow">YOUR PRACTICE LIBRARY</div>
          <h2>
            Find questions that
            <br />
            match what you’re learning.
          </h2>
          <p>
            Search by topic, course or concept. Results depend on papers
            authorized and indexed for your campus.
          </p>
        </div>
      </div>
      <form className="pyq-search surface-card" onSubmit={search}>
        <div className="pyq-search-main">
          <Search size={19} />
          <input
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder="Try “data structures”, “AVL trees” or a course code"
            disabled={!user}
          />
        </div>
        <div className="pyq-search-filters">
          <select
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            disabled={!user}
          >
            <option value="">All available branches</option>
            {["CSE", "ECE", "EEE", "ME", "CIVIL", "AI", "DS"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
          <button className="primary-btn" disabled={!user || busy}>
            {busy ? (
              <LoaderCircle className="spin" size={16} />
            ) : (
              <>
                <Search size={15} /> Find questions
              </>
            )}
          </button>
        </div>
      </form>
      {error && <ErrorBox error={error} retry={() => void search()} />}
      {busy ? (
        <Loading label="Searching authorized question papers" />
      ) : !user ? (
        <div className="locked-empty">
          <LockKeyhole size={20} />
          <b>Sign in to search question papers</b>
          <span>Search results respect your campus document permissions.</span>
        </div>
      ) : items.length ? (
        <div className="pyq-results">
          {items.map((q, i) => (
            <article className="question-result surface-card" key={q.id || i}>
              <div className="question-top">
                <span className="question-tag">
                  {q.subject_code || q.subject_name || "Question paper"}
                </span>
                <span>{q.academic_year || q.year || "Year not listed"}</span>
              </div>
              <p>
                {q.question_text ||
                  q.content ||
                  q.excerpt ||
                  q.title ||
                  "Question match"}
              </p>
              <div className="question-foot">
                <span>
                  <BookOpen size={13} />
                  {q.branch || "Campus paper"}
                </span>
                {q.question_number && (
                  <span>
                    Question {q.question_number}
                    {q.sub_question ? `(${q.sub_question})` : ""}
                  </span>
                )}
                {q.page_number && <span>Page {q.page_number}</span>}
                {q.marks != null && <span>{q.marks} marks</span>}
                {q.topic_tag && (
                  <span className="topic-tag">{q.topic_tag}</span>
                )}
              </div>
            </article>
          ))}
        </div>
      ) : (
        <Empty
          icon={searched ? Search : BookOpen}
          title={
            searched
              ? "No matching questions found"
              : "Search your question library"
          }
          description={
            searched
              ? "Try a broader topic or another course. Only indexed, authorized papers can be searched."
              : "The available papers depend on the campus collection and your access permissions."
          }
        />
      )}
    </>
  );
}
function Guide() {
  const [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [category, setCategory] = useState("");
  const load = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.campusInfo}?${query({ category: category || undefined })}`,
      );
      setItems(asArray(d, "items", "results", "information"));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [category]);
  useEffect(() => {
    void load();
  }, [load]);
  const categories = Array.from(
    new Set(items.map((x) => x.category).filter(Boolean)),
  );
  return (
    <>
      <Header
        eyebrow="GET TO KNOW YOUR CAMPUS"
        title="Campus guide"
        description="Find campus facilities and services from approved university information."
        action={
          <span className="live-label">
            <i className="status-dot green" /> CAMPUS DIRECTORY
          </span>
        }
      />
      {error && <ErrorBox error={error} retry={() => void load()} />}
      <div className="guide-toolbar">
        <div>
          <span className="guide-count">
            {items.length} {items.length === 1 ? "listing" : "listings"}{" "}
            available
          </span>
          <span className="guide-access">
            Public and approved campus information
          </span>
        </div>
        <div className="filter-pills">
          <button
            className={!category ? "filter-pill active" : "filter-pill"}
            onClick={() => setCategory("")}
          >
            All
          </button>
          {categories.map((x) => (
            <button
              className={category === x ? "filter-pill active" : "filter-pill"}
              key={x}
              onClick={() => setCategory(x)}
            >
              {cap(x)}
            </button>
          ))}
        </div>
      </div>
      {busy ? (
        <Loading label="Loading campus directory" />
      ) : items.length ? (
        <div className="guide-grid">
          {items.map((x, i) => (
            <article
              className="guide-card surface-card"
              key={x.id || x.info_key || i}
            >
              <div className={`guide-icon gi-${i % 4}`}>
                <MapPin size={20} />
              </div>
              <span className="guide-category">
                {cap(x.category) || "CAMPUS INFORMATION"}
              </span>
              <h3>{x.title || x.name || cap(x.info_key)}</h3>
              <p>
                {x.content ||
                  x.description ||
                  x.data?.description ||
                  "Approved campus information. Contact the relevant campus office for current details."}
              </p>
              {x.data &&
                Object.entries(x.data)
                  .filter(
                    ([k, v]) => k !== "description" && typeof v !== "object",
                  )
                  .slice(0, 3)
                  .map(([k, v]) => (
                    <div className="guide-detail" key={k}>
                      <span>{cap(k)}</span>
                      <b>{String(v)}</b>
                    </div>
                  ))}
              {x.valid_until && (
                <div className="source-validity">
                  Valid through {date(x.valid_until)}
                </div>
              )}
            </article>
          ))}
        </div>
      ) : (
        <Empty
          icon={MapPin}
          title="Campus guide is taking shape"
          description="Approved campus services and locations appear here once added to the information directory."
        />
      )}
      <p className="guide-note">
        <ShieldCheck size={14} /> Only campus information made visible by the
        backend is shown.
      </p>
    </>
  );
}
function Timetable({ user, login }: { user: User | null; login: () => void }) {
  const [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [day, setDay] = useState(localDate(new Date()));
  const load = useCallback(async () => {
    if (!user) return;
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.timetable}?${query({ department_code: user.department_code || undefined, term_date: day })}`,
      );
      setItems(asArray(d, "items", "entries", "timetable"));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, day]);
  useEffect(() => {
    void load();
  }, [load]);
  const groups = useMemo(
    () =>
      items.reduce(
        (a, e) => {
          (a[e.weekday] ??= []).push(e);
          return a;
        },
        {} as Record<number, any[]>,
      ),
    [items],
  );
  const names = [
    "Sunday",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
  ];
  return (
    <>
      <Header
        eyebrow="YOUR WEEK AT A GLANCE"
        title="Timetable"
        description="A clear view of the class schedule available for your department and cohort."
        action={
          <label className="date-picker">
            <CalendarDays size={15} />
            <input
              type="date"
              value={day}
              onChange={(e) => setDay(e.target.value)}
            />
          </label>
        }
      />
      {!user && <Hint login={login} />}
      {error && <ErrorBox error={error} retry={() => void load()} />}
      {busy ? (
        <Loading label="Loading your timetable" />
      ) : !user ? (
        <div className="locked-empty surface-card">
          <LockKeyhole size={20} />
          <b>Sign in to see your timetable</b>
          <span>Class schedules follow your department and cohort access.</span>
        </div>
      ) : items.length ? (
        <div className="schedule-grid">
          {(Object.entries(groups) as [string, any[]][])
            .sort(([a], [b]) => Number(a) - Number(b))
            .map(([d, es]) => (
              <section className="schedule-day surface-card" key={d}>
                <div className="schedule-day-head">
                  <div className="day-bullet" />
                  <h3>{names[Number(d)] || "Campus day"}</h3>
                  <span>{es.length} classes</span>
                </div>
                {es
                  .sort((a, b) =>
                    String(a.starts_at).localeCompare(String(b.starts_at)),
                  )
                  .map((e, i) => (
                    <article className="class-entry" key={e.id || i}>
                      <div className="class-time">
                        {String(e.starts_at || "").slice(0, 5)}
                        <span>to</span>
                        {String(e.ends_at || "").slice(0, 5)}
                      </div>
                      <div className="class-color" />
                      <div className="class-info">
                        <b>{e.title}</b>
                        <small>
                          {e.course_code || e.department_code || "Campus class"}
                          {e.room ? ` · ${e.room}` : ""}
                        </small>
                      </div>
                    </article>
                  ))}
              </section>
            ))}
        </div>
      ) : (
        <div className="surface-card empty-wrap">
          <Empty
            icon={Clock3}
            title="No classes on the schedule"
            description="There are no timetable entries for this date and campus scope."
          />
        </div>
      )}
    </>
  );
}
function CalendarPage({
  user,
  login,
}: {
  user: User | null;
  login: () => void;
}) {
  const [month, setMonth] = useState(new Date()),
    [events, setEvents] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const first = new Date(month.getFullYear(), month.getMonth(), 1),
    last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
  const load = useCallback(async () => {
    if (!user) return;
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.calendar}?${query({ from_date: localDate(first), to_date: localDate(last) })}`,
      );
      setEvents(asArray(d, "events", "items"));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, month.getMonth(), month.getFullYear()]);
  useEffect(() => {
    void load();
  }, [load]);
  const pad = (first.getDay() + 6) % 7;
  const cells: (Date | null)[] = [
    ...Array(pad).fill(null),
    ...Array.from(
      { length: last.getDate() },
      (_, i) => new Date(first.getFullYear(), first.getMonth(), i + 1),
    ),
  ];
  while (cells.length % 7) cells.push(null);
  return (
    <>
      <Header
        eyebrow="IMPORTANT DATES, ALL IN ONE PLACE"
        title="Campus calendar"
        description="Academic and campus events available to your account."
        action={
          <div className="month-switch">
            <button
              className="icon-btn pager"
              onClick={() =>
                setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))
              }
            >
              <ChevronLeft size={16} />
            </button>
            <b>
              {month.toLocaleDateString("en-IN", {
                month: "long",
                year: "numeric",
              })}
            </b>
            <button
              className="icon-btn pager"
              onClick={() =>
                setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))
              }
            >
              <ChevronRight size={16} />
            </button>
          </div>
        }
      />
      {!user && <Hint login={login} />}
      {error && <ErrorBox error={error} retry={() => void load()} />}
      {busy ? (
        <Loading label="Loading campus calendar" />
      ) : (
        <div className="calendar-layout">
          <section className="calendar-grid surface-card">
            <div className="calendar-weekdays">
              {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((x) => (
                <span key={x}>{x}</span>
              ))}
            </div>
            <div className="calendar-days">
              {cells.map((d, i) => {
                const ev = d
                  ? events.filter(
                      (e) =>
                        parseDate(e.starts_at || e.date).toDateString() ===
                        d.toDateString(),
                    )
                  : [];
                return (
                  <div
                    key={i}
                    className={`calendar-cell ${!d ? "blank" : ""} ${d?.toDateString() === new Date().toDateString() ? "today" : ""}`}
                  >
                    <span>{d?.getDate()}</span>
                    {ev.slice(0, 2).map((e, j) => (
                      <div
                        className={`calendar-event ce-${j}`}
                        title={e.title}
                        key={e.id || j}
                      >
                        {e.title}
                      </div>
                    ))}
                    {ev.length > 2 && <small>+{ev.length - 2} more</small>}
                  </div>
                );
              })}
            </div>
          </section>
          <aside className="calendar-upcoming surface-card">
            <span className="card-kicker">THIS MONTH</span>
            <h3>Campus dates</h3>
            {events.length ? (
              events.slice(0, 8).map((e, i) => (
                <div className="calendar-event-row" key={e.id || i}>
                  <div className="event-date">
                    <b>{parseDate(e.starts_at || e.date).getDate()}</b>
                    <small>
                      {parseDate(e.starts_at || e.date).toLocaleDateString(
                        "en",
                        { month: "short" },
                      )}
                    </small>
                  </div>
                  <div>
                    <b>{e.title}</b>
                    <small>
                      {e.event_type || "Campus event"}
                      {e.verified ? " · Verified" : ""}
                    </small>
                  </div>
                </div>
              ))
            ) : (
              <div className="upcoming-empty">
                <CalendarDays size={18} />
                <p>
                  {user
                    ? "No events listed this month."
                    : "Sign in to see scoped campus dates."}
                </p>
                {!user && <button onClick={login}>Sign in</button>}
              </div>
            )}
          </aside>
        </div>
      )}
    </>
  );
}
function Documents({
  user,
  admin,
  login,
  notify,
}: {
  user: User | null;
  admin: boolean;
  login: () => void;
  notify: (s: string) => void;
}) {
  const [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [uploadBusy, setUploadBusy] = useState(false),
    [error, setError] = useState(""),
    [type, setType] = useState("curriculum"),
    [file, setFile] = useState<File | null>(null),
    [message, setMessage] = useState("");
  const load = useCallback(async () => {
    if (!user || !admin) return;
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(`${paths.documents}?page=1&limit=50`);
      setItems(asArray(d, "items", "documents"));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, admin]);
  useEffect(() => {
    void load();
  }, [load]);
  const upload = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setUploadBusy(true);
    setError("");
    setMessage("");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("doc_type", type);
    fd.append("metadata", JSON.stringify({}));
    try {
      const r = await api<any>(paths.documents, { method: "POST", body: fd });
      setMessage(`Upload accepted · ${r.document_id} · indexing queued`);
      setFile(null);
      await load();
      notify("Document upload accepted by the backend.");
    } catch (x) {
      setError(messageOf(x));
    } finally {
      setUploadBusy(false);
    }
  };
  return (
    <>
      <Header
        eyebrow="CONTENT OPERATIONS"
        title="Document library"
        description="Upload approved campus documents and follow their indexing status."
        action={
          <span className="admin-badge">
            <ShieldCheck size={14} /> ADMIN ACCESS
          </span>
        }
      />
      {!user && <Hint login={login} />}
      {error && <ErrorBox error={error} retry={() => void load()} />}
      {!admin ? (
        <div className="surface-card admin-locked">
          <div className="admin-lock-icon">
            <LockKeyhole size={22} />
          </div>
          <h3>Administrator access required</h3>
          <p>
            Document uploads and ingestion status are only available to
            department and platform administrators.
          </p>
          {!user && (
            <button className="primary-btn" onClick={login}>
              Sign in to continue <ArrowRight size={15} />
            </button>
          )}
        </div>
      ) : (
        <>
          <form className="upload-panel surface-card" onSubmit={upload}>
            <div className="upload-heading">
              <div className="feature-icon blue">
                <Upload size={19} />
              </div>
              <div>
                <h3>Add an approved source</h3>
                <p>
                  PDF, plain text and Markdown files, subject to the backend’s
                  upload size limit.
                </p>
              </div>
            </div>
            <div className="upload-controls">
              <label className="file-drop">
                <input
                  type="file"
                  accept=".pdf,.txt,.md"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                />
                <Upload size={19} />
                <span>{file ? file.name : "Choose a document to upload"}</span>
                <small>PDF · TXT · MD</small>
              </label>
              <label className="doc-type-label">
                Source category
                <select value={type} onChange={(e) => setType(e.target.value)}>
                  {["curriculum", "notice", "pyq", "campus", "other"].map((x) => (
                    <option key={x} value={x}>
                      {cap(x)}
                    </option>
                  ))}
                </select>
              </label>
              <button className="primary-btn" disabled={!file || uploadBusy}>
                {uploadBusy ? (
                  <LoaderCircle size={16} className="spin" />
                ) : (
                  <>
                    <Upload size={15} /> Upload source
                  </>
                )}
              </button>
            </div>
            {message && (
              <div className="success-inline">
                <Check size={15} />
                {message}
              </div>
            )}
            <div className="upload-permissions">
              <ShieldCheck size={14} /> Upload only material your campus is
              authorized to index. Duplicate file content is rejected.
            </div>
          </form>
          <section className="surface-card document-table-card">
            <div className="card-heading">
              <div>
                <span className="card-kicker">INGESTION TRACKING</span>
                <h3>Campus source documents</h3>
              </div>
              <button className="secondary-btn" onClick={() => void load()}>
                <RefreshCw size={14} /> Refresh
              </button>
            </div>
            {busy ? (
              <Loading label="Fetching document status" />
            ) : items.length ? (
              <div className="document-list">
                {items.map((d, i) => (
                  <div className="document-row" key={d.id || i}>
                    <div className="document-symbol">
                      <FileText size={17} />
                    </div>
                    <div className="document-title">
                      <b>{d.filename}</b>
                      <small>
                        {cap(d.doc_type)} · {date(d.created_at)}
                      </small>
                    </div>
                    <span className={`status-pill ${d.status}`}>
                      <i className="status-dot" />
                      {cap(d.status)}
                    </span>
                    {(d.status === "failed" || d.status === "text_extracted") && d.error_message && (
                      <span className="doc-error" title={d.error_message}>
                        <AlertCircle size={14} />
                      </span>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <Empty
                icon={FileText}
                title="No source documents yet"
                description="Approved documents uploaded by your campus team show their indexing status here."
              />
            )}
          </section>
        </>
      )}
    </>
  );
}
type AdminOperation = {
  key: string;
  label: string;
  method: string;
  resource?: string;
  path: (id: string) => string;
  queryTemplate?: string;
  bodyTemplate?: string;
};
const jsonTemplate = (value: unknown) => JSON.stringify(value, null, 2);
const adminOperations: AdminOperation[] = [
  {
    key: "search",
    label: "Search authorized sources",
    method: "POST",
    path: () => paths.search,
    bodyTemplate: jsonTemplate({ query: "campus facilities", module: "auto", limit: 10 }),
  },
  {
    key: "curriculum-query",
    label: "Ask a curriculum question",
    method: "POST",
    path: () => paths.curriculumQuery,
    bodyTemplate: jsonTemplate({
      query: "prerequisites for CS101",
      department_code: null,
      regulation_year: null,
    }),
  },
  {
    key: "courses",
    label: "List curriculum courses",
    method: "GET",
    path: () => paths.courses,
    queryTemplate: jsonTemplate({ page: 1, limit: 20 }),
  },
  {
    key: "course",
    label: "Get course details",
    method: "GET",
    resource: "Course code",
    path: (id) => paths.course(id),
  },
  {
    key: "electives",
    label: "List elective groups",
    method: "GET",
    path: () => paths.electives,
    queryTemplate: jsonTemplate({ semester: 6 }),
  },
  {
    key: "curriculum-import",
    label: "Import curriculum rows",
    method: "POST",
    resource: "Curriculum document ID",
    path: (id) => paths.importCourses(id),
    bodyTemplate: jsonTemplate({
      courses: [
        {
          course_code: "CS101",
          course_name: "Example course",
          credits: 3,
          course_type: "core",
          semester: 1,
        },
      ],
    }),
  },
  {
    key: "pyq-search",
    label: "Search question papers",
    method: "POST",
    path: () => paths.pyqSearch,
    bodyTemplate: jsonTemplate({ query: "data structures", limit: 20 }),
  },
  {
    key: "pyq-papers",
    label: "List question papers",
    method: "GET",
    path: () => paths.pyqPapers,
  },
  {
    key: "pyq-question",
    label: "Get a question",
    method: "GET",
    resource: "Question ID",
    path: (id) => paths.pyqQuestion(id),
  },
  {
    key: "pyq-import",
    label: "Import a question paper",
    method: "POST",
    resource: "PYQ document ID",
    path: (id) => paths.importPaper(id),
    bodyTemplate: jsonTemplate({
      subject_code: "CS101",
      subject_name: "Example course",
      branch: "CSE",
      academic_year: 2026,
      exam_type: "end_semester",
      semester: 1,
      questions: [
        {
          question_number: "1",
          question_text: "Example question",
          marks: 10,
          page_number: 1,
        },
      ],
    }),
  },
  {
    key: "notices",
    label: "List current notices",
    method: "GET",
    path: () => paths.notices,
    queryTemplate: jsonTemplate({ page: 1, limit: 20 }),
  },
  {
    key: "notice-search",
    label: "Search notices",
    method: "POST",
    path: () => paths.noticeQuery,
    bodyTemplate: jsonTemplate({ query: "academic announcements", module: "notice", limit: 10 }),
  },
  {
    key: "notice-detail",
    label: "Get notice details",
    method: "GET",
    resource: "Notice ID",
    path: (id) => paths.notice(id),
  },
  {
    key: "notice-history",
    label: "Get notice history",
    method: "GET",
    resource: "Notice ID",
    path: (id) => paths.noticeHistory(id),
  },
  {
    key: "notice-import",
    label: "Import a notice",
    method: "POST",
    resource: "Notice document ID",
    path: (id) => paths.importNotice(id),
    bodyTemplate: jsonTemplate({
      title: "Example notice",
      issuing_authority: "University office",
      issue_date: "2026-12-11",
      effective_date: "2026-12-11",
      audience_scope: {},
      actions: [],
    }),
  },
  {
    key: "notice-verify",
    label: "Approve or reject notice",
    method: "POST",
    resource: "Notice ID",
    path: (id) => paths.verifyNotice(id),
    bodyTemplate: jsonTemplate({
      action: "approve",
      corrections: {},
      verified_action_ids: [],
    }),
  },
  {
    key: "timetable",
    label: "Get timetable",
    method: "GET",
    path: () => paths.timetable,
    queryTemplate: jsonTemplate({ term_date: "2026-12-11" }),
  },
  {
    key: "timetable-add",
    label: "Add timetable entry",
    method: "POST",
    path: () => paths.adminTimetable,
    bodyTemplate: jsonTemplate({
      title: "Example class",
      weekday: 1,
      starts_at: "10:00",
      ends_at: "11:00",
      timezone: "Asia/Kolkata",
      department_code: "CSE",
      room: "AB2-301",
    }),
  },
  {
    key: "calendar",
    label: "Get calendar events",
    method: "GET",
    path: () => paths.calendar,
    queryTemplate: jsonTemplate({
      from_date: "2026-12-11",
      to_date: "2026-12-31",
    }),
  },
  {
    key: "calendar-add",
    label: "Add calendar event",
    method: "POST",
    path: () => paths.adminCalendar,
    bodyTemplate: jsonTemplate({
      title: "Example event",
      event_type: "academic",
      starts_at: "2026-12-15T09:00:00+05:30",
      timezone: "Asia/Kolkata",
      audience_scope: {},
    }),
  },
  {
    key: "calendar-verify",
    label: "Verify calendar event",
    method: "PATCH",
    resource: "Calendar event ID",
    path: (id) => paths.verifyCalendarEvent(id),
    queryTemplate: jsonTemplate({ verified: true }),
  },
  {
    key: "campus-info",
    label: "List campus information",
    method: "GET",
    path: () => paths.campusInfo,
  },
  {
    key: "campus-info-item",
    label: "Get campus information item",
    method: "GET",
    resource: "Information key",
    path: (id) => paths.campusInfoItem(id),
  },
  {
    key: "campus-info-save",
    label: "Create or update campus information",
    method: "PUT",
    resource: "Information key",
    path: (id) => `/admin/campus/info/${encodeURIComponent(id)}`,
    bodyTemplate: jsonTemplate({
      category: "facilities",
      title: "Example facility",
      content: "Description",
      data: {},
      visibility: { public: true },
    }),
  },
  {
    key: "document-list",
    label: "List uploaded documents",
    method: "GET",
    path: () => paths.documents,
    queryTemplate: jsonTemplate({ page: 1, limit: 50 }),
  },
  {
    key: "document-detail",
    label: "Get document ingestion status",
    method: "GET",
    resource: "Document ID",
    path: (id) => paths.document(id),
  },
  {
    key: "document-retry",
    label: "Retry failed document ingestion",
    method: "POST",
    resource: "Document ID",
    path: (id) => paths.retryDocument(id),
  },
  {
    key: "document-status",
    label: "Set document processing status",
    method: "PATCH",
    resource: "Document ID",
    path: (id) => paths.updateDocumentStatus(id),
    bodyTemplate: jsonTemplate({
      status: "failed",
      stage: "manual_review",
      error_code: "REVIEW_REQUIRED",
      error_message: "Add a review note",
    }),
  },
  {
    key: "chunks",
    label: "Store extracted document chunks",
    method: "POST",
    resource: "Document ID",
    path: (id) => paths.storeChunks(id),
    bodyTemplate: jsonTemplate({
      version_id: "00000000-0000-0000-0000-000000000000",
      chunks: [
        {
          ordinal: 0,
          content: "Source excerpt",
          page_number: 1,
          chunk_type: "general",
          metadata: {},
        },
      ],
    }),
  },
  {
    key: "user-create",
    label: "Create a campus account",
    method: "POST",
    path: () => paths.users,
    bodyTemplate: jsonTemplate({
      email: "student@example.edu",
      password: "change-this-to-a-long-password",
      role: "student",
      department_code: "CSE",
      regulation_year: "2021",
    }),
  },
  {
    key: "user-active",
    label: "Activate or deactivate account",
    method: "PATCH",
    resource: "User ID",
    path: (id) => paths.userActive(id),
    queryTemplate: jsonTemplate({ active: false }),
  },
  {
    key: "audit",
    label: "View platform audit log",
    method: "GET",
    path: () => paths.auditLog,
    queryTemplate: jsonTemplate({ page: 1, limit: 50 }),
  },
];
function AdminTools({ user }: { user: User | null }) {
  const allowed = adminOperations.filter(
    (op) => op.key !== "audit" || user?.role === "platform_admin",
  );
  const [operation, setOperation] = useState(allowed[0]?.key || "search");
  const selected = allowed.find((op) => op.key === operation) || allowed[0];
  const [resourceId, setResourceId] = useState("");
  const [queryJson, setQueryJson] = useState(selected?.queryTemplate || "{}");
  const [bodyJson, setBodyJson] = useState(selected?.bodyTemplate || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [response, setResponse] = useState<unknown>(null);
  const choose = (key: string) => {
    const op = allowed.find((item) => item.key === key);
    if (!op) return;
    setOperation(key);
    setResourceId("");
    setQueryJson(op.queryTemplate || "{}");
    setBodyJson(op.bodyTemplate || "");
    setResponse(null);
    setError("");
  };
  const run = async (e: FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setResponse(null);
    try {
      let params: Record<string, string | number | undefined | null> = {};
      if (queryJson.trim()) {
        const parsed = JSON.parse(queryJson);
        if (!parsed || Array.isArray(parsed) || typeof parsed !== "object")
          throw new Error("Query parameters must be a JSON object.");
        params = parsed;
      }
      const qs = query(params);
      const path = `${selected.path(resourceId.trim())}${qs ? `?${qs}` : ""}`;
      const init: RequestInit = { method: selected.method };
      if (selected.bodyTemplate) {
        init.body = JSON.stringify(JSON.parse(bodyJson));
      }
      setResponse(await api(path, init));
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  };
  if (!selected) return null;
  return (
    <>
      <Header
        eyebrow="BACKEND INTEGRATION"
        title="Admin tools"
        description="Run the implemented admin and domain endpoints with their backend request shapes."
        action={
          <span className="admin-badge">
            <ShieldCheck size={14} />{" "}
            {user?.role === "platform_admin"
              ? "PLATFORM ADMIN"
              : "DEPARTMENT ADMIN"}
          </span>
        }
      />
      <div className="workbench-layout">
        <form className="surface-card workbench-form" onSubmit={run}>
          <label className="workbench-field">
            Backend operation
            <select value={operation} onChange={(e) => choose(e.target.value)}>
              {allowed.map((op) => (
                <option key={op.key} value={op.key}>
                  {op.method} · {op.label}
                </option>
              ))}
            </select>
          </label>
          <div className="workbench-route">
            <span className={`method-badge ${selected.method.toLowerCase()}`}>
              {selected.method}
            </span>
            <code>
              {selected.path(resourceId || `{${selected.resource || "id"}}`)}
            </code>
          </div>
          {selected.resource && (
            <label className="workbench-field">
              {selected.resource}
              <input
                value={resourceId}
                onChange={(e) => setResourceId(e.target.value)}
                required
                placeholder={`Enter ${selected.resource.toLowerCase()}`}
              />
            </label>
          )}
          {selected.queryTemplate && (
            <label className="workbench-field">
              Query parameters (JSON)
              <textarea
                className="json-editor short"
                spellCheck={false}
                value={queryJson}
                onChange={(e) => setQueryJson(e.target.value)}
              />
            </label>
          )}
          {selected.bodyTemplate && (
            <label className="workbench-field">
              Request body (JSON)
              <textarea
                className="json-editor"
                spellCheck={false}
                value={bodyJson}
                onChange={(e) => setBodyJson(e.target.value)}
              />
            </label>
          )}
          <div className="workbench-foot">
            <span>
              <LockKeyhole size={13} /> Requests use the signed-in administrator
              session.
            </span>
            <button
              className="primary-btn"
              disabled={
                busy || Boolean(selected.resource && !resourceId.trim())
              }
            >
              {busy ? (
                <LoaderCircle size={15} className="spin"></LoaderCircle>
              ) : (
                <>
                  <Send size={14} /> Run request
                </>
              )}
            </button>
          </div>
        </form>
        <section className="surface-card workbench-result">
          <div className="card-heading">
            <div>
              <span className="card-kicker">LIVE BACKEND RESPONSE</span>
              <h3>{selected.label}</h3>
            </div>
            <span className="workbench-state">
              <i className={`status-dot ${response !== null ? "green" : ""}`} />
              {busy ? "Sending" : response !== null ? "Complete" : "Ready"}
            </span>
          </div>
          {error ? (
            <ErrorBox error={error} />
          ) : response !== null ? (
            <pre>{JSON.stringify(response, null, 2)}</pre>
          ) : (
            <Empty
              icon={Settings2}
              title="Choose an operation"
              description="Responses, validation errors and request IDs will appear here."
            />
          )}
        </section>
      </div>
      <div className="workbench-note">
        <ShieldCheck size={14} /> Backend authorization, department scope and
        field validation remain enforced for every request.
      </div>
    </>
  );
}
