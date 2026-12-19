from datetime import UTC, datetime

import pytest

from trajectory_eval.tools import calculator, default_registry, search_docs


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("1 + 2 * 3", "7"),
        ("20 * 4 * 12 * 0.8", "768"),
        ("(2 + 3) ** 2", "25"),
        ("-7 // 2", "-4"),
        ("10 / 4", "2.5"),
        ("sqrt(16) + abs(-1)", "5"),
        ("round(pi, 2)", "3.14"),
        ("1 / 3", "0.3333333333"),
    ],
)
def test_calculator(expr: str, expected: str) -> None:
    assert calculator(expr) == expected


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('ls')",
        "open('x')",
        "a + 1",
        "2 ** 10000",
        "1 / 0",
        "'a' * 3",
        "True + 1",
        "Team plan price",
    ],
)
def test_calculator_rejects_unsafe_or_invalid(expr: str) -> None:
    with pytest.raises(ValueError):
        calculator(expr)


def test_search_docs_ranks_relevant_doc_first() -> None:
    out = search_docs("refund annual plan", k=1)
    assert out.startswith("[refund-policy]")


def test_search_docs_no_results() -> None:
    assert search_docs("kubernetes").startswith("No results")
    assert search_docs("the of a").startswith("No results")


def test_registry_schemas_and_calls() -> None:
    reg = default_registry(clock=lambda: datetime(2026, 1, 5, tzinfo=UTC))
    names = {s["function"]["name"] for s in reg.schemas()}
    assert names == {"calculator", "search_docs", "get_current_date"}
    for s in reg.schemas():
        assert s["type"] == "function"
        assert s["function"]["parameters"]["type"] == "object"
    assert reg.call("get_current_date", {}) == "2026-01-05 (Monday)"
    assert reg.call("calculator", {"expression": "6*7"}) == "42"


def test_registry_never_raises() -> None:
    reg = default_registry()
    assert reg.call("nope", {}).startswith("Error: unknown tool")
    assert reg.call("calculator", {}).startswith("Error: invalid arguments")
    assert reg.call("calculator", {"expression": "1/0"}) == "Error: division by zero"
