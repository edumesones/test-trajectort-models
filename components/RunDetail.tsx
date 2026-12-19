"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ApiError, errorMessage, getRun, reevaluateRun } from "@/lib/api";
import { formatCost, formatDate, formatInt, formatMs } from "@/lib/format";
import type { RunRecord, StopReason } from "@/lib/types";
import { EvaluationPanel } from "./EvaluationPanel";
import { Timeline } from "./Timeline";
import { Card, ErrorBanner, Spinner, Stat } from "./ui";

const stopReasonLabel: Record<StopReason, string> = {
  final_answer: "final answer",
  max_steps: "max steps",
  error: "error",
};

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string; notFound: boolean }
  | { status: "ready"; run: RunRecord };

export function RunDetail({ id }: { id: string }) {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [reevaluating, setReevaluating] = useState(false);
  const [reevalError, setReevalError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getRun(id)
      .then((run) => !cancelled && setState({ status: "ready", run }))
      .catch((e: unknown) => {
        if (!cancelled)
          setState({
            status: "error",
            message: errorMessage(e),
            notFound: e instanceof ApiError && e.isNotFound,
          });
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  async function onReevaluate() {
    setReevaluating(true);
    setReevalError(null);
    try {
      const run = await reevaluateRun(id);
      setState({ status: "ready", run });
    } catch (e) {
      setReevalError(errorMessage(e));
    } finally {
      setReevaluating(false);
    }
  }

  if (state.status === "loading") {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-muted">
        <Spinner /> Loading run…
      </p>
    );
  }

  if (state.status === "error") {
    return (
      <div className="space-y-4">
        <ErrorBanner title={state.notFound ? "Run not found" : "Could not load run"}>{state.message}</ErrorBanner>
        <Link href="/runs" className="text-sm text-accent underline">
          ← Back to history
        </Link>
      </div>
    );
  }

  const { run } = state;
  const t = run.trajectory;
  const totalTokens = t ? t.usage.prompt_tokens + t.usage.completion_tokens : null;

  return (
    <div className="space-y-6">
      <div>
        <Link href="/runs" className="text-sm text-muted hover:text-accent">
          ← History
        </Link>
        <h1 className="mt-2 text-xl leading-snug font-semibold tracking-tight break-words sm:text-2xl">{run.task}</h1>
        <p className="mt-1 text-xs text-muted">
          {formatDate(run.created_at)} · <span className="font-mono break-all">{run.id}</span>
        </p>
      </div>

      {run.error && <ErrorBanner title="This run failed">{run.error}</ErrorBanner>}
      {t?.error && !run.error?.includes(t.error) && <ErrorBanner title="Agent stopped with an error">{t.error}</ErrorBanner>}

      <Card className="p-4">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Agent" value={run.agent} />
          <Stat label="Model" value={t?.model ?? "–"} />
          <Stat label="Latency" value={formatMs(t?.latency_ms)} />
          <Stat
            label="Tokens"
            value={
              t ? (
                <span title={`${formatInt(t.usage.prompt_tokens)} prompt + ${formatInt(t.usage.completion_tokens)} completion`}>
                  {formatInt(totalTokens)}
                  <span className="text-muted">
                    {" "}
                    ({formatInt(t.usage.prompt_tokens)}/{formatInt(t.usage.completion_tokens)})
                  </span>
                </span>
              ) : (
                "–"
              )
            }
          />
          <Stat label="Cost" value={formatCost(t?.usage.cost_usd)} />
          <Stat
            label="Stop reason"
            value={
              t ? (
                <span className={t.stop_reason === "final_answer" ? "" : "text-fail"}>
                  {stopReasonLabel[t.stop_reason]}
                </span>
              ) : (
                "–"
              )
            }
          />
        </dl>
      </Card>

      {t?.final_answer != null && (
        <section aria-labelledby="final-answer">
          <h2 id="final-answer" className="mb-2 text-sm font-semibold tracking-wide text-muted uppercase">
            Final answer
          </h2>
          <Card className="p-4">
            <p className="text-sm leading-relaxed break-words whitespace-pre-wrap">{t.final_answer}</p>
          </Card>
        </section>
      )}

      <section aria-labelledby="evaluation">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 id="evaluation" className="text-sm font-semibold tracking-wide text-muted uppercase">
            Evaluation
          </h2>
          <button
            type="button"
            onClick={() => void onReevaluate()}
            disabled={reevaluating || !t}
            title={t ? "Run the judge again on this trajectory" : "No trajectory to evaluate"}
            className="inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-1.5 text-sm hover:border-accent disabled:cursor-not-allowed disabled:opacity-60"
          >
            {reevaluating && <Spinner />}
            {reevaluating ? "Re-evaluating…" : "Re-evaluate"}
          </button>
        </div>
        <div className="space-y-3">
          {reevalError && <ErrorBanner title="Re-evaluation failed">{reevalError}</ErrorBanner>}
          {run.evaluation ? (
            <EvaluationPanel evaluation={run.evaluation} />
          ) : (
            <Card className="p-4 text-sm text-muted">No evaluation was produced for this run.</Card>
          )}
        </div>
      </section>

      <section aria-labelledby="trajectory">
        <h2 id="trajectory" className="mb-2 text-sm font-semibold tracking-wide text-muted uppercase">
          Trajectory {t && <span className="font-normal normal-case">· {t.steps.length} steps</span>}
        </h2>
        {t ? (
          <Timeline steps={t.steps} />
        ) : (
          <Card className="p-4 text-sm text-muted">No trajectory was produced for this run.</Card>
        )}
      </section>
    </div>
  );
}
