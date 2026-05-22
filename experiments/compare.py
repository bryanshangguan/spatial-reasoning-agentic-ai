"""
Comparison experiment: naive (control) vs structured (treatment).

Naive baseline: place conveyors at absolute Z positions with a fixed
estimated gap — no anchor math, no repair.  Leaves spatial issues unfixed.

Structured treatment: anchor-first connect_conveyors + validate + repair
after every action.

Usage
-----
  python -m experiments.compare
  python -m experiments.compare --runs 5
  python -m experiments.compare --scenario scenarios/misaligned_recovery.json
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.runner import RunResult, run_structured
from agent.scene.graph import SceneGraph
from agent.scene.serialization import make_conveyor, make_floor
from agent.validation.checks import check_all


# ── Naive baseline ────────────────────────────────────────────────────────────

@dataclass
class NaiveResult:
    run_id:       int
    issues_final: list[str] = field(default_factory=list)

    @property
    def final_valid(self) -> bool:
        return len(self.issues_final) == 0


def run_naive(scenario_path: Path, run_id: int = 0) -> NaiveResult:
    """
    Naive placement: fixed stride between conveyors, yaw drift injected,
    no connect_conveyors(), no validation, no repair.
    """
    scenario = json.loads(scenario_path.read_text())
    graph    = SceneGraph()
    floor_cfg = scenario.get("floor", {})
    graph.upsert(make_floor("floor",
                            float(floor_cfg.get("width", 10)),
                            float(floor_cfg.get("depth", 10))))

    naive_gap = 0.15  # intentionally wrong to simulate LLM estimation error
    z_cursor  = 1.0
    for i, c in enumerate(scenario.get("conveyors", [])):
        length  = float(c.get("length", 2.0))
        width   = float(c.get("width",  0.5))
        height  = float(c.get("height", 0.2))
        z_guess = z_cursor + length / 2.0
        z_cursor += length + naive_gap
        yaw_error = (run_id * 1.3 + i * 0.7) % 2.0 - 1.0  # ±1° drift
        graph.upsert(make_conveyor(
            id=c["id"], x=float(c.get("x", 0.0)),
            y=height / 2.0, z=z_guess, yaw=yaw_error,
            length=length, width=width, height=height,
        ))

    issues = check_all(graph)
    return NaiveResult(run_id=run_id, issues_final=[i.description for i in issues])


# ── ASCII table helper ────────────────────────────────────────────────────────

def _table(title: str, headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    fmt = "| " + " | ".join(f"{{:<{w}}}" for w in widths) + " |"
    print(f"\n{title}")
    print(sep)
    print(fmt.format(*headers))
    print(sep)
    for row in rows:
        print(fmt.format(*row))
    print(sep)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Baseline vs structured comparison")
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/three_conveyors_line.json"))
    parser.add_argument("--runs",     type=int,  default=5)
    args = parser.parse_args()

    print(f"\nScenario: {args.scenario.name}  |  Runs: {args.runs}")

    print("Running naive baseline...")
    naive   = [run_naive(args.scenario, run_id=i) for i in range(args.runs)]

    print("Running structured agent...")
    struct  = [run_structured(args.scenario) for _ in range(args.runs)]

    def avg(vals): return f"{sum(vals)/len(vals):.1f}" if vals else "—"
    def pct(vals): return f"{100*sum(vals)//len(vals)}%" if vals else "—"

    naive_issues  = [len(r.issues_final) for r in naive]
    naive_valid   = [int(r.final_valid)  for r in naive]
    struct_issues   = [r.issues_found    for r in struct]
    struct_repaired = [r.issues_repaired for r in struct]
    struct_valid    = [int(r.final_valid) for r in struct]

    _table(
        f"Results (N={args.runs} runs)",
        ["Approach", "Avg Issues", "Avg Repaired", "Valid %", "Notes"],
        [
            ["Naive (control)",       avg(naive_issues),  "0",                  pct(naive_valid),  "absolute-position, no repair"],
            ["Structured (treatment)", avg(struct_issues), avg(struct_repaired), pct(struct_valid), "anchor-first + validate + repair"],
        ],
    )

    print("\nPer-run (structured):")
    _table(
        "",
        ["Run", "Steps", "Issues", "Repaired", "Valid"],
        [[str(i), str(r.steps_executed), str(r.issues_found),
          str(r.issues_repaired), "Y" if r.final_valid else "N"]
         for i, r in enumerate(struct)],
    )

    print("\nPer-run (naive):")
    _table(
        "",
        ["Run", "Issues", "Valid"],
        [[str(r.run_id), str(len(r.issues_final)), "Y" if r.final_valid else "N"]
         for r in naive],
    )


if __name__ == "__main__":
    main()
