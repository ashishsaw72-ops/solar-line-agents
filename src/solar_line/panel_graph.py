"""LangGraph, level 1: one panel's trip down the line.

Every station is a node. Each reports to the supervisor node, whose conditional edge picks
what happens next. The state is the panel's passport, saved after every step.
"""

import operator
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, interrupt

from solar_line.advisor import Advisor
from solar_line.config import Line, Station
from solar_line.inspector import inspect
from solar_line.machines import Machines
from solar_line.supervisor import route_panel


class PanelState(TypedDict, total=False):
    panel: int
    repairs: dict[str, int]  # machines repaired so far, and at which panel
    station: str  # where the panel is now
    findings: list[dict]  # from the latest station only
    history: Annotated[list[dict], operator.add]  # every finding, kept for traceability
    visits: Annotated[list[str], operator.add]
    reworks: int
    decision: str
    advice: str
    grade: Literal["A", "B"]
    status: Literal["running", "shipped", "scrapped"]


def build_panel_graph(line: Line, machines: Machines, advisor: Advisor, checkpointer=None):
    stations = {s.id: s for s in line.stations}
    graph = StateGraph(PanelState)

    def make_station_agent(station: Station):
        def agent(state: PanelState) -> dict:
            attempt = state.get("visits", []).count(station.id) + 1
            readings = machines.read(state["panel"], station, attempt, state.get("repairs", {}))
            findings = inspect(station, readings)
            return {
                "station": station.id,
                "findings": findings,
                "history": findings,
                "visits": [station.id],
            }

        return agent

    def supervisor(state: PanelState) -> dict:
        findings = state["findings"]
        decision = route_panel(
            findings, stations[state["station"]].gate, state.get("reworks", 0), line.max_reworks
        )
        update = {"decision": decision}
        if decision == "next" and any(f["on_fail"] == "downgrade" for f in findings):
            update["grade"] = "B"
        return update

    def advise(state: PanelState) -> dict:
        # A separate node, because LangGraph re-runs a node from its start after an interrupt.
        # Inside human_review, this paid call would happen twice.
        return {"advice": advisor.on_panel(state["panel"], state["station"], state["findings"])}

    def human_review(state: PanelState) -> dict:
        choice = interrupt(
            {
                "panel": state["panel"],
                "station": state["station"],
                "advice": state["advice"],
                "options": ["accept", "rework", "scrap"],
            }
        )
        if choice == "accept":
            return {"decision": "next", "grade": "B"}
        if choice == "rework" and state.get("reworks", 0) < line.max_reworks:
            return {"decision": "rework"}
        return {"decision": "scrap"}  # includes anything unrecognised: fail safe

    def rework(state: PanelState) -> dict:
        return {"reworks": state.get("reworks", 0) + 1}

    def go(state: PanelState) -> str:
        if state["decision"] == "next":
            return line.after(state["station"]) or "ship"
        return "advise" if state["decision"] == "review" else state["decision"]

    for station in line.stations:
        # Sensors and networks glitch, so retry a dropped connection before giving up.
        graph.add_node(
            station.id,
            make_station_agent(station),
            retry_policy=RetryPolicy(max_attempts=3, retry_on=(ConnectionError, TimeoutError)),
        )
        graph.add_edge(station.id, "supervisor")

    graph.add_node("supervisor", supervisor)
    graph.add_node("advise", advise)
    graph.add_node("human_review", human_review)
    graph.add_node("rework", rework)
    graph.add_node("ship", lambda state: {"status": "shipped", "grade": state.get("grade", "A")})
    graph.add_node("scrap", lambda state: {"status": "scrapped"})

    graph.add_edge(START, line.stations[0].id)
    graph.add_conditional_edges("supervisor", go, [*stations, "rework", "advise", "scrap", "ship"])
    graph.add_edge("advise", "human_review")
    graph.add_conditional_edges("human_review", go, [*stations, "rework", "scrap", "ship"])
    graph.add_conditional_edges(
        "rework",
        lambda state: stations[state["station"]].return_to,
        sorted({s.return_to for s in line.stations}),
    )
    graph.add_edge("ship", END)
    graph.add_edge("scrap", END)
    return graph.compile(checkpointer=checkpointer)
