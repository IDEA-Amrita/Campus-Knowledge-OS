import { useEffect, useState, type FormEvent } from "react";
import { BookOpen, ExternalLink, Search } from "lucide-react";
import { api, asArray, messageOf, paths } from "./api";
import { useSource } from "./SourceViewer";
import { Empty, ErrorBox, Header, Loading, cap, type User } from "./ui";

const unique = (papers: any[], key: string): any[] =>
  [...new Set(papers.map((p) => p[key]).filter(Boolean))].sort();
export function Papers({ user }: { user: User | null }) {
  const open = useSource();
  const empty = { branch: "", subject: "", year: "", exam: "", marks: "" };
  const [term, setTerm] = useState(""),
    [filters, setFilters] = useState(empty),
    [papers, setPapers] = useState<any[]>([]),
    [items, setItems] = useState<any[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const search = async (e?: FormEvent, chosen = filters) => {
    e?.preventDefault();
    setBusy(true);
    setError("");
    const year = chosen.year ? Number(chosen.year) : undefined;
    try {
      const d = await api<any>(paths.pyqSearch, {
        method: "POST",
        body: JSON.stringify({
          query: term.trim(),
          branches: chosen.branch ? [chosen.branch] : undefined,
          subject_code: chosen.subject || undefined,
          academic_year_from: year,
          academic_year_to: year,
          exam_type: chosen.exam || undefined,
          marks_min: chosen.marks ? Number(chosen.marks) : undefined,
          limit: 50,
        }),
      });
      setItems(asArray(d, "questions"));
    } catch (x) {
      setError(messageOf(x));
      setItems([]);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    setItems([]);
    setPapers([]);
    api<any>(paths.pyqPapers)
      .then((d) => setPapers(asArray(d, "papers")))
      .catch((e) => setError(messageOf(e)));
    void search();
  }, [user?.id]);
  const select = (
    key: keyof typeof empty,
    label: string,
    options: [string, string][],
  ) => (
    <select
      aria-label={label}
      value={filters[key]}
      onChange={(e) => {
        const next = { ...filters, [key]: e.target.value };
        setFilters(next);
        void search(undefined, next);
      }}
    >
      <option value="">{label}</option>
      {options.map(([value, text]) => (
        <option key={value} value={value}>
          {text}
        </option>
      ))}
    </select>
  );
  const same = (key: string) =>
    unique(papers, key).map((x) => [String(x), String(x)] as [string, string]);
  return (
    <>
      <Header
        eyebrow="PRACTICE WITH CONTEXT"
        title="Question papers"
        description="Search previous papers question by question, and open the original page."
      />
      <form
        className="pyq-search surface-card"
        onSubmit={(e) => void search(e)}
      >
        <div className="pyq-search-main">
          <Search size={19} />
          <input
            aria-label="Search questions"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder="Topic or course code, for example “binary trees”"
          />
        </div>
        <div className="pyq-search-filters" style={{ flexWrap: "wrap" }}>
          {select("subject", "All subjects", same("subject_code"))}
          {select("year", "All years", same("academic_year"))}
          {select("branch", "All branches", same("branch"))}
          {select(
            "exam",
            "All exams",
            unique(papers, "exam_type").map((x) => [x, cap(x)]),
          )}
          {select("marks", "Any marks", [
            ["5", "5 or more"],
            ["10", "10 or more"],
          ])}
          <button className="primary-btn" disabled={busy}>
            <Search size={15} /> Search
          </button>
        </div>
      </form>
      {error && <ErrorBox error={error} retry={() => void search()} />}
      {busy ? (
        <Loading label="Searching question papers" />
      ) : items.length ? (
        <div className="pyq-results">
          {items.map((q) => (
            <article className="question-result surface-card" key={q.id}>
              <div className="question-top">
                <span className="question-tag">
                  {[q.subject_code, q.subject_name].filter(Boolean).join(" ") ||
                    "Subject not listed"}
                </span>
                <span>
                  {[q.academic_year || "Year not listed", cap(q.exam_type)]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </div>
              <p>
                {q.is_or_alternative && (
                  <span className="tag">Alternative</span>
                )}{" "}
                {q.question_text}
              </p>
              <div className="question-foot">
                <span>
                  <BookOpen size={13} /> Question {q.question_number}
                  {q.sub_question ? `(${q.sub_question})` : ""}
                </span>
                {q.marks != null && <span>{q.marks} marks</span>}
                {q.branch && <span>{q.branch}</span>}
                {q.ocr && (
                  <span className="tag warn">Read from a scan, may differ</span>
                )}
                <button
                  className="link-btn"
                  onClick={() =>
                    open({
                      document_id: q.document_id,
                      document_name: q.document_name,
                      page: q.page_number,
                    })
                  }
                >
                  <ExternalLink size={13} /> Open page {q.page_number}
                </button>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <Empty
          icon={Search}
          title={papers.length ? "No matching questions" : "No papers yet"}
          description={
            papers.length
              ? "Try a broader topic or clear a filter."
              : "Question papers appear here once an approved source provides them."
          }
        />
      )}
    </>
  );
}
