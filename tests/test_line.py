from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from solar_line.advisor import RuleAdvisor
from solar_line.config import load_line
from solar_line.line_graph import build_line_graph, panel_config
from solar_line.machines import SimulatedMachines
from solar_line.panel_graph import build_panel_graph
from solar_line.supervisor import find_bad_machine, route_panel

LINE = load_line(Path(__file__).parents[1] / "config" / "line.yaml")
IDS = [s.id for s in LINE.stations]


class Scripted:
    """Perfect readings, except where a test says otherwise: {(station, metric): [values]}."""

    def __init__(self, bad=None):
        self.bad = bad or {}

    def read(self, panel, station, attempt, repairs):
        out = {}
        for check in station.checks:
            values = self.bad.get((station.id, check.metric), [])
            out[check.metric] = values[attempt - 1] if attempt <= len(values) else check.typical[0]
        return out


def run_panel(bad=None):
    graph = build_panel_graph(LINE, Scripted(bad), RuleAdvisor(), InMemorySaver())
    config = panel_config("t", 1)
    graph.invoke({"panel": 1, "status": "running"}, config)
    return graph, config


def test_clean_panel_visits_all_17_stations_in_order():
    graph, config = run_panel()
    state = graph.get_state(config).values
    assert len(IDS) == 17
    assert state["visits"] == IDS
    assert (state["status"], state["grade"], state["history"]) == ("shipped", "A", [])


def test_microcracks_go_to_rework_then_rejoin_at_string_layup():
    graph, config = run_panel({("pre_lam_el", "cracked_cells"): [5]})
    state = graph.get_state(config).values
    assert state["status"] == "shipped"
    assert state["reworks"] == 1
    first = state["visits"].index("pre_lam_el")
    assert state["visits"][first + 1] == "string_layup"


def test_rework_stops_at_the_limit():
    graph, config = run_panel({("pre_lam_el", "cracked_cells"): [5, 5, 5, 5]})
    state = graph.get_state(config).values
    assert (state["status"], state["reworks"]) == ("scrapped", LINE.max_reworks)


def test_delamination_is_scrapped_on_the_spot():
    graph, config = run_panel({("trim_visual", "delaminated_area"): [50]})
    state = graph.get_state(config).values
    assert state["status"] == "scrapped"
    assert state["visits"][-1] == "trim_visual"


def test_low_power_is_downgraded_not_scrapped():
    graph, config = run_panel({("iv_flash", "power_vs_label"): [96]})
    state = graph.get_state(config).values
    assert (state["status"], state["grade"]) == ("shipped", "B")


@pytest.mark.parametrize(
    ("choice", "status", "grade"),
    [("accept", "shipped", "B"), ("rework", "shipped", "A"), ("nonsense", "scrapped", None)],
)
def test_borderline_panel_waits_for_a_person(choice, status, grade):
    graph, config = run_panel({("pre_lam_el", "cracked_cells"): [2]})
    paused = graph.get_state(config)
    assert paused.interrupts[0].value["station"] == "pre_lam_el"
    graph.invoke(Command(resume=choice), config)
    state = graph.get_state(config).values
    assert (state["status"], state.get("grade")) == (status, grade)


def test_missing_reading_is_an_error_not_a_pass():
    class Silent:
        def read(self, *args):
            return {}

    graph = build_panel_graph(LINE, Silent(), RuleAdvisor())
    with pytest.raises(ValueError, match="no reading"):
        graph.invoke({"panel": 1, "status": "running"})


def test_dropped_connection_is_retried():
    class Flaky(Scripted):
        calls = 0

        def read(self, *args):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise ConnectionError
            return super().read(*args)

    graph = build_panel_graph(LINE, Flaky(), RuleAdvisor())
    result = graph.invoke({"panel": 1, "status": "running"}, {"recursion_limit": 100})
    assert result["status"] == "shipped"


def test_scrap_beats_rework_when_both_apply():
    findings = [{"grade": "fail", "on_fail": "rework"}, {"grade": "fail", "on_fail": "scrap"}]
    assert route_panel(findings, gate=False, reworks=0, max_reworks=2) == "scrap"


def test_repairs_clear_old_evidence():
    results = [{"panel": p, "findings": [{"caused_by": "stringing"}]} for p in range(1, 5)]
    assert find_bad_machine(results, {}) == "stringing"
    assert find_bad_machine(results, {"stringing": 4}) is None


def test_line_stops_for_a_drifting_machine_and_held_panels_do_not_block_it():
    saver = InMemorySaver()
    machines = SimulatedMachines(seed=4)
    panels = build_panel_graph(LINE, machines, RuleAdvisor(), saver)
    line = build_line_graph(panels, RuleAdvisor(), "t", saver)
    config = {"configurable": {"thread_id": "t"}, "recursion_limit": 1000}
    line.invoke({"total": 100}, config)
    stop = line.get_state(config).interrupts[0].value
    assert stop["station"] == "stringing"
    line.invoke(Command(resume="replaced solder head"), config)
    state = line.get_state(config).values
    assert len(state["results"]) == 100
    assert [s["station"] for s in state["stops"]] == ["stringing"]
    assert any(r["status"] == "on_hold" for r in state["results"])
