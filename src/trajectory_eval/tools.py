"""Deterministic demo tools for the agent.

Each `Tool` pairs an OpenAI function schema with a Python callable that returns a
string. Tools are deterministic (the clock is injectable) so trajectories are
reproducible and easy to judge: given the knowledge base below, every demo task
has exactly one correct answer.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

__all__ = [
    "KNOWLEDGE_BASE",
    "Tool",
    "ToolRegistry",
    "calculator",
    "default_registry",
    "search_docs",
]


@dataclass(frozen=True)
class Tool:
    """A callable tool with its JSON-schema description."""

    name: str
    description: str
    parameters: dict[str, Any]
    func: Callable[..., str]

    def schema(self) -> dict[str, Any]:
        """OpenAI chat-completions `tools` entry."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Name -> Tool lookup. `call` never raises: errors come back as text for the LLM."""

    def __init__(self, tools: Iterable[Tool]) -> None:
        self._tools = {t.name: t for t in tools}

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    @property
    def names(self) -> list[str]:
        return sorted(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self._tools.values()]

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: unknown tool {name!r}. Available tools: {', '.join(self.names)}"
        try:
            return tool.func(**arguments)
        except TypeError as e:  # wrong / missing arguments
            return f"Error: invalid arguments for {name}: {e}"
        except Exception as e:
            return f"Error: {e}"


# --------------------------------------------------------------------------- calculator

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_FUNCS: dict[str, Callable[..., Any]] = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
}
_CONSTS: dict[str, float] = {"pi": math.pi, "e": math.e}
_MAX_EXPONENT = 100


def _eval_node(node: ast.AST) -> int | float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        if isinstance(node.value, bool):
            raise ValueError("booleans are not numbers here")
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ValueError(f"exponent too large (max {_MAX_EXPONENT})")
        result: int | float = _BIN_OPS[type(node.op)](left, right)
        return result
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        unary: int | float = _UNARY_OPS[type(node.op)](_eval_node(node.operand))
        return unary
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCS
        and not node.keywords
    ):
        called: int | float = _FUNCS[node.func.id](*(_eval_node(a) for a in node.args))
        return called
    raise ValueError(f"unsupported expression element: {ast.dump(node)[:60]}")


def calculator(expression: str) -> str:
    """Safely evaluate an arithmetic expression (no `eval`)."""
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as e:
        raise ValueError(f"could not parse expression {expression!r}") from e
    try:
        result = _eval_node(tree)
    except ZeroDivisionError as e:
        raise ValueError("division by zero") from e
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    if isinstance(result, float):
        return f"{result:.10g}"
    return str(result)


CALCULATOR = Tool(
    name="calculator",
    description=(
        "Evaluate an arithmetic expression exactly. Supports + - * / // % **, parentheses, "
        "the constants pi and e, and the functions sqrt, abs, round, min, max. "
        "Use it for any non-trivial arithmetic instead of computing in your head."
    ),
    parameters={
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "The expression, e.g. '19 * 3 * 12 * 0.8'.",
            }
        },
        "required": ["expression"],
        "additionalProperties": False,
    },
    func=calculator,
)


# --------------------------------------------------------------------------- search_docs

KNOWLEDGE_BASE: dict[str, str] = {
    "pricing-plans": (
        "Nimbus Notes pricing. Free plan: $0, 1 user, 100 notes. Pro plan: $12 per user per "
        "month. Team plan: $20 per user per month, minimum 3 users. Enterprise: custom pricing, "
        "contact sales."
    ),
    "annual-billing": (
        "Annual billing: paying yearly gives a 20% discount on the monthly price of the Pro and "
        "Team plans. The discount does not apply to add-ons."
    ),
    "storage-addon": (
        "Storage add-on: extra storage costs $5 per 100 GB per month, billed per workspace (not "
        "per user). Pro includes 10 GB per user; Team includes 50 GB per user."
    ),
    "refund-policy": (
        "Refund policy: monthly plans can be cancelled anytime with no refund for the current "
        "month. Annual plans can be refunded pro-rata within the first 30 days only."
    ),
    "support-hours": (
        "Support: Free plan gets community forum support only. Pro gets email support (response "
        "within 2 business days). Team and Enterprise get 24/7 chat support."
    ),
    "data-export": (
        "Data export: every plan can export all notes as Markdown or PDF from Settings > Export. "
        "Exports are emailed as a zip file and expire after 7 days."
    ),
}

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "get",
        "how",
        "i",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "to",
        "what",
        "when",
        "which",
        "with",
        "you",
        "your",
    ]
)


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOPWORDS}


def search_docs(query: str, k: int = 2, kb: dict[str, str] | None = None) -> str:
    """Keyword search over the knowledge base; returns the top-`k` documents."""
    docs = KNOWLEDGE_BASE if kb is None else kb
    q = _tokens(query)
    if not q:
        return "No results: empty query."
    scored = sorted(
        (
            (len(q & _tokens(doc_id.replace("-", " ") + " " + text)), doc_id)
            for doc_id, text in docs.items()
        ),
        key=lambda x: (-x[0], x[1]),
    )
    hits = [(doc_id, docs[doc_id]) for score, doc_id in scored[: max(1, int(k))] if score > 0]
    if not hits:
        return f"No results for {query!r}."
    return "\n\n".join(f"[{doc_id}] {text}" for doc_id, text in hits)


def _search_docs_tool(query: str, k: int = 2) -> str:
    return search_docs(query, k)


SEARCH_DOCS = Tool(
    name="search_docs",
    description=(
        "Search the Nimbus Notes product documentation (pricing, billing, storage, refunds, "
        "support, data export). Returns the most relevant passages with their document id."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Keywords to search for."},
            "k": {
                "type": "integer",
                "description": "Number of passages to return (default 2).",
                "minimum": 1,
                "maximum": 5,
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    func=_search_docs_tool,
)


# --------------------------------------------------------------------------- get_current_date

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def make_date_tool(clock: Clock = _utc_now) -> Tool:
    """`get_current_date` with an injectable clock (fix it in tests for determinism)."""

    def get_current_date() -> str:
        today: date = clock().date()
        return f"{today.isoformat()} ({today.strftime('%A')})"

    return Tool(
        name="get_current_date",
        description="Return today's date (UTC) in ISO format with the weekday.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        func=get_current_date,
    )


def default_registry(clock: Clock = _utc_now) -> ToolRegistry:
    """The demo toolset: calculator, search_docs, get_current_date."""
    return ToolRegistry([CALCULATOR, SEARCH_DOCS, make_date_tool(clock)])
