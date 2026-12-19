import { formatMs, prettyJson } from "@/lib/format";
import type { Role, Step, ToolCall } from "@/lib/types";
import { JsonBlock } from "./ui";

const roleStyles: Record<Role, { label: string; chip: string; border: string }> = {
  system: { label: "System", chip: "bg-neutral-bg text-muted", border: "border-l-muted/50" },
  user: { label: "User", chip: "bg-accent/15 text-accent", border: "border-l-accent" },
  assistant: { label: "Assistant", chip: "bg-pass-bg text-pass", border: "border-l-pass" },
  tool: { label: "Tool", chip: "bg-warn-bg text-warn", border: "border-l-warn" },
};

/** DOM ids so tool calls and their results can link to each other. */
const callAnchor = (id: string) => `call-${id}`;
const resultAnchor = (id: string) => `result-${id}`;

function Content({ text }: { text: string | null }) {
  if (text == null || text === "") return <p className="text-sm text-muted italic">(no content)</p>;
  return <p className="text-sm leading-relaxed break-words whitespace-pre-wrap">{text}</p>;
}

function ToolCallView({ call, hasResult }: { call: ToolCall; hasResult: boolean }) {
  return (
    <div id={callAnchor(call.id)} className="scroll-mt-20 rounded-md border border-border bg-surface-2/50 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm">
          <span className="text-muted">calls </span>
          <span className="font-mono font-semibold">{call.name}</span>
        </p>
        <span className="font-mono text-xs text-muted">
          {hasResult ? (
            <a href={`#${resultAnchor(call.id)}`} className="hover:text-accent hover:underline">
              {call.id} → result
            </a>
          ) : (
            <>{call.id} · no result</>
          )}
        </span>
      </div>
      <div className="mt-2">
        <JsonBlock value={prettyJson(call.arguments)} />
      </div>
    </div>
  );
}

function StepCard({ step, resultIds, callIds }: { step: Step; resultIds: Set<string>; callIds: Set<string> }) {
  const style = roleStyles[step.role];
  const header = (
    <div className="flex flex-wrap items-center gap-2">
      <span className="font-mono text-xs text-muted tabular-nums">#{step.index}</span>
      <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${style.chip}`}>{style.label}</span>
      {step.role === "tool" && step.name && <span className="font-mono text-sm font-medium">{step.name}</span>}
      {step.role === "tool" && step.tool_call_id && (
        <span className="font-mono text-xs text-muted">
          for{" "}
          {callIds.has(step.tool_call_id) ? (
            <a href={`#${callAnchor(step.tool_call_id)}`} className="hover:text-accent hover:underline">
              {step.tool_call_id}
            </a>
          ) : (
            step.tool_call_id
          )}
        </span>
      )}
      {step.latency_ms != null && (
        <span className="ml-auto font-mono text-xs text-muted tabular-nums">{formatMs(step.latency_ms)}</span>
      )}
    </div>
  );

  const body = (
    <div className="mt-2 space-y-3">
      {(step.content != null || step.tool_calls.length === 0) &&
        (step.role === "tool" ? <ToolResult text={step.content} /> : <Content text={step.content} />)}
      {step.tool_calls.map((c) => (
        <ToolCallView key={c.id} call={c} hasResult={resultIds.has(c.id)} />
      ))}
    </div>
  );

  const anchorId = step.role === "tool" && step.tool_call_id ? resultAnchor(step.tool_call_id) : undefined;
  const base = `scroll-mt-20 rounded-lg border border-l-4 border-border bg-surface p-3 sm:p-4 ${style.border}`;

  if (step.role === "system") {
    return (
      <li id={anchorId} className={base}>
        <details className="group">
          <summary className="cursor-pointer list-none select-none [&::-webkit-details-marker]:hidden">
            {header}
            <span className="mt-1 block text-xs text-accent group-open:hidden">Show system prompt</span>
          </summary>
          {body}
        </details>
      </li>
    );
  }

  return (
    <li id={anchorId} className={base}>
      {header}
      {body}
    </li>
  );
}

/** Returns the parsed value when `text` is a JSON object/array, otherwise undefined. */
function parseJsonObject(text: string): unknown {
  try {
    const parsed: unknown = JSON.parse(text);
    return parsed !== null && typeof parsed === "object" ? parsed : undefined;
  } catch {
    return undefined;
  }
}

function ToolResult({ text }: { text: string | null }) {
  if (text == null || text === "") return <Content text={text} />;
  // Tool output is often JSON: pretty-print it when it parses.
  const json = parseJsonObject(text);
  if (json !== undefined) return <JsonBlock value={prettyJson(json)} />;
  return (
    <pre className="overflow-auto rounded-md bg-surface-2 p-3 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap">
      {text}
    </pre>
  );
}

export function Timeline({ steps }: { steps: Step[] }) {
  const resultIds = new Set(steps.filter((s) => s.role === "tool" && s.tool_call_id).map((s) => s.tool_call_id as string));
  const callIds = new Set(steps.flatMap((s) => s.tool_calls.map((c) => c.id)));
  if (steps.length === 0) return <p className="text-sm text-muted">The trajectory has no steps.</p>;
  return (
    <ol className="space-y-3">
      {steps.map((s) => (
        <StepCard key={s.index} step={s} resultIds={resultIds} callIds={callIds} />
      ))}
    </ol>
  );
}
