import type { RunRecord, RunSummary } from "./types";

/** Sample data used when NEXT_PUBLIC_USE_MOCK=1 (UI development without the backend). */

export const MOCK_AGENTS = ["react_demo", "plan_and_execute"];

export const MOCK_RUN_ID = "3f6c2a1e-8b4d-4c3e-9a51-7d2e0f9b1c42";
const FAILED_RUN_ID = "a17e5b90-2c3d-4f8e-b6a4-0e1f2d3c4b5a";
const ERROR_RUN_ID = "c0ffee00-1234-4abc-8def-0123456789ab";

const SYSTEM_PROMPT = `You are a helpful assistant that solves tasks step by step.
You have access to the following tools:
- calculator(expression: str): evaluate an arithmetic expression
- search(query: str): search a small knowledge base

Think about which tool to use, call it, read the result, and answer concisely.
When you are done, reply with the final answer only.`;

export const MOCK_RUN: RunRecord = {
  id: MOCK_RUN_ID,
  created_at: "2026-12-19T10:42:13.512Z",
  task: "What is the population of France divided by the number of French regions? Round to the nearest thousand.",
  agent: "react_demo",
  trajectory: {
    agent: "react_demo",
    model: "gpt-4.1-mini",
    task: "What is the population of France divided by the number of French regions? Round to the nearest thousand.",
    steps: [
      { index: 0, role: "system", content: SYSTEM_PROMPT, tool_calls: [], tool_call_id: null, name: null, latency_ms: null },
      {
        index: 1,
        role: "user",
        content:
          "What is the population of France divided by the number of French regions? Round to the nearest thousand.",
        tool_calls: [],
        tool_call_id: null,
        name: null,
        latency_ms: null,
      },
      {
        index: 2,
        role: "assistant",
        content: "I need the population of France and the number of regions. Let me search for both.",
        tool_calls: [
          { id: "call_pop_01", name: "search", arguments: { query: "population of France 2024" } },
          { id: "call_reg_02", name: "search", arguments: { query: "number of regions in France" } },
        ],
        tool_call_id: null,
        name: null,
        latency_ms: 1243.7,
      },
      {
        index: 3,
        role: "tool",
        content: "France had an estimated population of 68,400,000 on 1 January 2024.",
        tool_calls: [],
        tool_call_id: "call_pop_01",
        name: "search",
        latency_ms: 12.4,
      },
      {
        index: 4,
        role: "tool",
        content: "France has 18 administrative regions: 13 in metropolitan France and 5 overseas.",
        tool_calls: [],
        tool_call_id: "call_reg_02",
        name: "search",
        latency_ms: 9.8,
      },
      {
        index: 5,
        role: "assistant",
        content: null,
        tool_calls: [
          { id: "call_calc_03", name: "calculator", arguments: { expression: "68400000 / 18", precision: 2 } },
        ],
        tool_call_id: null,
        name: null,
        latency_ms: 812.2,
      },
      {
        index: 6,
        role: "tool",
        content: "3800000",
        tool_calls: [],
        tool_call_id: "call_calc_03",
        name: "calculator",
        latency_ms: 0.6,
      },
      {
        index: 7,
        role: "assistant",
        content: "About 3,800,000 people per region (68.4 million / 18 regions).",
        tool_calls: [],
        tool_call_id: null,
        name: null,
        latency_ms: 640.1,
      },
    ],
    final_answer: "About 3,800,000 people per region (68.4 million / 18 regions).",
    stop_reason: "final_answer",
    error: null,
    usage: { prompt_tokens: 2841, completion_tokens: 213, cost_usd: 0.00148 },
    latency_ms: 2731.5,
  },
  evaluation: {
    judge_model: "langchain/raven-1-trajectory",
    verdict: "pass",
    score: 0.86,
    reasoning:
      "The agent decomposed the task correctly, issued two independent searches in parallel, and used the calculator with the retrieved values. The final answer matches the computation and respects the rounding instruction. Minor inefficiency: the `precision` argument to the calculator was unnecessary.",
    criteria: [
      { name: "task_completion", score: 0.97, raw_score: 1.94, confidence: 0.95, probabilities: [0.01, 0.04, 0.95], evidence: "Final answer 3,800,000 matches 68,400,000 / 18 from the tool results." },
      { name: "tool_use", score: 0.88, raw_score: 1.76, confidence: 0.8, probabilities: [0.04, 0.16, 0.8], evidence: "Searched for both facts and used the calculator; the extra `precision` argument is not part of the tool signature." },
      { name: "efficiency", score: 0.72, raw_score: 1.44, confidence: 0.58, probabilities: [0.14, 0.28, 0.58], evidence: null },
    ],
    raw: {
      id: "eval_7f3b",
      object: "trajectory.evaluation",
      model: "raven-1-trajectory",
      output: {
        label: "PASS",
        score: 4.3,
        scale: [1, 5],
        rationale:
          "Correct decomposition, appropriate tools, answer grounded in tool output.",
        criteria: {
          helpfulness: 5,
          tool_use: 4,
          efficiency: 4,
          correctness: 5,
        },
      },
      usage: { input_tokens: 3120, output_tokens: 188 },
    },
    latency_ms: 3914.0,
  },
  error: null,
};

