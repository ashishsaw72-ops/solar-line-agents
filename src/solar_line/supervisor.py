"""The two supervisors' rules. Plain functions, so every decision can be tested and audited."""

from collections import defaultdict


def route_panel(findings: list[dict], gate: bool, reworks: int, max_reworks: int) -> str:
    """After each station: next | rework | review | scrap."""
    failed = [f for f in findings if f["grade"] == "fail"]
    if any(f["on_fail"] == "scrap" for f in failed):
        return "scrap"
    if any(f["on_fail"] == "rework" for f in failed):
        return "rework" if reworks < max_reworks else "scrap"
    if gate and findings:
        return "review"
    return "next"


def find_bad_machine(
    results: list[dict], repairs: dict[str, int], window: int = 15, threshold: int = 4
) -> str | None:
    """After each panel: is one machine behind defects on too many recent panels?

    One bad panel is a panel problem. Four in fifteen from one machine is a machine problem.
    """
    panels: dict[str, set[int]] = defaultdict(set)
    for result in results[-window:]:
        for finding in result["findings"]:
            cause = finding["caused_by"]
            if result["panel"] > repairs.get(cause, 0):  # ignore defects from before a repair
                panels[cause].add(result["panel"])
    if not panels:
        return None
    worst = max(panels, key=lambda station: len(panels[station]))
    return worst if len(panels[worst]) >= threshold else None
