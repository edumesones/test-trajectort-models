import { formatMs, prettyJson } from "@/lib/format";
import type { Evaluation } from "@/lib/types";
import { Card, JsonBlock, ScoreBar, VerdictBadge } from "./ui";

export function EvaluationPanel({ evaluation }: { evaluation: Evaluation }) {
  const hasRaw = Object.keys(evaluation.raw).length > 0;
  return (
    <Card className="p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <VerdictBadge verdict={evaluation.verdict} size="lg" />
          <span className="text-xs text-muted">
            by <span className="font-mono">{evaluation.judge_model}</span> · {formatMs(evaluation.latency_ms)}
          </span>
        </div>
      </div>
      <div className="mt-4">
        <p className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Score</p>
        <ScoreBar score={evaluation.score} label="Judge score" />
      </div>
      <div className="mt-4">
        <p className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Reasoning</p>
        {evaluation.reasoning ? (
          <p className="text-sm leading-relaxed break-words whitespace-pre-wrap">{evaluation.reasoning}</p>
        ) : (
          <p className="text-sm text-muted italic">The judge did not return reasoning.</p>
        )}
      </div>
      {evaluation.criteria.length > 0 && (
        <div className="mt-4">
          <p className="mb-2 text-xs font-medium tracking-wide text-muted uppercase">Criteria</p>
          <ul className="divide-y divide-border rounded-md border border-border">
            {evaluation.criteria.map((c) => (
              <li key={c.name} className="space-y-1.5 p-3">
                <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                  <span className="font-mono text-sm font-medium break-all">{c.name}</span>
                  <div className="flex items-center gap-3 sm:w-80 sm:shrink-0">
                    <div className="min-w-0 flex-1">
                      <ScoreBar score={c.score} label={`${c.name} score`} />
                    </div>
                    <span
                      className="shrink-0 text-xs text-muted tabular-nums"
                      title="Judge confidence: probability of the most likely level"
                    >
                      conf {c.confidence == null ? "–" : c.confidence.toFixed(2)}
                    </span>
                  </div>
                </div>
                {c.probabilities && c.probabilities.length > 0 && (
                  <p className="font-mono text-xs text-muted">
                    p(levels, worst→best) = [{c.probabilities.map((p) => p.toFixed(2)).join(", ")}]
                    {c.raw_score != null && <> · raw {c.raw_score.toFixed(2)}</>}
                  </p>
                )}
                {c.evidence && <p className="text-sm leading-relaxed break-words whitespace-pre-wrap">{c.evidence}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <details className="group mt-4">
        <summary className="cursor-pointer text-sm font-medium text-accent select-none">
          Raw judge response {hasRaw ? "" : "(empty)"}
        </summary>
        <div className="mt-2">
          <JsonBlock value={prettyJson(evaluation.raw)} />
        </div>
      </details>
    </Card>
  );
}
