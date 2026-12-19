import { RunForm } from "@/components/RunForm";

export default function HomePage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Run a task</h1>
        <p className="mt-1 text-sm text-muted">
          An LLM agent runs your task; its trajectory is judged by LangChain&apos;s Raven 1 trajectory model and stored.
        </p>
      </div>
      <div className="rounded-lg border border-border bg-surface p-4 sm:p-6">
        <RunForm />
      </div>
    </div>
  );
}
