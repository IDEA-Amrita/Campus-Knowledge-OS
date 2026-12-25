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
  Globe,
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
import { Accounts, ChangePassword } from "./Accounts";
import { Announcements } from "./Announcements";
import { Answer } from "./Answer";
import { Curriculum } from "./Curriculum";
import { Documents } from "./Documents";
import { NoticeReview } from "./NoticeReview";
import { Papers } from "./Papers";
import { SourceProvider } from "./SourceViewer";
import { Sources } from "./Sources";
import {
  Empty,
  ErrorBox,
  Header,
  Loading,
  OriginLink,
  cap,
  date,
  greeting,
  localDate,
  parseDate,
  today,
  type User,
} from "./ui";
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
  | "Sources"
  | "Notice review"
  | "Accounts"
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
  { label: "Sources", icon: Globe, group: "Manage" },
  { label: "Notice review", icon: FileCheck2, group: "Manage" },
  { label: "Accounts", icon: UserRound, group: "Manage" },
  { label: "Admin tools", icon: Settings2, group: "Manage" },
];
export default function App() {
  const [view, setView] = useState<View>("Overview"),
    [user, setUser] = useState<User | null>(null),
    [auth, setAuth] = useState(false),
    [password, setPassword] = useState(false),
    [mobile, setMobile] = useState(false),
    [health, setHealth] = useState("checking"),
    [healthError, setHealthError] = useState(""),
    [toast, setToast] = useState(""),
    [refresh, setRefresh] = useState(0);
  const admin =
    user?.role === "department_admin" || user?.role === "platform_admin";
  const platform = user?.role === "platform_admin";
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
  useEffect(() => {
    const openSearch = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setView("Ask campus");
      }
    };
    window.addEventListener("keydown", openSearch);
    return () => window.removeEventListener("keydown", openSearch);
  }, []);
  // Leaving an administrator session must not leave an administrator screen open.
  useEffect(() => {
    if (!admin && nav.find((n) => n.label === view)?.group === "Manage")
      setView("Overview");
    if (!platform && view === "Sources") setView("Overview");
  }, [admin, platform, view]);
  const logout = async () => {
    try {
      await api(paths.logout, { method: "POST" });
    } catch {}
    session.save(null);
    setUser(null);
    notify("You’re signed out.");
  };
  return (
    <SourceProvider>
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
              <small>
                {admin ? "Administrator workspace" : "Student workspace"}
              </small>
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
                      n.group === g &&
                      (n.label !== "Sources" || platform) &&
                      (n.label !== "Document library" || admin),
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
              <span
                className={`status-dot ${health === "online" ? "green" : ""}`}
              />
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
                {user ? (
                  user.department_code?.slice(0, 2) ||
                  cap(user.role).slice(0, 1)
                ) : (
                  <UserRound size={16} />
                )}
              </div>
              <div className="profile-meta">
                <b>{user ? cap(user.role) : "Visitor"}</b>
                <small>
                  {user?.department_code
                    ? `${user.department_code}${user.regulation_year ? ` · ${user.regulation_year} regulation` : ""}`
                    : user
                      ? "All departments"
                      : "Staff and contributor sign-in"}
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
                title="Announcements"
                onClick={() => setView("Announcements")}
              >
                <Bell size={18} />
              </button>
              <button
                className="top-avatar"
                title={user ? "Change password" : "Sign in"}
                onClick={() => (user ? setPassword(true) : setAuth(true))}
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
              <Ask user={user} login={() => setAuth(true)} />
            )}
            {view === "Curriculum" && <Curriculum user={user} />}
            {view === "Announcements" && <Announcements user={user} />}
            {view === "Question papers" && <Papers user={user} />}
            {view === "Campus guide" && <Guide />}
            {view === "Timetable" && <Timetable user={user} />}
            {view === "Calendar" && (
              <CalendarPage user={user} login={() => setAuth(true)} />
            )}
            {view === "Document library" && (
              <Documents
                user={user}
                admin={admin}
                login={() => setAuth(true)}
                notify={notify}
                review={() => setView("Notice review")}
              />
            )}
            {view === "Sources" && platform && <Sources notify={notify} />}
            {view === "Notice review" && admin && (
              <NoticeReview notify={notify} />
            )}
            {view === "Accounts" && admin && user && (
              <Accounts user={user} notify={notify} />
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
        {password && (
          <ChangePassword close={() => setPassword(false)} notify={notify} />
        )}
        {toast && (
          <div className="toast">
            <Check size={16} />
            {toast}
          </div>
        )}
      </div>
    </SourceProvider>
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
    [courseTotal, setCourseTotal] = useState(0),
    [noticeTotal, setNoticeTotal] = useState(0),
    [events, setEvents] = useState<any[]>([]),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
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
        if (r[0].status === "fulfilled") {
          setNotices(asArray(r[0].value, "items", "notices"));
          setNoticeTotal((r[0].value as any).total ?? 0);
        }
        if (r[1].status === "fulfilled")
          setCourseTotal((r[1].value as any).total ?? 0);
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
          hint={courseTotal ? `${courseTotal} courses` : "Course information"}
          click={() => go("Curriculum")}
        />
        <Feature
          icon={Bell}
          tint="peach"
          label="Announcements"
          desc="Keep up with current campus updates."
          hint={noticeTotal ? `${noticeTotal} current` : "Latest updates"}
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
          {loading ? (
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
          {loading ? (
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
function Ask({ user, login }: { user: User | null; login: () => void }) {
  const [input, setInput] = useState(""),
    [module, setModule] = useState("auto"),
    [msgs, setMsgs] = useState<any[]>([]),
    [busy, setBusy] = useState(false);
  const send = async (text = input) => {
    if (!text.trim()) return;
    setInput("");
    setMsgs((m) => [...m, { role: "user", text, id: Date.now() }]);
    setBusy(true);
    try {
      const data = await api(paths.ask, {
        method: "POST",
        body: JSON.stringify({ query: text.trim(), module }),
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
              ["campus", "Campus information"],
            ].map(([v, l]) => (
              <button
                key={v}
                className={`topic-chip ${module === v ? "selected" : ""}`}
                aria-pressed={module === v}
                onClick={() => setModule(module === v ? "auto" : v)}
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
                  <Answer data={m.data} ask={(q) => void send(q)} />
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
                <option value="curriculum">Curriculum</option>
                <option value="notice">Announcements</option>
                <option value="pyq">Question papers</option>
                <option value="campus">Campus information</option>
              </select>
              <ChevronDown size={13} />
            </label>
            <span className="composer-tip">
              Enter to send · Shift + Enter for a new line
            </span>
            <button
              className="send-btn"
              title="Send"
              disabled={!input.trim() || busy}
            >
              <Send size={16} />
            </button>
          </div>
        </form>
        {!msgs.length && (
          <div className="suggestions">
            {[
              "CSE B semester 4 classes on Monday",
              "List the courses in semester 3 of CSE 2023",
              "What should I bring to the hostel?",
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
type CampusClass = {
  department_code: string;
  cohort: string;
  semester: number;
};
function Timetable({ user }: { user: User | null }) {
  const [classes, setClasses] = useState<CampusClass[]>([]),
    [cohort, setCohort] = useState(localStorage.getItem("class") || ""),
    [semester, setSemester] = useState(
      Number(localStorage.getItem("class-semester")) || 0,
    ),
    [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [day, setDay] = useState(localDate(new Date()));
  const chosen = useMemo(
    () => classes.find((c) => c.cohort === cohort && c.semester === semester),
    [classes, cohort, semester],
  );
  useEffect(() => {
    api<any>(paths.timetableClasses)
      .then((d) => setClasses(d.classes))
      .catch((e) => setError(messageOf(e)));
  }, [user?.id]);
  const load = useCallback(async () => {
    if (!user && !chosen) return setItems([]);
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.timetable}?${query({ department_code: chosen?.department_code || user?.department_code || undefined, cohort: chosen?.cohort, semester: chosen?.semester, term_date: day })}`,
      );
      setItems(asArray(d, "items", "entries", "timetable"));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, day, chosen]);
  useEffect(() => {
    void load();
  }, [load]);
  const choose = (name: string, term: number) => {
    const terms = classes
      .filter((c) => c.cohort === name)
      .map((c) => c.semester);
    const next = terms.includes(term) ? term : terms[0] || 0;
    setCohort(name);
    setSemester(next);
    localStorage.setItem("class", name);
    localStorage.setItem("class-semester", String(next));
  };
  const source = items.find((e) => e.source_url)?.source_url;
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
        description="Choose your class to see its week, taken from the published timetable."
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
      {classes.length > 0 && (
        <div className="button-row class-picker">
          <select
            aria-label="Class"
            value={chosen ? cohort : ""}
            onChange={(e) => choose(e.target.value, semester)}
          >
            <option value="">Choose your class</option>
            {[...new Set(classes.map((c) => c.cohort))].map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
          {chosen && (
            <select
              aria-label="Semester"
              value={semester}
              onChange={(e) => choose(cohort, Number(e.target.value))}
            >
              {classes
                .filter((c) => c.cohort === cohort)
                .map((c) => (
                  <option key={c.semester} value={c.semester}>
                    Semester {c.semester}
                  </option>
                ))}
            </select>
          )}
          {source && <OriginLink url={source} />}
        </div>
      )}
      {error && <ErrorBox error={error} retry={() => void load()} />}
      {busy ? (
        <Loading label="Loading the timetable" />
      ) : classes.length > 0 && !chosen ? (
        <div className="surface-card empty-wrap">
          <Empty
            icon={Clock3}
            title="Choose your class"
            description="Pick your programme and section above. This device remembers your choice."
          />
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
                  <span>
                    {es.length} {es.length === 1 ? "class" : "classes"}
                  </span>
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
            description="There are no timetable entries for this class and date."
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
    bodyTemplate: jsonTemplate({
      query: "campus facilities",
      module: "auto",
      limit: 10,
    }),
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
    bodyTemplate: jsonTemplate({
      query: "academic announcements",
      module: "notice",
      limit: 10,
    }),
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
