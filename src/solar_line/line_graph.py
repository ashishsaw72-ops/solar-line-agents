"""LangGraph, level 2: the production supervisor watching the whole line.

It runs panels, looks for a machine going bad, and stops the line until someone fixes it.
"""

import contextvars
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from solar_line.advisor import Advisor
from solar_line.supervisor import find_bad_machine

STEP_LIMIT = 100_000  # LangGraph's safety cap on steps in one run


class LineState(TypedDict, total=False):
    total: int
    results: Annotated[list[dict], operator.add]
    repairs: dict[str, int]
    stops: Annotated[list[dict], operator.add]
    suspect: str
    diagnosis: str


def panel_config(run: str, panel: int) -> dict:
    """Each panel gets its own saved thread, so any one can pause without the others."""
    return {
        "configurable": {"thread_id": f"{run}/panel-{panel:04d}"},
        "recursion_limit": STEP_LIMIT,
    }


def was_cut_off(saved) -> bool:
    """True if the program died partway, rather than finishing or pausing for a person.

    Look at `tasks`, not `next`: a step whose result was saved just before the crash is
    missing from `next`, which makes unfinished work look finished.
    """
    return bool(saved.tasks) and not saved.interrupts


def build_line_graph(panel_graph, advisor: Advisor, run: str, checkpointer=None):
    def run_panel(state: LineState) -> dict:
        panel = len(state.get("results", [])) + 1
        config = panel_config(run, panel)

        def invoke():
            saved = panel_graph.get_state(config)
            if not saved.values:
                start = {"panel": panel, "repairs": state.get("repairs", {}), "status": "running"}
                panel_graph.invoke(start, config)
            elif was_cut_off(saved):
                panel_graph.invoke(None, config)  # we crashed mid-panel: carry on from there
            return panel_graph.get_state(config).values

        # A fresh context keeps LangGraph from treating the panel as a subgraph. Otherwise one
        # panel waiting for review would pause the whole line instead of moving to a side buffer.
        final = contextvars.Context().run(invoke)
        return {
            "results": [
                {
                    "panel": panel,
                    "status": "on_hold" if final["status"] == "running" else final["status"],
                    "grade": final.get("grade"),
                    "reworks": final.get("reworks", 0),
                    "findings": final.get("history", []),
                }
            ]
        }

    def line_supervisor(state: LineState) -> dict:
        suspect = find_bad_machine(state["results"], state.get("repairs", {}))
        if not suspect:
            return {"suspect": "", "diagnosis": ""}
        evidence = [
            f for r in state["results"][-15:] for f in r["findings"] if f["caused_by"] == suspect
        ]
        return {"suspect": suspect, "diagnosis": advisor.on_machine(suspect, evidence)}

    def maintenance(state: LineState) -> dict:
        panel, station = len(state["results"]), state["suspect"]
        note = interrupt(
            {"stopped_at_panel": panel, "station": station, "diagnosis": state["diagnosis"]}
        )
        return {
            "repairs": {**state.get("repairs", {}), station: panel},
            "stops": [{"panel": panel, "station": station, "note": str(note)}],
        }

    def more_panels(state: LineState) -> str:
        return "run_panel" if len(state["results"]) < state["total"] else END

    graph = StateGraph(LineState)
    graph.add_node("run_panel", run_panel)
    graph.add_node("line_supervisor", line_supervisor)
    graph.add_node("maintenance", maintenance)
    graph.add_edge(START, "run_panel")
    graph.add_edge("run_panel", "line_supervisor")
    graph.add_conditional_edges(
        "line_supervisor",
        lambda state: "maintenance" if state["suspect"] else more_panels(state),
        ["maintenance", "run_panel", END],
    )
    graph.add_conditional_edges("maintenance", more_panels, ["run_panel", END])
    return graph.compile(checkpointer=checkpointer)
