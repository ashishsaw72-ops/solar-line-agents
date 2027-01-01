"""solar-line run | review | draw"""

import argparse
import sqlite3
from collections import Counter
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from solar_line.advisor import ClaudeAdvisor, RuleAdvisor
from solar_line.config import load_line
from solar_line.line_graph import STEP_LIMIT, build_line_graph, panel_config, was_cut_off
from solar_line.machines import SimulatedMachines
from solar_line.panel_graph import build_panel_graph


def build_advisor(use_claude: bool):
    if not use_claude:
        return RuleAdvisor()
    import anthropic

    return ClaudeAdvisor(anthropic.Anthropic())


def report(state: dict) -> None:
    results = state["results"]
    statuses = Counter(r["status"] for r in results)
    grades = Counter(r["grade"] for r in results if r["status"] == "shipped")
    first_pass = sum(
        r["status"] == "shipped" and r["grade"] == "A" and r["reworks"] == 0 for r in results
    )
    print(f"\n{len(results)} panels")
    print(f"  shipped   {statuses['shipped']} (grade A {grades['A']}, grade B {grades['B']})")
    print(f"  on hold   {statuses['on_hold']}")
    print(f"  scrapped  {statuses['scrapped']}")
    print(f"  right first time {first_pass / len(results):.0%}")
    defects = Counter(f["defect"] for r in results for f in r["findings"])
    print("\nTop defects and borderline readings")
    for defect, count in defects.most_common(6):
        print(f"  {count:3} {defect}")
    for stop in state.get("stops", []):
        print(f"\nLine stopped after panel {stop['panel']} to repair {stop['station']}")


def run(args, panel_graph, advisor, saver) -> None:
    graph = build_line_graph(panel_graph, advisor, args.run, saver)
    config = {"configurable": {"thread_id": args.run}, "recursion_limit": STEP_LIMIT}
    saved = graph.get_state(config)
    if saved.values and not saved.tasks:
        raise SystemExit(f"Run '{args.run}' has finished. Pick a new --run name.")

    # An unfinished run carries on from its last saved step.
    stream_input = None if saved.values else {"total": args.panels}
    while True:
        graph.invoke(stream_input, config)
        waiting = graph.get_state(config).interrupts
        if not waiting:
            break
        stop = waiting[0].value
        print(f"LINE STOPPED after panel {stop['stopped_at_panel']}: {stop['diagnosis']}")
        note = "auto" if args.auto_repair else input("Repair it, type a note, press Enter: ")
        stream_input = Command(resume=note or "repaired")
    report(graph.get_state(config).values)


def review(args, panel_graph, advisor, saver) -> None:
    line = build_line_graph(panel_graph, advisor, args.run, saver)
    state = line.get_state({"configurable": {"thread_id": args.run}}).values
    held = [r["panel"] for r in state.get("results", []) if r["status"] == "on_hold"]
    if args.panel and args.panel not in held:
        raise SystemExit(f"Panel {args.panel} was never held for review in run '{args.run}'.")
    if args.panel and not args.decision:
        raise SystemExit("Add a decision: accept, rework or scrap.")

    for panel in [args.panel] if args.panel else held:
        config = panel_config(args.run, panel)
        saved = panel_graph.get_state(config)
        if was_cut_off(saved):
            # Finish what was under way. Any new question needs its own decision.
            print(f"Panel {panel} was cut off earlier. Carrying on from its last saved step.")
            panel_graph.invoke(None, config)
        elif saved.interrupts and args.panel:
            panel_graph.invoke(Command(resume=args.decision), config)
        waiting = panel_graph.get_state(config).interrupts
        if waiting:
            ask = waiting[0].value
            print(f"Panel {panel} waiting at {ask['station']}. {ask['advice']}")
        else:
            final = panel_graph.get_state(config).values
            print(f"Panel {panel}: {final['status']}, grade {final.get('grade', '-')}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="solar-line")
    parser.add_argument("--config", type=Path, default=Path("config/line.yaml"))
    parser.add_argument("--db", default="line.sqlite")
    parser.add_argument("--run", default="shift-1", help="name of this production run")
    parser.add_argument("--claude", action="store_true", help="use Claude for advice")
    parser.add_argument("--seed", type=int, default=4)
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="simulate a shift")
    run_parser.add_argument("--panels", type=int, default=100)
    run_parser.add_argument("--auto-repair", action="store_true")
    review_parser = commands.add_parser("review", help="list or decide held panels")
    review_parser.add_argument("panel", type=int, nargs="?")
    review_parser.add_argument("decision", choices=["accept", "rework", "scrap"], nargs="?")
    commands.add_parser("draw", help="print the panel graph as Mermaid")
    args = parser.parse_args()

    line, advisor = load_line(args.config), build_advisor(args.claude)
    connection = sqlite3.connect(args.db, check_same_thread=False)
    try:
        saver = SqliteSaver(connection)
        panel_graph = build_panel_graph(line, SimulatedMachines(seed=args.seed), advisor, saver)
        if args.command == "draw":
            print(panel_graph.get_graph().draw_mermaid())
        else:
            {"run": run, "review": review}[args.command](args, panel_graph, advisor, saver)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
