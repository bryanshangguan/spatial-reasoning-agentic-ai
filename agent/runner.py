"""
agent/runner.py — scenario execution.

actions_from_scenario(scenario) builds the ordered action list from a scenario
JSON dict (inlined mocked plan: floor → conveyors → part → connect chain →
optional group ops → optional compound ops → optional perturbations).

run_structured(scenario_path) drives the ToolRegistry with validate+repair
after every action and returns a RunResult.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from agent.scene.graph import SceneGraph
from agent.tools import ToolRegistry, ToolResult


@dataclass
class RunResult:
    steps_executed:  int
    issues_found:    int
    issues_repaired: int
    final_valid:     bool
    history:         list[dict] = field(default_factory=list)


def actions_from_scenario(scenario: dict) -> list[dict]:
    """Return an ordered list of {tool, args} dicts from a scenario dict."""
    actions: list[dict] = []
    floor = scenario.get("floor", {})
    actions.append({"tool": "create_floor", "args": {
        "id": "floor",
        "width": float(floor.get("width", 10.0)),
        "depth": float(floor.get("depth", 10.0)),
    }})

    convs = sorted(scenario.get("conveyors", []), key=lambda c: (c.get("z", 0), c.get("x", 0)))
    for c in convs:
        height = float(c.get("height", 0.2))
        actions.append({"tool": "create_conveyor", "args": {
            "id":     c["id"],
            "length": float(c.get("length", 2.0)),
            "width":  float(c.get("width",  0.5)),
            "height": height,
            "x":      float(c.get("x",      0.0)),
            "y":      height / 2.0,
            "z":      float(c.get("z",      0.0)),
            "yaw":    float(c.get("yaw",    0.0)),
        }})

    part_cfg = scenario.get("part", {})
    if part_cfg:
        first = convs[0] if convs else {}
        size  = float(part_cfg.get("size", 0.15))
        actions.append({"tool": "create_part", "args": {
            "id":   part_cfg.get("id", "part_0"),
            "size": size,
            "x":    float(first.get("x", 0.0)),
            "y":    float(first.get("height", 0.2)) / 2.0 + float(first.get("height", 0.2)) / 2.0 + size / 2.0,
            "z":    float(first.get("z", 0.0)),
        }})

    for i in range(len(convs) - 1):
        actions.append({"tool": "connect_conveyors", "args": {
            "a_id": convs[i]["id"],
            "b_id": convs[i + 1]["id"],
        }})

    for i, members in enumerate(scenario.get("groups", [])):
        actions.append({"tool": "group_objects", "args": {
            "group_id": f"group_{i}",
            "members":  members,
        }})

    for op in scenario.get("compound_ops", []):
        actions.append({"tool": op["tool"], "args": op["args"]})

    for perturb in scenario.get("perturbations", []):
        actions.append({"tool": perturb["tool"], "args": perturb["args"]})

    return actions


def run_structured(scenario_path: Path) -> RunResult:
    """Execute a scenario with full validate+repair on every step."""
    scenario = json.loads(scenario_path.read_text())
    graph    = SceneGraph()
    registry = ToolRegistry(graph)
    history: list[dict] = []
    issues_found    = 0
    issues_repaired = 0

    for action in actions_from_scenario(scenario):
        try:
            result: ToolResult = registry.call(action["tool"], action["args"])
        except (KeyError, ValueError) as exc:
            history.append({"tool": action["tool"], "args": action["args"],
                            "result": {}, "issues": [str(exc)], "repairs": []})
            continue

        history.append({
            "tool":    action["tool"],
            "args":    action["args"],
            "result":  result.result,
            "issues":  result.issues,
            "repairs": result.repairs,
        })
        issues_found    += len(result.issues)
        issues_repaired += len(result.repairs)

    from agent.validation.checks import check_all
    final_valid = len(check_all(graph)) == 0

    return RunResult(
        steps_executed=len(history),
        issues_found=issues_found,
        issues_repaired=issues_repaired,
        final_valid=final_valid,
        history=history,
    )
