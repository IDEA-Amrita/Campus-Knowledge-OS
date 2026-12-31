/** Mirrors the backend schemas. */
export type Role = "student" | "faculty" | "department_admin" | "platform_admin";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  department_code: string | null;
  regulation_year: string | null;
  batch_year: number | null;
  section: string | null;
  is_class_rep: boolean;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  user: User;
}

export interface DocumentItem {
  id: string;
  filename: string;
  title: string | null;
  doc_type: "curriculum" | "notice" | "pyq" | "campus";
  status: "pending" | "processing" | "indexed" | "failed" | "discarded";
  page_count: number | null;
  permitted_departments: string[] | null;
  error_message: string | null;
  created_at: string;
  notice_id: string | null;
  notice_status: NoticeStatus | null;
}

export interface AuditItem {
  id: string;
  user_email: string | null;
  action: string;
  entity_type: string | null;
  entity_name: string | null;
  ip_address: string | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
}

export interface Citation {
  number: number;
  document_id: string;
  document_name: string;
  page: number;
  section: string | null;
  excerpt: string;
  source_url: string | null;
  live?: boolean;
}

export interface Evidence {
  intent?: string;
  abstained: boolean;
  partial?: boolean;
  citations: Citation[];
  confidence: "high" | "medium" | "low" | null;
  suggestions: string[];
  /** What to ask Gemini instead, when our own AI is at its limit. */
  for_gemini?: string | null;
  gemini_question?: string | null;
}

export interface ChatResponse extends Evidence {
  answer: string | null;
  abstention_reason: string | null;
  conversation_id: string;
  message_id: string;
}

export interface ConversationItem {
  id: string;
  title: string;
  updated_at: string;
}

export interface MessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  evidence: Evidence | null;
}

export interface Programme {
  department_code: string;
  title: string;
  regulation_years: string[];
}

export interface CourseItem {
  id: string;
  document_id: string;
  course_code: string;
  course_name: string;
  lecture_hours: number | null;
  tutorial_hours: number | null;
  practical_hours: number | null;
  credits: number | null;
  course_type: "core" | "PE" | "NPE" | "audit" | "mandatory" | "project";
  semester: number | null;
  regulation_year: string;
  department_code: string;
  ltpc_anomaly: boolean;
  other_load: string | null;
  other_load_page: number | null;
  source_page: number | null;
}

export interface CoursePart {
  title: string;
  content: string;
  page: number;
}

export interface CourseDetail extends CourseItem {
  document_name: string;
  prerequisites_raw: string | null;
  prerequisites: { code: string; name: string | null }[];
  units: CoursePart[];
  sections: CoursePart[];
}

export interface ElectiveGroup {
  name: string;
  course_type: "PE" | "NPE";
  courses: CourseItem[];
}

export type NoticeStatus = "pending_verification" | "active" | "superseded" | "rejected";

export interface NoticeAction {
  id: string;
  action_description: string;
  deadline: string | null;
  deadline_time: string | null;
  deadline_verified: boolean;
  page_number: number | null;
  source_text: string | null;
  for_you: boolean | null;
}

export interface NoticeLink {
  id: string;
  title: string;
  issue_date: string | null;
}

export interface NoticeItem {
  id: string;
  document_id: string;
  title: string;
  reference_number: string | null;
  issuing_authority: string | null;
  issue_date: string | null;
  effective_date: string | null;
  expiry_date: string | null;
  venue: string | null;
  plain_summary: string | null;
  status: NoticeStatus;
  closed: boolean;
  updates_earlier: boolean;
  next_action: NoticeAction | null;
}

export interface NoticeDetail extends NoticeItem {
  actions: NoticeAction[];
  tamil_summary: string | null;
  page_count: number | null;
  source_url: string | null;
  replaces: NoticeLink | null;
  replaced_by: NoticeLink | null;
}

export interface PendingNotice {
  id: string;
  title: string;
  status: NoticeStatus;
  issue_date: string | null;
  created_at: string;
  issuing_authority: string | null;
  has_revision_candidate: boolean;
}

export interface Audience {
  roles: string[];
  departments: string[];
  batch_years: number[];
  degrees: string[];
}

export interface Change {
  what: string;
  old: string | null;
  new: string | null;
}

export interface NoticeReview extends NoticeItem {
  audience_scope: Audience;
  actions: NoticeAction[];
  page_count: number | null;
  source_url: string | null;
  rejection_reason: string | null;
  read_by: "model" | "rules" | "rules_and_model";
  scanned: boolean;
  unreadable_pages: number[];
  candidate: NoticeLink | null;
  diff: {
    changed_dates: Change[];
    changed_venue: { old: string | null; new: string | null } | null;
    changed_other: Change[];
    text_diff: { kind: "added" | "removed"; text: string }[];
  } | null;
  department_locked: string | null;
}

export interface Reminder {
  id: string;
  notice_id: string;
  title: string;
  remind_at: string;
  due: boolean;
  deadline: string | null;
  notice_changed: boolean;
  replaced_by: NoticeLink | null;
}

export type ExamKind = "mid_semester" | "end_semester" | "lab_evaluation" | "supplementary" | "model" | "other";

