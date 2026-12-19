import type { ReactNode } from "react";
import type { Verdict } from "@/lib/types";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-lg border border-border bg-surface ${className}`}>{children}</div>;
}

const verdictStyles: Record<Verdict, string> = {
  pass: "bg-pass-bg text-pass",
  fail: "bg-fail-bg text-fail",
  unknown: "bg-neutral-bg text-muted",
};

export function VerdictBadge({ verdict, size = "sm" }: { verdict: Verdict | null; size?: "sm" | "lg" }) {
  const v: Verdict = verdict ?? "unknown";
  const sizing = size === "lg" ? "px-3 py-1 text-sm" : "px-2 py-0.5 text-xs";
  return (
    <span
      className={`inline-flex items-center rounded-full font-semibold uppercase tracking-wide ${sizing} ${verdictStyles[v]}`}
    >
      {verdict ?? "n/a"}
    </span>
  );
}

export function ScoreBar({ score, label = "Score" }: { score: number | null; label?: string }) {
  const clamped = score == null ? null : Math.min(1, Math.max(0, score));
  const color = clamped == null ? "bg-muted" : clamped >= 0.7 ? "bg-pass" : clamped >= 0.4 ? "bg-warn" : "bg-fail";
  return (
    <div className="flex items-center gap-3">
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={1}
        aria-valuenow={clamped ?? undefined}
        aria-valuetext={clamped == null ? "No score" : clamped.toFixed(2)}
        className="h-2.5 w-full max-w-xs overflow-hidden rounded-full bg-neutral-bg"
      >
        {clamped != null && <div className={`h-full rounded-full ${color}`} style={{ width: `${clamped * 100}%` }} />}
      </div>
      <span className="font-mono text-sm tabular-nums">{clamped == null ? "–" : clamped.toFixed(2)}</span>
    </div>
  );
}

export function ErrorBanner({ title = "Error", children }: { title?: string; children: ReactNode }) {
  return (
    <div role="alert" className="rounded-lg border border-fail/40 bg-fail-bg px-4 py-3 text-fail">
      <p className="font-semibold">{title}</p>
      <div className="mt-1 text-sm break-words whitespace-pre-wrap">{children}</div>
    </div>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent ${className}`}
    />
  );
}

export function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium tracking-wide text-muted uppercase">{label}</dt>
      <dd className="mt-0.5 truncate font-mono text-sm tabular-nums">{value}</dd>
    </div>
  );
}

export function JsonBlock({ value }: { value: string }) {
  return (
    <pre className="max-h-[32rem] overflow-auto rounded-md bg-surface-2 p-3 font-mono text-xs leading-relaxed whitespace-pre">
      {value}
    </pre>
  );
}
