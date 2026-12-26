import type { Lesson, WeekView } from "@/types/api";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const short = (time: string) => time.slice(0, 5);

function Entry({ lesson }: { lesson: Lesson }) {
  return (
    <>
      <span className="block font-medium leading-snug">{lesson.title}</span>
      {lesson.assists && <span className="block text-soft">Assists</span>}
      {lesson.room && <span className="block text-soft">{lesson.room}</span>}
      {lesson.who && <span className="block text-soft">{lesson.who}</span>}
    </>
  );
}

/** Days as rows and slots as columns, as on the printed sheet. On a phone each day is a list. */
export function Week({ week }: { week: WeekView }) {
  const days = [1, 2, 3, 4, 5, 6, 0].filter((day) => day >= 1 && day <= 5 || week.lessons.some((item) => item.weekday === day));
  const of = (day: number) => week.lessons.filter((item) => item.weekday === day);
  const today = new Date().getDay();
  // Breaks hold no class, and the early and late slots are often empty.
  const used = week.slots.map((slot) => week.lessons.some((item) => item.starts < slot.ends && slot.starts < item.ends));
  const first = used.indexOf(true);
  const last = used.lastIndexOf(true);
  const slots = week.slots.filter((slot, place) => slot.number !== null && place >= first && place <= last);

  function cells(day: number) {
    const lessons = of(day);
    const shown = [];
    for (let place = 0; place < slots.length; ) {
      const slot = slots[place];
      if (!slot) break;
      const inside = (at: number) => {
        const other = slots[at];
        return other ? lessons.filter((item) => item.starts < other.ends && other.starts < item.ends) : [];
      };
      const here = inside(place);
      let span = 1;
      while (here.length && inside(place + span).length === here.length && inside(place + span).every((item) => here.includes(item))) span++;
      shown.push(
        <td key={slot.starts} colSpan={span} className="border-l border-line p-1 align-top">
          {here.map((lesson) => (
            <div
              key={lesson.title + lesson.starts + lesson.who}
              className={`h-full break-words rounded-lg px-2 py-1.5 text-xs [&+div]:mt-1 ${lesson.is_lab ? "bg-tint" : "bg-rail"}`}
            >
              <Entry lesson={lesson} />
            </div>
          ))}
        </td>,
      );
      place += span;
    }
    return shown;
  }

  return (
    <>
      {slots.length > 0 && (
        <div className="mt-5 hidden overflow-x-auto rounded-xl border border-line lg:block">
          <table className="w-full min-w-[56rem] table-fixed text-left text-sm">
            <thead>
              <tr>
                <th className="w-24 px-3 py-2 font-medium text-soft">Day</th>
                {slots.map((slot) => (
                  <th key={slot.starts} scope="col" className="border-l border-line px-2 py-2 text-xs font-medium text-soft">
                    <span className="block text-ink">Slot {slot.number}</span>
                    <span className="tabular-nums">
                      {short(slot.starts)} to {short(slot.ends)}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {days.map((day) => (
                <tr key={day} className="border-t border-line">
                  <th scope="row" className={`px-3 py-3 align-top text-sm font-medium ${day === today ? "text-accent" : ""}`}>
                    {DAYS[day]}
                  </th>
                  {cells(day)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className={`mt-5 space-y-6 ${slots.length > 0 ? "lg:hidden" : ""}`}>
        {days.map((day) => (
          <section key={day}>
            <h2 className={`text-sm font-medium ${day === today ? "text-accent" : ""}`}>{DAYS[day]}</h2>
            {of(day).length === 0 ? (
              <p className="mt-1 text-sm text-soft">No classes</p>
            ) : (
              <ul className="mt-1 divide-y divide-line">
                {of(day).map((lesson) => (
                  <li key={lesson.title + lesson.starts + lesson.who} className="flex gap-4 py-2.5 text-sm">
                    <span className="w-24 shrink-0 tabular-nums text-soft">
                      {short(lesson.starts)} to {short(lesson.ends)}
                    </span>
                    <span className="min-w-0">
                      <Entry lesson={lesson} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>
    </>
  );
}