const FAILED_RUN: RunRecord = {
  id: FAILED_RUN_ID,
  created_at: "2026-12-19T09:15:02.004Z",
  task: "Find the square root of the year the Eiffel Tower was completed and multiply by pi.",
  agent: "react_demo",
  trajectory: {
    agent: "react_demo",
    model: "gpt-4.1-mini",
    task: "Find the square root of the year the Eiffel Tower was completed and multiply by pi.",
    steps: [
      { index: 0, role: "system", content: SYSTEM_PROMPT, tool_calls: [], tool_call_id: null, name: null, latency_ms: null },
      {
        index: 1,
        role: "user",
        content: "Find the square root of the year the Eiffel Tower was completed and multiply by pi.",
        tool_calls: [],
        tool_call_id: null,
        name: null,
        latency_ms: null,
      },
      {
        index: 2,
        role: "assistant",
        content: null,
        tool_calls: [{ id: "call_a1", name: "calculator", arguments: { expression: "sqrt(1887) * 3.14159" } }],
        tool_call_id: null,
        name: null,
        latency_ms: 990.3,
      },
      {
        index: 3,
        role: "tool",
        content: "136.4677",
        tool_calls: [],
        tool_call_id: "call_a1",
        name: "calculator",
        latency_ms: 0.4,
      },
      {
        index: 4,
        role: "assistant",
        content: "The answer is approximately 136.47.",
        tool_calls: [],
        tool_call_id: null,
        name: null,
        latency_ms: 402.9,
      },
    ],
    final_answer: "The answer is approximately 136.47.",
    stop_reason: "final_answer",
    error: null,
    usage: { prompt_tokens: 1502, completion_tokens: 77, cost_usd: 0.00071 },
    latency_ms: 1394.1,
  },
  evaluation: {
    judge_model: "langchain/raven-1-trajectory",
    verdict: "fail",
    score: 0.25,
    reasoning:
      "The agent assumed the completion year (1887) instead of searching for it; the Eiffel Tower was completed in 1889. The final answer is therefore wrong.",
    criteria: [
      { name: "task_completion", score: 0.08, raw_score: 0.16, confidence: 0.86, probabilities: [0.86, 0.12, 0.02], evidence: "Used 1887 instead of 1889." },
      { name: "tool_use", score: 0.3, raw_score: 0.6, confidence: 0.5, probabilities: [0.5, 0.4, 0.1], evidence: "Guessed a fact instead of calling search." },
    ],
    raw: { output: { label: "FAIL", score: 2, scale: [1, 5] } },
    latency_ms: 2210.7,
  },
  error: null,
};

const ERROR_RUN: RunRecord = {
  id: ERROR_RUN_ID,
  created_at: "2026-12-18T22:01:44.300Z",
  task: "Summarise the latest news about quantum computing.",
  agent: "plan_and_execute",
  trajectory: null,
  evaluation: null,
  error: "Agent failed: upstream LLM returned 503 Service Unavailable after 3 retries.",
};

export const MOCK_RUNS: RunRecord[] = [MOCK_RUN, FAILED_RUN, ERROR_RUN];

export function toSummary(r: RunRecord): RunSummary {
  return {
    id: r.id,
    created_at: r.created_at,
    task: r.task,
    agent: r.agent,
    model: r.trajectory?.model ?? null,
    verdict: r.evaluation?.verdict ?? null,
    score: r.evaluation?.score ?? null,
    n_steps: r.trajectory?.steps.length ?? 0,
    latency_ms: r.trajectory?.latency_ms ?? null,
    error: r.error,
  };
}

export const MOCK_SUMMARIES: RunSummary[] = MOCK_RUNS.map(toSummary);
