import type { Role } from "@/types/api";

export const roleNames: Record<Role, string> = {
  student: "Student",
  faculty: "Faculty",
  department_admin: "Department administrator",
  platform_admin: "Platform administrator",
};
