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
}

export interface AuditItem {
  id: string;
  user_email: string | null;
  action: string;
  entity_type: string | null;
  ip_address: string | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
}
