import type { Averages } from "@/components/gpa/GpaCalculator";
import type { GpaPlan, GpaResult } from "@/types/api";

const input =
  "press h-10 w-full rounded-lg border border-line bg-raised px-3 text-sm tabular-nums hover:border-soft focus:border-accent focus:outline-none";

function targetText(plan: GpaPlan, target: NonNullable<GpaResult["target"]>) {
  if (target.needed <= 0) return `You keep a CGPA of ${target.wanted} with any passing grades this semester.`;
  if (target.needed > 10) {
    const later =
      target.later === null
        ? ""
        : target.later <= 10
          ? ` Over all semesters that are left you need ${target.later} on average.`
          : " Even the best grades until the end of the degree would not be enough.";
    return `A CGPA of ${target.wanted} can't be reached in semester ${plan.semester} alone. The most you can get to is ${target.best}.${later}`;
  }
  const enough = target.grade ? ` The grade ${target.grade} in every course is enough.` : "";
  return `You need an SGPA of ${target.needed} in semester ${plan.semester}.${enough}`;
}

export function GpaResultPanel({
  plan,
  result,
  averages,
  onChange,
}: {
  plan: GpaPlan;
  result: GpaResult | null;
  averages: Averages;
  onChange: (next: Averages) => void;
}) {
  const first = plan.semester === 1;
  const counted = result?.lines.length ?? 0;
  const part = !!result?.missing.length && counted > 0;
  const number = (value: number | null | undefined) => (value === null || value === undefined ? "–" : value.toFixed(2));

  return (
    <section aria-label="Result" className="@4xl:sticky @4xl:top-8 @4xl:self-start">
      <div className="rounded-xl border border-line bg-raised p-5">
        <div className="grid grid-cols-2 gap-4" aria-live="polite">
          <div>
            <p className="text-sm text-soft">Expected SGPA</p>
            <p className="mt-0.5 text-3xl font-semibold tabular-nums tracking-tight">{number(result?.sgpa)}</p>
          </div>
          <div>
            <p className="text-sm text-soft">New CGPA</p>
            <p className="mt-0.5 text-3xl font-semibold tabular-nums tracking-tight">{number(result?.cgpa)}</p>
          </div>
        </div>
        {part && (
          <p className="mt-2 text-sm text-soft">
            Over {counted} {counted === 1 ? "course" : "courses"} so far. {result.missing.length} still without{" "}
            {result.estimated ? "marks" : "a grade"}.
          </p>
        )}
        {result?.estimated && (
          <p className="mt-2 text-sm text-warn">
            The grades for marks are an estimate. Regular courses are graded relative to the class, and the regulations print
            marks for each grade only for online courses.
          </p>
        )}
        {!first && (
          <div className="mt-5 grid grid-cols-2 gap-3">
            <label className="text-sm text-soft">
              CGPA so far
              <input
                inputMode="decimal"
                placeholder="e.g. 7.8"
                value={averages.cgpa}
                onChange={(event) => onChange({ ...averages, cgpa: event.target.value })}
                className={`${input} mt-1 text-ink`}
              />
            </label>
            <label className="text-sm text-soft">
              Credits so far
              <input
                inputMode="decimal"
                placeholder={plan.credits_before === null ? "e.g. 64" : String(plan.credits_before)}
                value={averages.credits}
                onChange={(event) => onChange({ ...averages, credits: event.target.value })}
                className={`${input} mt-1 text-ink`}
              />
            </label>
          </div>
        )}
        <label className="mt-3 block text-sm text-soft">
          Target CGPA
          <input
            inputMode="decimal"
            placeholder="e.g. 8.5"
            value={averages.target}
            onChange={(event) => onChange({ ...averages, target: event.target.value })}
            className={`${input} mt-1 text-ink`}
          />
        </label>
        {result?.target ? (
          <p className="mt-3 text-sm">{targetText(plan, result.target)}</p>
        ) : (
          averages.target && !averages.cgpa && !first && <p className="mt-3 text-sm text-soft">Enter your CGPA so far as well.</p>
        )}
      </div>
      {!!result?.steps.length && (
        <div className="mt-5">
          <h2 className="text-sm font-medium">How it is worked out</h2>
          <ul className="mt-2 space-y-2 text-sm text-soft">
            {result.steps.map((step) => (
              <li key={step} className="tabular-nums">
                {step}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
