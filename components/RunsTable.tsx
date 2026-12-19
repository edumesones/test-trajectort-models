"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { errorMessage, listRuns } from "@/lib/api";
import { formatDate, formatMs, formatScore, truncate } from "@/lib/format";
import type { RunSummary } from "@/lib/types";
import { ErrorBanner, Spinner, VerdictBadge } from "./ui";

export function RunsTable() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await listRuns(50);
      // The API returns newest first; sort defensively anyway.
      setRuns([...list].sort((a, b) => b.created_at.localeCompare(a.created_at)));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data fetch
    void load();
  }, [load]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold tracking-tight">History</h1>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-1.5 text-sm hover:border-accent disabled:opacity-60"
        >
          {loading && <Spinner />}
          Refresh
        </button>
      </div>

      {error && <ErrorBanner title="Could not load runs">{error}</ErrorBanner>}

      {!runs && loading && <p className="text-sm text-muted">Loading runs…</p>}

      {runs && runs.length === 0 && (
        <p className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted">
          No runs yet.{" "}
          <Link href="/" className="text-accent underline">
            Start one
          </Link>
          .
        </p>
      )}

      {runs && runs.length > 0 && (
        <>
          {/* Phone: stacked cards */}
          <ul className="space-y-3 md:hidden">
            {runs.map((r) => (
              <li key={r.id}>
                <Link
                  href={`/runs/${r.id}`}
                  className="block rounded-lg border border-border bg-surface p-3 hover:border-accent"
                >
                  <div className="flex items-start justify-between gap-3">
                    <p className="text-sm font-medium break-words">{truncate(r.task, 120)}</p>
                    {r.error ? (
                      <span className="shrink-0 rounded-full bg-fail-bg px-2 py-0.5 text-xs font-semibold text-fail uppercase">
                        error
                      </span>
                    ) : (
                      <VerdictBadge verdict={r.verdict} />
                    )}
                  </div>
                  <p className="mt-1.5 text-xs text-muted">{formatDate(r.created_at)}</p>
                  <dl className="mt-2 grid grid-cols-3 gap-2 text-xs">
                    <div className="min-w-0">
                      <dt className="text-muted">Agent</dt>
                      <dd className="truncate">{r.agent}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-muted">Score</dt>
                      <dd className="font-mono tabular-nums">{formatScore(r.score)}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-muted">Steps · Latency</dt>
                      <dd className="font-mono tabular-nums">
                        {r.n_steps} · {formatMs(r.latency_ms)}
                      </dd>
                    </div>
                  </dl>
                </Link>
              </li>
            ))}
          </ul>

          {/* Desktop: table */}
          <div className="hidden overflow-x-auto rounded-lg border border-border bg-surface md:block">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Past runs, newest first</caption>
              <thead className="border-b border-border bg-surface-2 text-xs tracking-wide text-muted uppercase">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium whitespace-nowrap">Date</th>
                  <th scope="col" className="px-3 py-2 font-medium">Task</th>
                  <th scope="col" className="px-3 py-2 font-medium">Agent</th>
                  <th scope="col" className="px-3 py-2 font-medium">Model</th>
                  <th scope="col" className="px-3 py-2 font-medium">Verdict</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Score</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Steps</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Latency</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {runs.map((r) => (
                  <tr key={r.id} className="hover:bg-surface-2">
                    <td className="px-3 py-2 whitespace-nowrap text-muted">{formatDate(r.created_at)}</td>
                    <td className="min-w-64 px-3 py-2">
                      <Link href={`/runs/${r.id}`} className="line-clamp-2 font-medium hover:text-accent hover:underline" title={r.task}>
                        {truncate(r.task, 140)}
                      </Link>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">{r.agent}</td>
                    <td className="px-3 py-2 whitespace-nowrap text-muted">{r.model ?? "–"}</td>
                    <td className="px-3 py-2">
                      {r.error ? (
                        <span
                          className="rounded-full bg-fail-bg px-2 py-0.5 text-xs font-semibold text-fail uppercase"
                          title={r.error}
                        >
                          error
                        </span>
                      ) : (
                        <VerdictBadge verdict={r.verdict} />
                      )}
                    </td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">{formatScore(r.score)}</td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">{r.n_steps}</td>
                    <td className="px-3 py-2 text-right font-mono whitespace-nowrap tabular-nums">
                      {formatMs(r.latency_ms)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
