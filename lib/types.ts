/**
 * TypeScript mirror of src/trajectory_eval/schemas.py (Pydantic, JSON mode).
 * UUIDs and datetimes arrive as ISO strings. Fields with Pydantic defaults are
 * always present in responses, so they are non-optional here.
 */

export type Role = "system" | "user" | "assistant" | "tool";
export type StopReason = "final_answer" | "max_steps" | "error";
export type Verdict = "pass" | "fail" | "unknown";

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface Step {
  index: number;
  role: Role;
  content: string | null;
  tool_calls: ToolCall[];
  /** Set on role="tool". */
  tool_call_id: string | null;
  /** Tool name on role="tool". */
  name: string | null;
  latency_ms: number | null;
}

export interface Usage {
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number | null;
}

export interface Trajectory {
  agent: string;
  model: string;
  task: string;
  steps: Step[];
  final_answer: string | null;
  stop_reason: StopReason;
  /** Why the agent stopped, when stop_reason === "error". */
  error: string | null;
  usage: Usage;
  latency_ms: number;
}

/** The judge's answer to one evaluation question. */
export interface CriterionResult {
  name: string;
  /** Normalised to [0, 1]. */
  score: number | null;
  /** As returned (probability-weighted level index). */
  raw_score: number | null;
  confidence: number | null;
  /** Per level, worst -> best. */
  probabilities: number[] | null;
  evidence: string | null;
}

export interface Evaluation {
  judge_model: string;
  verdict: Verdict;
  /** Normalised to [0, 1] when the judge gives a score. */
  score: number | null;
  reasoning: string | null;
  criteria: CriterionResult[];
  /** The judge's untouched response. */
  raw: Record<string, unknown>;
  latency_ms: number;
}

export interface RunRequest {
  task: string;
  agent?: string;
}

export interface RunRecord {
  id: string;
  created_at: string;
  task: string;
  agent: string;
  trajectory: Trajectory | null;
  evaluation: Evaluation | null;
  error: string | null;
}

export interface RunSummary {
  id: string;
  created_at: string;
  task: string;
  agent: string;
  model: string | null;
  verdict: Verdict | null;
  score: number | null;
  n_steps: number;
  latency_ms: number | null;
  error: string | null;
}

export interface AgentsResponse {
  agents: string[];
}

export interface RunsResponse {
  runs: RunSummary[];
}

export interface ApiErrorBody {
  detail: string | unknown;
}