interface Region {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface PaperQuestion {
  id: string;
  document_id: string;
  number: string;
  text: string;
  marks: number | null;
  is_or_alternative: boolean;
  has_diagram: boolean;
  scanned: boolean;
  /** Formulas may be wrong or missing in the text. */
  check_original: boolean;
  topic: string | null;
  unit_number: number | null;
  page_number: number;
  /** "rest" is where a long question goes on over the page. */
  bbox: (Region & { rest: (Region & { page: number })[] }) | null;
  subject_code: string | null;
  subject_name: string;
  branches: string[];
  academic_year: number;
  exam_type: ExamKind;
}

export interface QuestionPage extends Page<PaperQuestion> {
  subject: string | null;
  topics: { topic: string; unit_number: number | null; questions: number; years: number[] }[];
}

export interface PaperQuestionDetail extends PaperQuestion {
  title: string;
  source_url: string | null;
  units_from: string | null;
}

export interface PaperChoices {
  subjects: { code: string | null; name: string; papers: number }[];
  branches: string[];
  years: number[];
  papers: number;
}

export interface ClassChoice {
  degree: string;
  programme: string;
  semester: number;
  section: string;
}

export interface Lesson {
  weekday: number;
  starts: string;
  ends: string;
  title: string;
  course_code: string | null;
  room: string | null;
  is_lab: boolean;
  who: string | null;
  assists: boolean;
}

export interface WeekView {
  title: string;
  academic_year: string | null;
  slots: { number: number | null; starts: string; ends: string }[];
  lessons: Lesson[];
  document_id: string | null;
  source_url: string | null;
  advisors: string[];
}

/** The last check of the campus intranet. */
export interface SyncReport {
  every_hours: number;
  state: "never" | "running" | "done" | "failed";
  started: string | null;
  finished: string | null;
  problem: string | null;
  checked: number;
  added: number;
  changed: number;
  removed: number;
  papers: number;
  failed: string[];
  waiting: string[];
}

export type UpdateKind = "evaluation" | "assignment" | "class_change" | "other";

export interface ClassUpdate {
  id: string;
  department_code: string;
  batch_year: number;
  section: string | null;
  kind: UpdateKind;
  title: string;
  course_code: string | null;
  course_name: string | null;
  topics: string | null;
  due_date: string;
  due_time: string | null;
  venue: string | null;
  details: string | null;
  posted_name: string;
  created_at: string;
  can_edit: boolean;
  /** Added by the reader for themselves. */
  private: boolean;
  study: { name: string; covers: string[]; done: boolean }[];
}

/** What was understood from one typed line. */
export interface UpdateDraft {
  kind: UpdateKind;
  title: string;
  course: string | null;
  topics: string | null;
  due_date: string | null;
  due_time: string | null;
  venue: string | null;
  details?: string | null;
  department_code: string | null;
  batch_year: number | null;
  section: string | null;
}

export interface ClassOption {
  department_code: string;
  batch_year: number;
  semester: number;
  sections: string[];
}

export interface PostingChoices {
  can_post: boolean;
  can_appoint: boolean;
  classes: ClassOption[];
}

export interface Representative {
  id: string;
  full_name: string;
  email: string;
  batch_year: number | null;
  section: string | null;
}

export type EventKind =
  | "hackathon"
  | "workshop"
  | "talk"
  | "competition"
  | "placement"
  | "fest"
  | "course"
  | "announcement"
  | "other";

export interface CampusEvent {
  id: string;
  kind: EventKind;
  title: string;
  summary: string | null;
  starts_on: string | null;
  ends_on: string | null;
  starts_at: string | null;
  register_by: string | null;
  when_text: string | null;
  venue: string | null;
  organiser: string | null;
  eligibility: string | null;
  link: string | null;
  received_at: string;
}

export interface EventDetail extends CampusEvent {
  subject: string;
  original: string;
}

export interface EventList extends Page<CampusEvent> {
  kinds: EventKind[];
}

export interface MailReport {
  configured: boolean;
  checked: string | null;
  problem: string | null;
  last_mail: string | null;
  quiet_days: number | null;
  waiting: number;
  published: number;
  held: { id: string; sender: string; subject: string; received_at: string; reason: string | null }[];
  senders: { address: string; trusted: boolean }[];
}

/** One topic to study. */
export interface StudyPart {
  key: string;
  name: string;
  covers: string[];
  unit: number | null;
  done: boolean;
  planned_for: string | null;
}

export interface StudyTask {
  key: string;
  update_id: string | null;
  kind: "evaluation" | "assignment" | "exam";
  subject: string;
  title: string;
  course: string | null;
  due: string;
  at: string | null;
  venue: string | null;
  details: string | null;
  posted_by: string;
  private: boolean;
  unsaid: boolean;
  parts: StudyPart[];
}

/** Without a part it is the last day: revision and one whole paper. */
export interface StudyStep {
  task: string;
  part: string | null;
}

export interface StudyBoard {
  today: string;
  tasks: StudyTask[];
  days: { day: string; steps: StudyStep[] }[];
  moved: string[];
  needs_section: boolean;
}

export interface Practice {
  paper: string | null;
  items: PaperQuestion[];
}

export interface WorkedAnswer {
  text: string;
  notes: string[];
}

export interface GpaSource {
  document_id: string;
  document_name: string;
  page: number;
  source_url: string | null;
}

export interface GpaPlan {
  programmes: { code: string; title: string; regulations: string[] }[];
  /** Without a programme nothing else is there either. */
  programme: string | null;
  regulation: string | null;
  semester: number | null;
  semesters: number[];
  courses: { key: string; code: string | null; name: string; credits: number; optional: boolean }[];
  ungraded: string[];
  credits: number;
  /** More courses are listed than a student takes. */
  choose: boolean;
  credits_before: number | null;
  credits_of_degree: number | null;
  grades: Record<string, number>;
  curriculum: GpaSource | null;
  rules: GpaSource | null;
  formula: GpaSource | null;
}

export interface GpaResult {
  lines: { key: string; name: string; credits: number; grade: string; points: number; product: number }[];
  missing: string[];
  estimated: boolean;
  sgpa: number | null;
  cgpa: number | null;
  target: { wanted: number; needed: number; best: number; grade: string | null; later: number | null } | null;
  steps: string[];
}
