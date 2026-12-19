"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { ApiError, createRun, errorMessage, listAgents } from "@/lib/api";
import { ErrorBanner, Spinner } from "./ui";

const EXAMPLES = [
  "What is 17% of 2,340, rounded to two decimals?",
  "What is the population of France divided by the number of French regions? Round to the nearest thousand.",
  "Find the year the Eiffel Tower was completed and compute its square root.",
  "Convert 98.6 °F to Celsius and explain the formula you used.",
];

const MAX_LEN = 2000;

export function RunForm() {
  const router = useRouter();
  const taskId = useId();
  const agentId = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const [task, setTask] = useState("");
  const [agents, setAgents] = useState<string[] | null>(null);
  const [agent, setAgent] = useState("");
  const [agentsError, setAgentsError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [errorTitle, setErrorTitle] = useState("Run failed");

  useEffect(() => {
    let cancelled = false;
    listAgents()
      .then((list) => {
        if (cancelled) return;
        setAgents(list);
        setAgent((current) => current || list[0] || "");
      })
      .catch((e: unknown) => {
        if (!cancelled) setAgentsError(errorMessage(e));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!running) return;
    const start = Date.now();
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 250);
    return () => clearInterval(t);
  }, [running]);

  const trimmed = task.trim();
  const canSubmit = !running && trimmed.length > 0 && trimmed.length <= MAX_LEN && agent !== "";

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setError(null);
    setElapsed(0);
    setRunning(true);
    try {
      const run = await createRun({ task: trimmed, agent });
      router.push(`/runs/${run.id}`);
    } catch (err) {
      setErrorTitle(
        err instanceof ApiError && err.isRateLimited
          ? "Limit reached"
          : err instanceof ApiError && err.isUnauthorized
            ? "Signed out"
            : "Run failed",
      );
      setError(errorMessage(err));
      setRunning(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-5" aria-busy={running}>
      <div>
        <div className="flex items-baseline justify-between">
          <label htmlFor={taskId} className="text-sm font-medium">
            Task
          </label>
          <span className={`text-xs tabular-nums ${task.length > MAX_LEN ? "text-fail" : "text-muted"}`}>
            {task.length}/{MAX_LEN}
          </span>
        </div>
        <textarea
          id={taskId}
          ref={textareaRef}
          value={task}
          onChange={(e) => setTask(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit();
          }}
          rows={5}
          disabled={running}
          placeholder="Describe what the agent should do…"
          className="mt-1.5 block w-full resize-y rounded-md border border-border bg-surface px-3 py-2 text-base shadow-sm placeholder:text-muted focus:border-accent focus:outline-none focus-visible:outline-2 disabled:opacity-60 sm:text-sm"
          aria-describedby={`${taskId}-hint`}
        />
        <p id={`${taskId}-hint`} className="mt-1 text-xs text-muted">
          Ctrl/⌘ + Enter to run.
        </p>
      </div>

      <div>
        <p className="text-sm font-medium" id={`${taskId}-examples`}>
          Examples
        </p>
        <ul className="mt-1.5 flex flex-wrap gap-2" aria-labelledby={`${taskId}-examples`}>
          {EXAMPLES.map((ex) => (
            <li key={ex}>
              <button
                type="button"
                disabled={running}
                onClick={() => {
                  setTask(ex);
                  textareaRef.current?.focus();
                }}
                className="rounded-lg border border-border bg-surface px-3 py-1 text-left text-xs text-muted transition-colors hover:border-accent hover:text-fg disabled:opacity-60"
              >
                {ex}
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
        <div className="sm:w-64">
          <label htmlFor={agentId} className="text-sm font-medium">
            Agent
          </label>
          <select
            id={agentId}
            value={agent}
            onChange={(e) => setAgent(e.target.value)}
            disabled={running || !agents}
            className="mt-1.5 block w-full rounded-md border border-border bg-surface px-3 py-2 text-base focus:border-accent focus:outline-none disabled:opacity-60 sm:text-sm"
          >
            {!agents && !agentsError && <option value="">Loading agents…</option>}
            {agentsError && !agents && <option value="">Unavailable</option>}
            {agents?.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </div>
        <button
          type="submit"
          disabled={!canSubmit}
          className="inline-flex items-center justify-center gap-2 rounded-md bg-accent px-5 py-2 text-sm font-semibold text-accent-fg shadow-sm transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {running && <Spinner />}
          {running ? "Running…" : "Run"}
        </button>
      </div>

      {agentsError && <ErrorBanner title="Could not load agents">{agentsError}</ErrorBanner>}

      {running && (
        <div role="status" aria-live="polite" className="rounded-lg border border-border bg-surface-2 px-4 py-3 text-sm">
          <p className="flex items-center gap-2 font-medium">
            <Spinner className="text-accent" />
            Running the agent and judging its trajectory… <span className="font-mono tabular-nums">{elapsed}s</span>
          </p>
          <p className="mt-1 text-muted">
            The agent solves the task, then Raven 1 evaluates the trajectory and the run is saved. This usually takes
            10–60 seconds; keep this tab open.
          </p>
        </div>
      )}

      {error && <ErrorBanner title={errorTitle}>{error}</ErrorBanner>}
    </form>
  );
}
