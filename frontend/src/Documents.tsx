import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Check,
  ExternalLink,
  FileText,
  LoaderCircle,
  LockKeyhole,
  RefreshCw,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import { api, asArray, messageOf, paths, query } from "./api";
import { courseTypes } from "./Curriculum";
import { useSource } from "./SourceViewer";
import { Empty, ErrorBox, Header, Loading, cap, date, type User } from "./ui";

const kinds: Record<string, string> = {
  curriculum: "Curriculum",
  notice: "Notice",
  pyq: "Question paper",
  campus: "Campus information",
  other: "Other",
};
const states: Record<string, [string, string]> = {
  pending: ["Queued", ""],
  processing: ["Processing", ""],
  text_extracted: ["Searchable by keyword", "warn"],
  indexed: ["Ready", "good"],
  failed: ["Failed", "bad"],
  discarded: ["Withdrawn", "bad"],
};
type FieldDef = [string, string, string?];
const typeFields: Record<string, FieldDef[]> = {
  curriculum: [["regulation_year", "Regulation year"]],
  notice: [["title", "Title (optional)"]],
  pyq: [
    ["subject_code", "Course code"],
    ["subject_name", "Course name"],
    ["academic_year", "Exam year", "number"],
    ["semester", "Semester", "number"],
  ],
  campus: [],
  other: [],
};
export function Documents({
  user,
  admin,
  login,
  notify,
  review,
}: {
  user: User | null;
  admin: boolean;
  login: () => void;
  notify: (s: string) => void;
  review: () => void;
}) {
  const open = useSource();
  const [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(true),
    [uploading, setUploading] = useState(false),
    [error, setError] = useState(""),
    [type, setType] = useState("curriculum"),
    [file, setFile] = useState<File | null>(null),
    [inputKey, setInputKey] = useState(0),
    [meta, setMeta] = useState<Record<string, string>>({}),
    [courses, setCourses] = useState<any>(null);
  const departmentAdmin = user?.role === "department_admin";
  const load = useCallback(
    async (quiet = false) => {
      if (!admin) return;
      if (!quiet) setBusy(true);
      try {
        const d = await api<any>(`${paths.documents}?page=1&limit=100`);
        setItems(asArray(d, "items"));
        if (!quiet) setError("");
      } catch (e) {
        setError(messageOf(e));
      } finally {
        setBusy(false);
      }
    },
    [user?.id, admin],
  );
  useEffect(() => {
    void load();
  }, [load]);
  const active = items.some((d) =>
    ["pending", "processing"].includes(d.status),
  );
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void load(true), 2000);
    return () => clearInterval(timer);
  }, [active, load]);
  const upload = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setUploading(true);
    setError("");
    const department = (
      departmentAdmin ? user?.department_code || "" : meta.department || ""
    )
      .trim()
      .toUpperCase();
    const value: Record<string, any> = {};
    typeFields[type].forEach(([key, , kind]) => {
      const entry = meta[key]?.trim();
      if (entry) value[key] = kind === "number" ? Number(entry) : entry;
    });
    if (type === "pyq" && meta.exam_type) value.exam_type = meta.exam_type;
    if (department) {
      value.department_code = department;
      if (type === "pyq") value.branch = department;
      if (!meta.audience || departmentAdmin)
        value.permitted_departments = [department];
    }
    if (meta.audience === "public" && !departmentAdmin)
      value.permitted_roles = [
        "public",
        "student",
        "faculty",
        "department_admin",
        "platform_admin",
      ];
    const fd = new FormData();
    fd.append("file", file);
    fd.append("doc_type", type);
    fd.append("metadata", JSON.stringify(value));
    try {
      await api<any>(paths.documents, { method: "POST", body: fd });
      setFile(null);
      setInputKey((k) => k + 1);
      notify("Upload received. Processing has started.");
      await load(true);
    } catch (x) {
      setError(messageOf(x));
    } finally {
      setUploading(false);
    }
  };
  const retry = async (d: any) => {
    try {
      await api(
        `${paths.retryDocument(d.id)}?force=${d.status === "indexed"}`,
        { method: "POST" },
      );
      await load(true);
    } catch (e) {
      setError(messageOf(e));
    }
  };
  const withdraw = async (d: any) => {
    if (
      !window.confirm(
        `Withdraw ${d.filename}? People will no longer find it or get answers from it. You can bring it back with "Process again".`,
      )
    )
      return;
    try {
      await api(paths.updateDocumentStatus(d.id), {
        method: "PATCH",
        body: JSON.stringify({ status: "discarded" }),
      });
      notify("Document withdrawn.");
      await load(true);
    } catch (e) {
      setError(messageOf(e));
    }
  };
  const field = (
    key: string,
    label: string,
    kind = "text",
    required = false,
  ) => (
    <label className="field" key={key}>
      {label}
      <input
        type={kind}
        required={required}
        value={meta[key] || ""}
        onChange={(e) => setMeta({ ...meta, [key]: e.target.value })}
      />
    </label>
  );
  const summary = (d: any) => {
    const x = d.extraction;
    if (!x) return "";
    return [
      `${x.pages} ${x.pages === 1 ? "page" : "pages"}`,
      x.curriculum && `${x.curriculum.courses} courses`,
      x.curriculum?.skipped_rows > 0 &&
        `${x.curriculum.skipped_rows} rows could not be read`,
      x.questions != null && `${x.questions} questions`,
      x.ocr_pages?.length > 0 && `${x.ocr_pages.length} scanned`,
      x.unreadable_pages?.length > 0 &&
        `${x.unreadable_pages.length} unreadable`,
    ]
      .filter(Boolean)
      .join(" · ");
  };
  if (!admin)
    return (
      <div className="surface-card admin-locked">
        <LockKeyhole size={22} />
        <h3>Administrator access required</h3>
        {!user && (
          <button className="primary-btn" onClick={login}>
            Sign in
          </button>
        )}
      </div>
    );
  return (
    <>
      <Header
        eyebrow="CONTENT OPERATIONS"
        title="Document library"
        description="Add official documents and follow their processing."
        action={
          <span className="admin-badge">
            <ShieldCheck size={14} /> Administrator
          </span>
        }
      />
      {error && <ErrorBox error={error} retry={() => void load()} />}
      <form className="upload-panel surface-card" onSubmit={upload}>
        <div className="upload-controls">
          <label className="file-drop">
            <input
              key={inputKey}
              type="file"
              accept=".pdf,.txt,.md"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
            <Upload size={19} />
            <span>{file ? file.name : "Choose a document"}</span>
            <small>PDF, TXT or Markdown</small>
          </label>
        </div>
        <div className="field-grid">
          <label className="field">
            Type
            <select value={type} onChange={(e) => setType(e.target.value)}>
              {Object.entries(kinds).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {!departmentAdmin &&
            field("department", "Department", "text", type === "curriculum")}
          {typeFields[type].map(([key, label, kind]) =>
            field(key, label, kind, key === "regulation_year"),
          )}
          {type === "pyq" && (
            <label className="field">
              Exam
              <select
                value={meta.exam_type || ""}
                onChange={(e) =>
                  setMeta({ ...meta, exam_type: e.target.value })
                }
              >
                <option value="">Read from the paper</option>
                {[
                  "mid_semester",
                  "end_semester",
                  "supplementary",
                  "model",
                  "other",
                ].map((x) => (
                  <option key={x} value={x}>
                    {cap(x)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {!departmentAdmin && (
            <label className="field">
              Who can see it
              <select
                value={meta.audience || ""}
                onChange={(e) => setMeta({ ...meta, audience: e.target.value })}
              >
                <option value="">Only this department</option>
                <option value="everyone">All departments, signed in</option>
                <option value="public">Everyone, without signing in</option>
              </select>
            </label>
          )}
        </div>
        <button className="primary-btn" disabled={!file || uploading}>
          {uploading ? (
            <LoaderCircle size={16} className="spin" />
          ) : (
            <Upload size={15} />
          )}{" "}
          Upload
        </button>
      </form>
      <section className="surface-card document-table-card">
        <div className="card-heading">
          <h3>Documents</h3>
          <button className="secondary-btn" onClick={() => void load()}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
        {busy ? (
          <Loading label="Loading documents" />
        ) : items.length ? (
          <div className="document-list">
            {items.map((d) => (
              <div className="document-row" key={d.id}>
                <div className="document-symbol">
                  <FileText size={17} />
                </div>
                <div className="document-title">
                  <b>{d.filename}</b>
                  <small>
                    {[
                      kinds[d.doc_type],
                      d.department_code,
                      d.regulation_year,
                      date(d.created_at),
                      summary(d),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                  {d.error_message && d.status !== "text_extracted" && (
                    <small style={{ color: "#a34836" }}>
                      {d.error_message}
                    </small>
                  )}
                </div>
                {d.is_public && <span className="tag">Public</span>}
                <span
                  className={`tag ${states[d.status]?.[1]}`}
                  title={d.error_message || undefined}
                >
                  {["pending", "processing"].includes(d.status) && (
                    <LoaderCircle size={12} className="spin" />
                  )}
                  {states[d.status]?.[0] || d.status}
                </span>
                <button
                  className="link-btn"
                  onClick={() =>
                    open({ document_id: d.id, document_name: d.filename })
                  }
                >
                  <ExternalLink size={13} /> Open
                </button>
                {d.doc_type === "curriculum" &&
                  d.extraction?.curriculum?.courses > 0 && (
                    <button className="link-btn" onClick={() => setCourses(d)}>
                      Review courses
                    </button>
                  )}
                {d.doc_type === "notice" && (
                  <button className="link-btn" onClick={review}>
                    Review notice
                  </button>
                )}
                {!["pending", "processing"].includes(d.status) && (
                  <button className="link-btn" onClick={() => void retry(d)}>
                    <RefreshCw size={13} /> Process again
                  </button>
                )}
                {["indexed", "text_extracted"].includes(d.status) && (
                  <button
                    className="link-btn"
                    onClick={() => void withdraw(d)}
                  >
                    Withdraw
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <Empty
            icon={FileText}
            title="No documents yet"
            description="Upload the first one above."
          />
        )}
      </section>
      {courses && (
        <CourseReview
          document={courses}
          close={() => setCourses(null)}
          notify={notify}
        />
      )}
    </>
  );
}
function CourseReview({
  document: source,
  close,
  notify,
}: {
  document: any;
  close: () => void;
  notify: (s: string) => void;
}) {
  const open = useSource();
  const [items, setItems] = useState<any[]>([]),
    [total, setTotal] = useState(0),
    [error, setError] = useState(""),
    [edit, setEdit] = useState<any>(null);
  const load = useCallback(async () => {
    try {
      const d = await api<any>(
        `${paths.courses}?${query({ document_id: source.id, limit: 100 })}`,
      );
      setItems(asArray(d, "courses"));
      setTotal(d.total);
    } catch (e) {
      setError(messageOf(e));
    }
  }, [source.id]);
  useEffect(() => {
    void load();
  }, [load]);
  const run = async (action: () => Promise<unknown>, message: string) => {
    setError("");
    try {
      await action();
      notify(message);
      setEdit(null);
      await load();
    } catch (e) {
      setError(messageOf(e));
    }
  };
  const number = (key: string) => (
    <input
      type="number"
      min={0}
      aria-label={cap(key)}
      style={{ width: 52 }}
      value={edit[key] ?? ""}
      onChange={(e) =>
        setEdit({
          ...edit,
          [key]: e.target.value === "" ? null : Number(e.target.value),
        })
      }
    />
  );
  const keys = [
    "lecture_hours",
    "tutorial_hours",
    "practical_hours",
    "credits",
    "semester",
  ];
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <div
        className="detail-modal modal-scroll"
        style={{ width: "min(1040px, calc(100vw - 24px))" }}
        role="dialog"
        aria-modal="true"
        aria-label="Review courses"
      >
        <button
          className="modal-close icon-btn"
          title="Close"
          autoFocus
          onClick={close}
        >
          <X size={18} />
        </button>
        <h2>Review courses</h2>
        <p className="course-detail-code">
          {source.filename} · {total} courses
          {total > items.length && `, first ${items.length} shown`}
        </p>
        {source.extraction?.curriculum?.skipped_rows > 0 && (
          <div className="notice-bar">
            {source.extraction.curriculum.skipped_rows} course rows could not be
            read and are missing below.
          </div>
        )}
        {error && <ErrorBox error={error} />}
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                {[
                  "Code",
                  "Name",
                  "L",
                  "T",
                  "P",
                  "Credits",
                  "Sem.",
                  "Type",
                  "Page",
                  "State",
                  "",
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((c) => (
                <tr key={c.id}>
                  <td>{c.course_code}</td>
                  {edit?.id === c.id ? (
                    <>
                      <td>
                        <input
                          aria-label="Name"
                          value={edit.course_name}
                          onChange={(e) =>
                            setEdit({ ...edit, course_name: e.target.value })
                          }
                        />
                      </td>
                      {keys.map((k) => (
                        <td key={k}>{number(k)}</td>
                      ))}
                      <td>
                        <select
                          aria-label="Type"
                          value={edit.course_type || ""}
                          onChange={(e) =>
                            setEdit({
                              ...edit,
                              course_type: e.target.value || null,
                            })
                          }
                        >
                          <option value="">—</option>
                          {Object.entries(courseTypes).map(([v, l]) => (
                            <option key={v} value={v}>
                              {l}
                            </option>
                          ))}
                        </select>
                      </td>
                    </>
                  ) : (
                    <>
                      <td>{c.course_name}</td>
                      {keys.map((k) => (
                        <td key={k}>{c[k] ?? "—"}</td>
                      ))}
                      <td>{courseTypes[c.course_type] || "—"}</td>
                    </>
                  )}
                  <td>
                    <button
                      className="link-btn"
                      onClick={() =>
                        open({
                          document_id: source.id,
                          document_name: source.filename,
                          page: c.source_page,
                        })
                      }
                    >
                      {c.source_page}
                    </button>
                  </td>
                  <td>
                    <span className={`tag ${c.verified ? "good" : "warn"}`}>
                      {c.verified ? "Checked" : "Unchecked"}
                    </span>
                  </td>
                  <td>
                    {edit?.id === c.id ? (
                      <button
                        className="link-btn"
                        onClick={() =>
                          void run(
                            () =>
                              api(paths.reviewCourse(c.id), {
                                method: "PATCH",
                                body: JSON.stringify(
                                  Object.fromEntries(
                                    ["course_name", "course_type", ...keys].map(
                                      (k) => [k, edit[k]],
                                    ),
                                  ),
                                ),
                              }),
                            `${c.course_code} saved and marked as checked.`,
                          )
                        }
                      >
                        <Check size={13} /> Save
                      </button>
                    ) : (
                      <button className="link-btn" onClick={() => setEdit(c)}>
                        Edit
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="button-row">
          <button
            className="primary-btn"
            disabled={items.every((c) => c.verified)}
            onClick={() =>
              void run(
                () => api(paths.verifyCourses(source.id), { method: "POST" }),
                "All courses marked as checked.",
              )
            }
          >
            <Check size={15} /> Mark all {total} as checked
          </button>
        </div>
      </div>
    </div>
  );
}
