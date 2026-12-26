"use client";

import { LoaderCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import type { Page } from "@/types/api";

const SIZE = 25;

export interface Column<T> {
  name: string;
  cell: (row: T) => ReactNode;
}

interface Props<T> {
  title: string;
  description: string;
  path: string;
  /** Only rows that match, such as "action=auth.login". */
  filter?: string;
  columns: Column<T>[];
  empty: string;
  /** Shown above the table. */
  children?: ReactNode;
  /** A new value loads the rows again. */
  version?: number;
  /** Keeps loading while any row is unfinished. */
  unfinished?: (row: T) => boolean;
}

/** A paged table of server rows. */
export function DataPage<T extends { id: string }>({
  title,
  description,
  path,
  filter = "",
  columns,
  empty,
  children,
  version = 0,
  unfinished,
}: Props<T>) {
  const [offset, setOffset] = useState(0);
  const [shown, setShown] = useState(filter);
  if (shown !== filter) {
    setShown(filter);
    setOffset(0);
  }
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState<Page<T> | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    api<Page<T>>(`${path}?limit=${SIZE}&offset=${offset}${filter && `&${filter}`}`, { signal: request.signal })
      .then((page) => {
        setData(page);
        setError("");
      })
      .catch((problem: Error) => {
        if (!request.signal.aborted) setError(problem.message);
      });
    return () => request.abort();
  }, [path, filter, offset, attempt, version]);

  const waiting = Boolean(unfinished && data?.items.some(unfinished));
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => document.hidden || setAttempt((count) => count + 1), 5000);
    return () => clearInterval(timer);
  }, [waiting]);

  const pager = "press rounded-lg border border-line px-3 py-1.5 hover:bg-hover disabled:opacity-40";
  return (
    <div className="mx-auto max-w-5xl px-4 py-8 md:px-8">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <p className="mt-1 text-[15px] text-soft">{description}</p>
      {children}
      {error ? (
        <div role="alert" className="mt-8">
          <p className="text-bad">{error}</p>
          <button onClick={() => setAttempt(attempt + 1)} className={`${pager} mt-3 text-sm`}>
            Try again
          </button>
        </div>
      ) : !data ? (
        <LoaderCircle className="mt-10 animate-spin text-soft" aria-label="Loading" />
      ) : data.total === 0 ? (
        <p className="mt-8 text-soft">{empty}</p>
      ) : (
        <>
          <div className="mt-6 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-line text-soft">
                <tr>
                  {columns.map((column) => (
                    <th key={column.name} className="whitespace-nowrap py-2 pr-6 font-medium">
                      {column.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((row) => (
                  <tr key={row.id} className="border-b border-line">
                    {columns.map((column) => (
                      <td key={column.name} className="py-2.5 pr-6 align-top">
                        {column.cell(row)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-4 flex items-center justify-between text-sm">
            <span className="text-soft">
              {offset + 1} to {Math.min(offset + SIZE, data.total)} of {data.total}
            </span>
            <span className="flex gap-2">
              <button className={pager} disabled={offset === 0} onClick={() => setOffset(offset - SIZE)}>
                Newer
              </button>
              <button className={pager} disabled={offset + SIZE >= data.total} onClick={() => setOffset(offset + SIZE)}>
                Older
              </button>
            </span>
          </div>
        </>
      )}
    </div>
  );
}

export function when(value: string) {
  return (
    <time dateTime={value} className="whitespace-nowrap">
      {new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
    </time>
  );
}
