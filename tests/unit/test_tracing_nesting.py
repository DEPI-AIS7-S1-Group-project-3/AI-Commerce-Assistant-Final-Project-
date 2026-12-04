"""Parallel tasks of one chat turn must nest under the turn's trace span.

The router runs the parts of a compound message as parallel LangGraph ``Send`` tasks. If their
spans did not inherit the turn's span, Langfuse would show them as separate traces. This uses the
real Langfuse client with an in-memory exporter, so nothing is sent over the network.
"""

import operator
from typing import Annotated, TypedDict

from langfuse import Langfuse
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


class _State(TypedDict):
    items: Annotated[list[int], operator.add]


def test_parallel_tasks_nest_under_the_turn():
    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key="pk-test",
        secret_key="sk-test",
        host="http://127.0.0.1:9",  # unused: the spans go to the in-memory exporter
        tracer_provider=TracerProvider(),
        span_exporter=exporter,
    )

    def start(state: _State) -> _State:
        return {"items": []}

    def fan_out(state: _State):
        return [Send("task", {"id": i}) for i in (0, 1)]

    def task(state: dict) -> _State:
        with client.start_as_current_observation(name=f"task-{state['id']}", as_type="span"):
            with client.start_as_current_observation(
                name=f"model_call-{state['id']}", as_type="generation"
            ):
                pass
        return {"items": [state["id"]]}

    graph = StateGraph(_State)
    graph.add_node("start", start)
    graph.add_node("task", task)
    graph.add_edge(START, "start")
    graph.add_conditional_edges("start", fan_out, ["task"])
    graph.add_edge("task", END)
    app = graph.compile()

    try:
        with client.start_as_current_observation(name="assistant_turn", as_type="span"):
            app.invoke({"items": []})
        client.flush()
        spans = {s.name: s for s in exporter.get_finished_spans()}
    finally:
        client.shutdown()

    turn = spans["assistant_turn"]
    for i in (0, 1):
        task_span = spans[f"task-{i}"]
        model_span = spans[f"model_call-{i}"]
        assert task_span.parent is not None
        assert task_span.parent.span_id == turn.context.span_id
        assert model_span.parent is not None
        assert model_span.parent.span_id == task_span.context.span_id
        assert task_span.context.trace_id == turn.context.trace_id
