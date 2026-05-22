# Spatial Reasoning Agentic AI - 3D Scene Assembly POC

A 24-hour proof-of-concept that makes AI agents more reliable at assembling
industrial 3D conveyor-line scenes.

## Quick start

```bash
# 1. Install (only pytest required)
pip install -r requirements.txt

# 2. Run the baseline vs structured comparison (default: three_conveyors_line)
python -m experiments.compare --runs 5

# 3. Run against the error-injection recovery scenario
python -m experiments.compare --scenario scenarios/misaligned_recovery.json --runs 5

# 4. Run unit tests
pytest tests/ -v
```

### Example output

```
Results (N=5 runs)
+------------------------+------------+--------------+---------+----------------------------------+
| Approach               | Avg Issues | Avg Repaired | Valid % | Notes                            |
+------------------------+------------+--------------+---------+----------------------------------+
| Naive (control)        | 2.6        | 0            | 0%      | absolute-position, no repair     |
| Structured (treatment) | 2.0        | 2.0          | 100%    | anchor-first + validate + repair |
+------------------------+------------+--------------+---------+----------------------------------+
```

---

## Problem decomposition

> "Why do agents struggle with 3D manipulation?"

The brief identifies four failure modes. Each maps to a specific code location:

| Failure mode                                      | Root cause                                                                        | Code location                                                                                             |
| ------------------------------------------------- | --------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| **X/Y/Z misalignment and gaps**                   | Agent guesses absolute positions; floating-point errors accumulate across a chain | `agent/tools.py` `connect_conveyors()` - eliminates by doing anchor math instead of guessing              |
| **Rotation / orientation drift**                  | Agent outputs ~0 but not exactly 0; small drift propagates                        | `agent/validation/checks.py` `check_rotation()` + `agent/validation/repair.py` `_repair_axis_align()`     |
| **Compound object mistreatment**                  | Agent addresses the visually obvious child instead of the group root              | `agent/validation/checks.py` `check_group_integrity()` + `agent/validation/repair.py` `_repair_regroup()` |
| **Error accumulation (no per-action validation)** | Sequential tool calls build on top of uncorrected errors                          | `agent/tools.py` `ToolRegistry.call()` - validates and repairs after every single call                    |

---

## Architecture

```
Scenario JSON
      │
      ▼
  agent/runner.py - actions_from_scenario()
  (inline mocked plan: floor → conveyors → part → connect chain → groups → perturbations)
      │
      ▼
  ToolRegistry.call()        ← every action goes through here
      │
      ├── Domain Tools (agent/tools.py)
      │     create_floor, create_conveyor, create_part
      │     move_to, rotate_to, resize
      │     connect_conveyors  ← anchor-first alignment (headline)
      │     group_objects, move_group, rotate_group, resize_group
      │
      ├── SceneGraph (agent/scene/)
      │     in-process Python world model; no external dependency
      │
      ├── Validation (agent/validation/checks.py)
      │     check_alignment, check_rotation, check_height, check_group_integrity
      │
      └── Repair (agent/validation/repair.py)
            snap_to_anchor, axis_align, raise_to_floor, regroup
```

**Extension points (not implemented in this POC):**

- `unity/MCPBridge.cs.template` - documented wire protocol for a Unity TCP bridge
- LLM backend - swap `actions_from_scenario()` in `runner.py` for an LLM call using
  the same `ToolRegistry` interface; validation/repair is backend-agnostic

### Key design choices

#### 1. Anchor-first `connect_conveyors`

```python
# agent/tools.py
# Places conveyor B so its InputAnchor coincides with A's OutputAnchor.
# Gap = 0 by default; never guesses absolute Z position.
connect_conveyors({"a_id": "conveyor_a", "b_id": "conveyor_b"}, graph)
```

This is the single most important change vs. a naive agent. Instead of
`place conveyor_b at z=4.2`, the agent calls
`connect_conveyors(conveyor_a, conveyor_b)` which computes the exact
position mathematically. Gaps become zero by construction.

#### 2. Validate + repair on every tool call

```python
# agent/tools.py  ToolRegistry.call()
raw_result = _TOOLS[tool](args, self._graph)   # execute
issues     = check_all(self._graph)            # validate
repairs    = repair_all(issues, self._graph)   # repair small errors
return ToolResult(..., issues, repairs)
```

