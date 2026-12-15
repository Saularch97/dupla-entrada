"""Tests for the F0-03 LangGraph warm-up (one test group per experiment)."""

import pytest
from langgraph.errors import InvalidUpdateError
from warmup_langgraph import (
    build_branch_graph,
    build_conflict_graph,
    build_reducer_graph,
)


@pytest.mark.parametrize(
    ("text", "kind", "result"),
    [
        ("lucro de 2024", "number", "way number"),
        ("qual o lucro", "text", "way text"),
    ],
)
def test_branch_graph_runs_only_the_matching_branch(text, kind, result):
    """The router picks ONE branch, so there is no write conflict on `result`."""
    final_state = build_branch_graph().invoke({"text": text})

    assert final_state["kind"] == kind
    assert final_state["result"] == result
    assert final_state["answer"] == result


def test_conflict_graph_without_reducer_raises():
    """Experiment 1: two parallel nodes write `node_result`, a plain key."""
    with pytest.raises(InvalidUpdateError, match="node_result"):
        build_conflict_graph().invoke({"text": "qual o lucro"})


def test_reducer_graph_keeps_both_parallel_writes():
    """Experiment 2: the reducer concatenates the writes instead of failing."""
    final_state = build_reducer_graph().invoke({"text": "qual o lucro"})

    # Compare as a set: the test must not depend on the order of parallel nodes.
    assert set(final_state["node_result"]) == {"is a text", "is a number"}
    assert len(final_state["node_result"]) == 2
    assert isinstance(final_state["final_result"], str)


def test_diagram_shows_fan_out_and_fan_in():
    """Experiment 3: the Mermaid text has both branches and the join."""
    diagram = build_reducer_graph().get_graph().draw_mermaid()

    assert "__start__ --> text_node;" in diagram
    assert "__start__ --> number_node;" in diagram
    assert "text_node --> join;" in diagram
    assert "number_node --> join;" in diagram
