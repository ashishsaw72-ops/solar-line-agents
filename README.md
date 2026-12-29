# Solar line agents

A simulated solar module line with 17 stations. Each station is an agent that inspects the panel, and two supervisors orchestrate them with LangGraph.

The readings, limits and defect rates are **made up for the simulation**. The stations and defects are ones used in real module factories.

## Run it

Python 3.11+. No API key needed.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q

solar-line run                 # 100 panels; stops when a machine drifts and waits for you
solar-line review              # list panels held for a person
solar-line review 25 accept    # decide one: accept, rework or scrap
```

Every step is saved in `line.sqlite`, so you can close the terminal while the line is stopped and run `solar-line run` again to carry on. Use `--run shift-2` before the command to start a new shift, and `--claude` for advice written by Claude (needs `ANTHROPIC_API_KEY`).

## Who does what

| Part | Job | Language model? |
|---|---|---|
| 17 station agents | Read the machine, compare with limits, report defects | No |
| Panel supervisor | After each station: next, rework, human review or scrap | No |
| Line supervisor | After each panel: is one machine behind too many defects? | No |
| Advisor | Explain borderline panels and line stops to people | Optional |
| People | Decide borderline panels, repair machines | |

Pass or fail is plain code on purpose. It is fast, repeatable and easy to audit, and a model can't talk its way past a safety limit.

## Layout

```text
solar-line-agents/
├── config/line.yaml       stations, limits, defects, routing
├── src/solar_line/
│   ├── panel_graph.py     LangGraph level 1: one panel, 17 stations
│   ├── line_graph.py      LangGraph level 2: the whole line
│   ├── inspector.py       the station agent's check
│   ├── supervisor.py      both supervisors' rules
│   ├── advisor.py         Claude, or plain rules offline
│   ├── machines.py        simulated sensors: replace with yours
│   ├── config.py          loads and checks line.yaml
│   └── cli.py             run, review, draw
├── docs/panel_graph.mmd   the graph, exported from the code
└── tests/
```

## How LangGraph is used

- **Nodes:** every station, the supervisor, rework, human review, ship and scrap.
- **Shared state:** the panel's record, with every defect and station visited.
- **Conditional edges:** the supervisor's decision picks the next node.
- **Checkpoints:** state is saved after every step, one thread per panel.
- **Interrupts:** human review and maintenance pause until a person answers.
- **Retries:** a dropped machine connection is tried three times.

A held panel pauses only itself. The rest of the line keeps moving.

## Making it real

1. **Limits:** replace the numbers in `line.yaml` with your quality plan.
2. **Machines:** write a class with the same `read` method as `SimulatedMachines`, backed by OPC UA, your MES or the EL tester.
3. **Images:** for EL and visual stations, run a trained vision model that returns counts such as `cracked_cells`. The rest stays the same.
4. **Throughput:** the simulation finishes one panel before starting the next. On a real line, start one panel graph per barcode scan and run them side by side.
5. **Storage:** move from SQLite to the Postgres checkpointer once there is more than one worker.
6. **Safety:** let the agents recommend and record. Leave emergency stops and interlocks to the PLC.