Errors are caught at the point of creation, not at the end of 30 sequential
calls where the accumulated context makes them impossible to trace.

#### 3. Scene graph

```python
# agent/scene/graph.py  SceneGraph
# Tracks: position, rotation, scale, anchor world positions,
#         parent-child parenting, last transform op per object.
```

Gives the agent a queryable world model independent of any 3D engine.
Runs entirely in Python for fast iteration and CI.

---

## Repository layout

```
spatial-reasoning-agentic-ai/
├── agent/
│   ├── runner.py              scenario execution (actions_from_scenario + run_structured)
│   ├── tools.py               all domain tools + ToolRegistry in one file (~360 LOC)
│   ├── scene/
│   │   ├── primitives.py      Vec3, BBox, AnchorPt, SceneObject, Pose (@dataclass)
│   │   ├── graph.py           SceneGraph
│   │   └── serialization.py   make_conveyor / make_floor factories
│   └── validation/
│       ├── rules.py           tolerance constants
│       ├── checks.py          check_alignment / check_rotation / check_height / check_group_integrity
│       └── repair.py          snap_to_anchor / axis_align / raise_to_floor / regroup
├── unity/
│   └── MCPBridge.cs.template  documented wire protocol (extension point, not running code)
├── scenarios/
│   ├── three_conveyors_line.json   Floor + 3 conveyors + cube part
│   └── misaligned_recovery.json    Injected errors → repair loop
├── experiments/
│   └── compare.py             naive baseline vs structured A/B comparison
├── tests/
│   ├── test_connect.py        scene graph CRUD + anchor math correctness
│   └── test_validate_repair.py all four checks + all four repair strategies
├── requirements.txt           only: pytest
└── pyproject.toml
```

---

## Failure mode → code tracing

### "Gaps / overlaps between connected conveyors"

1. **Detection** - `agent/validation/checks.py:check_alignment()` compares
   `SceneGraph.anchor_gap(a, b)` against `rules.MAX_ANCHOR_GAP` (2 cm).
2. **Repair** - `agent/validation/repair.py:snap_to_anchor()` calls
   `connect_conveyors()` to mathematically close the gap.
3. **Prevention** - `agent/tools.py:connect_conveyors()` places
   conveyor B by computing `B.position = A.OutputAnchor − B.input_offset`.

### "Incorrect yaw / rotation drift"

1. **Detection** - `checks.py:check_rotation()` flags deviations > 0.5°
   pitch/roll and > 1° yaw from the chain reference.
2. **Repair** - `repair.py:_repair_axis_align()` snaps yaw to nearest 90°,
   zeroes pitch and roll.

### "Compound object mistreatment"

1. **Detection** - `checks.py:check_group_integrity()` inspects
   `graph.last_transform_op(child_id)` for children of group roots.
2. **Repair** - `repair.py:_repair_regroup()` clears the mis-applied transform
   flag; agent is guided to repeat the op on the root.
3. **Prevention** - `agent/tools.py` provides `move_group`, `rotate_group`,
   `resize_group` that only accept a `group_id` (root),
   making child-direct ops syntactically harder to produce.

### "Error accumulation"

1. **Prevention** - `agent/tools.py:ToolRegistry.call()` runs
   `check_all()` + `repair_all()` after every single tool call. Errors
   are caught at the call they originate, not 20 calls later.

---

## Future directions (toward E3D / industrial deployment)

- **Domain adapter layer**: swap the `unity/MCPBridge.cs.template` stub for E3D's API by
  implementing the same `{create_conveyor, get_scene_state, …}` JSON contract.
  The agent, validation, and repair layers are bridge-agnostic.
- **LLM backend**: replace `actions_from_scenario()` in `agent/runner.py` with an LLM
  call; the `ToolRegistry` + validate + repair pipeline is unchanged.
- **Richer anchor types**: add docking ports (height + facing direction) for
  3D mechanical connections beyond conveyor belt ends.
- **Constraint propagation**: when repairing A→B, automatically re-snap B→C
  to prevent cascade drift.
- **Physics validation**: run a simulation step after placement and check that
  parts don't fall through conveyors.

---

## Reference

Unity MCP reference project (not a dependency of this POC):
https://github.com/CoplayDev/unity-mcp
