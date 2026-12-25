import type { CourseItem } from "@/types/api";

export function hours(course: CourseItem) {
  return course.lecture_hours === null
    ? "Not stated"
    : `${course.lecture_hours}-${course.tutorial_hours}-${course.practical_hours}`;
}

interface Props {
  title: string;
  courses: CourseItem[];
  open?: string;
  onOpen: (course: CourseItem) => void;
}

export function CourseTable({ title, courses, open, onOpen }: Props) {
  const credits = courses.reduce((sum, course) => sum + (course.credits ?? 0), 0);
  return (
    <section>
      <h2 className="flex items-baseline justify-between text-lg font-semibold tracking-tight">
        {title}
        <span className="text-sm font-normal text-soft">
          {courses.length} {courses.length === 1 ? "course" : "courses"}
          {title.startsWith("Semester") && `, ${credits} credits listed`}
        </span>
      </h2>
      <table className="mt-2 w-full text-left text-sm">
        <thead className="border-b border-line text-soft">
          <tr>
            <th className="w-24 py-2 pr-3 font-medium">Code</th>
            <th className="py-2 pr-3 font-medium">Course</th>
            <th className="hidden w-24 py-2 pr-3 font-medium sm:table-cell">L-T-P</th>
            <th className="w-16 py-2 text-right font-medium">Credits</th>
          </tr>
        </thead>
        <tbody>
          {courses.map((course) => (
            <tr
              key={course.id}
              onClick={() => onOpen(course)}
              className={`cursor-pointer border-b border-line transition-colors ${open === course.id ? "bg-tint" : "hover:bg-hover"}`}
            >
              <td className="py-2.5 pr-3 align-top tabular-nums text-soft">{course.course_code}</td>
              <td className="py-2.5 pr-3 align-top">
                <button
                  onClick={(event) => {
                    event.stopPropagation();
                    onOpen(course);
                  }}
                  className="text-left font-medium"
                >
                  {course.course_name}
                </button>
              </td>
              <td className="hidden py-2.5 pr-3 align-top tabular-nums sm:table-cell">{hours(course)}</td>
              <td className="py-2.5 text-right align-top tabular-nums">{course.credits ?? "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
