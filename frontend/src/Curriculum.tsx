import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  GraduationCap,
  LoaderCircle,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import { api, asArray, messageOf, paths, query } from "./api";
import { Answer } from "./Answer";
import { useSource } from "./SourceViewer";
import { Empty, ErrorBox, Header, Loading, OriginLink, type User } from "./ui";

export const courseTypes: Record<string, string> = {
  core: "Core",
  PE: "Professional elective",
  NPE: "Open elective",
  audit: "Audit",
  mandatory: "Mandatory",
};
const PAGE_SIZE = 12;
export function Curriculum({ user }: { user: User | null }) {
  const [courses, setCourses] = useState<any[]>([]),
    [total, setTotal] = useState(0),
    [page, setPage] = useState(1),
    [semester, setSemester] = useState(""),
    [type, setType] = useState(""),
    [input, setInput] = useState(""),
    [search, setSearch] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [selected, setSelected] = useState<any>(null),
    [question, setQuestion] = useState(""),
    [answer, setAnswer] = useState<any>(null),
    [asking, setAsking] = useState(false),
    [programmes, setProgrammes] = useState<any[]>([]),
    [programme, setProgramme] = useState("");
  const [department, regulation] = programme.split("|");
  const scope = {
    department_code: department || undefined,
    regulation_year: regulation || undefined,
  };
  useEffect(() => {
    api<any>(paths.programmes)
      .then((d) => {
        const list = asArray(d, "programmes");
        setProgrammes(list);
        const own = list.find(
          (p: any) =>
            p.department_code === user?.department_code &&
            (!user?.regulation_year ||
              p.regulation_year === user.regulation_year),
        );
        setProgramme(
          own ? `${own.department_code}|${own.regulation_year}` : "",
        );
        setPage(1);
      })
      .catch((e) => setError(messageOf(e)));
  }, [user?.id]);
  const load = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const d = await api<any>(
        `${paths.courses}?${query({ page, limit: PAGE_SIZE, semester, course_type: type, q: search, ...scope })}`,
      );
      setCourses(asArray(d, "courses"));
      setTotal(d.total);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }, [user?.id, page, semester, type, search, programme]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(input.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [input]);
  const ask = async (query: string) => {
    setQuestion(query);
    setAsking(true);
    setAnswer(null);
    setError("");
    try {
      setAnswer(
        await api(paths.ask, {
          method: "POST",
          body: JSON.stringify({
            query,
            module: "curriculum",
            filters: programme ? scope : {},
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
        description="Browse courses and ask about credits, prerequisites and syllabus."
        action={
          programmes.length > 0 && (
            <label className="field">
              Programme and regulation
              <select
                value={programme}
                onChange={(e) => {
                  setProgramme(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All programmes</option>
                {programmes.map((p) => (
                  <option
                    key={`${p.department_code}|${p.regulation_year}`}
                    value={`${p.department_code}|${p.regulation_year}`}
                  >
                    {p.department_code} · {p.regulation_year}
                  </option>
                ))}
              </select>
            </label>
          )
        }
      />
      <section className="curriculum-query surface-card">
        <div className="query-title">
          <div className="feature-icon lavender">
            <Sparkles size={19} />
          </div>
          <div>
            <h3>Ask about your curriculum</h3>
            <p>Course facts come straight from your curriculum document.</p>
          </div>
        </div>
        <form className="inline-query" onSubmit={(e: FormEvent) => {
            e.preventDefault();
            void ask(question);
          }}>
          <input
            aria-label="Curriculum question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="For example, list the courses in semester 3"
          />
          <button className="primary-btn" disabled={!question.trim() || asking}>
            {asking ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <Search size={15} />
            )}{" "}
            Ask
          </button>
        </form>
        {answer && (
          <div className="curriculum-answer">
            <Answer data={answer} ask={(q) => void ask(q)} />
          </div>
        )}
      </section>
      <section className="surface-card courses-card">
        <div className="card-heading">
          <h3>
            Course catalogue <span className="result-count">{total}</span>
          </h3>
          <div className="course-filters">
            <label className="mini-search">
              <Search size={15} />
              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Code or name"
              />
            </label>
            <select
              aria-label="Semester"
              value={semester}
              onChange={(e) => {
                setSemester(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All semesters</option>
              {Array.from({ length: 10 }, (_, i) => (
                <option key={i} value={i + 1}>
                  Semester {i + 1}
                </option>
              ))}
            </select>
            <select
              aria-label="Course type"
              value={type}
              onChange={(e) => {
                setType(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All types</option>
              {Object.entries(courseTypes).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        </div>
        {error && <ErrorBox error={error} retry={() => void load()} />}
        {busy ? (
          <Loading label="Loading courses" />
        ) : courses.length ? (
          <>
            <div className="course-table">
              <div className="course-table-head">
                <span>COURSE</span>
                <span>SEMESTER</span>
                <span>TYPE</span>
                <span>CREDITS</span>
                <span />
              </div>
              {courses.map((c, i) => (
                <button
                  className="course-table-row"
                  key={c.id}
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
                        {programme
                          ? ""
                          : ` · ${c.department_code} ${c.regulation_year}`}
                      </small>
                    </div>
                  </div>
                  <span>{c.semester || "—"}</span>
                  <span>
                    {c.course_type ? (
                      <i className={`type-pill ${c.course_type.toLowerCase()}`}>
                        {courseTypes[c.course_type]}
                      </i>
                    ) : (
                      "—"
                    )}
                  </span>
                  <span className="credits-cell">{c.credits ?? "—"}</span>
                  <ChevronRight size={16} className="table-arrow" />
                </button>
              ))}
            </div>
            <div className="table-footer">
              <span>
                {(page - 1) * PAGE_SIZE + 1}–
                {(page - 1) * PAGE_SIZE + courses.length} of {total}
              </span>
              <div>
                <button
                  className="icon-btn pager"
                  title="Previous page"
                  onClick={() => setPage(page - 1)}
                  disabled={page === 1}
                >
                  <ChevronLeft size={16} />
                </button>
                <span>Page {page}</span>
                <button
                  className="icon-btn pager"
                  title="Next page"
                  onClick={() => setPage(page + 1)}
                  disabled={page * PAGE_SIZE >= total}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            </div>
          </>
        ) : (
          <Empty
            icon={GraduationCap}
            title={
              search || semester || type ? "No courses match" : "No courses yet"
            }
            description={
              search || semester || type
                ? "Clear a filter or try another name."
                : "Courses appear once a curriculum is imported."
            }
          />
        )}
      </section>
      {selected && (
        <CourseDetail course={selected} close={() => setSelected(null)} />
      )}
    </>
  );
}
function CourseDetail({ course, close }: { course: any; close: () => void }) {
  const open = useSource();
  const [data, setData] = useState<any>(course),
    [error, setError] = useState("");
  useEffect(() => {
    api(
      `${paths.course(course.course_code)}?${query({ regulation_year: course.regulation_year, department_code: course.department_code })}`,
    )
      .then(setData)
      .catch((e) => setError(messageOf(e)));
  }, [course.id]);
  const hours = [data.lecture_hours, data.tutorial_hours, data.practical_hours];
  const source = (page?: number) =>
    open({
      document_id: data.document_id,
      document_name: data.document_name,
      page: page || data.source_page,
    });
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <div
        className="detail-modal wide modal-scroll"
        role="dialog"
        aria-modal="true"
        aria-label="Course details"
      >
        <button
          className="modal-close icon-btn"
          title="Close"
          autoFocus
          onClick={close}
        >
          <X size={18} />
        </button>
        <span className={`tag ${data.verified ? "good" : "warn"}`}>
          {data.verified ? "Checked by an administrator" : "Awaiting review"}
        </span>
        <h2>{data.course_name}</h2>
        <p className="course-detail-code">
          {data.course_code} · {data.department_code} · {data.regulation_year}{" "}
          regulation
        </p>
        {error && <ErrorBox error={error} />}
        <div className="detail-stats">
          <div>
            <small>CREDITS</small>
            <b>{data.credits ?? "—"}</b>
          </div>
          <div>
            <small>L-T-P</small>
            <b>{hours.every((h) => h != null) ? hours.join("-") : "—"}</b>
          </div>
          <div>
            <small>SEMESTER</small>
            <b>{data.semester || "—"}</b>
          </div>
          <div>
            <small>TYPE</small>
            <b>{courseTypes[data.course_type] || "—"}</b>
          </div>
        </div>
        <div className="prereq-box">
          <b>Prerequisites</b>
          <p>{data.prerequisites_raw || "None listed in this source"}</p>
        </div>
        {data.units?.length > 0 && (
          <>
            <h3 className="section-title">Syllabus</h3>
            <ul className="plain-list">
              {data.units.map((u: any) => (
                <li key={u.unit_number}>
                  <b>
                    Unit {u.unit_number}
                    {u.title ? `: ${u.title}` : ""}
                  </b>
                  <div>{u.content}</div>
                  <button
                    className="link-btn"
                    onClick={() => source(u.source_page)}
                  >
                    <ExternalLink size={13} /> Page {u.source_page}
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="button-row">
          <button className="primary-btn" onClick={() => source()}>
            <ExternalLink size={14} /> Open curriculum page {data.source_page}
          </button>
          <OriginLink url={data.source?.url} />
        </div>
      </div>
    </div>
  );
}
