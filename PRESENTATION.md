# Robust Agentic 3D Scene Assembly - Presentation Draft

---

## 1 - Title

**Robust Agentic 3D Scene Assembly**

A 24-hour proof-of-concept for reliable AI-driven industrial conveyor-line scenes

- **Context:** research challenge + industrial agentic AI role
- **Stack:** Python agent + scene graph + validation/repair + optional Unity MCP-style bridge

---

## 2 - Why This Problem Matters

**Challenge context (from 24-hour brief)**

Internal 3D simulation tools expose APIs through an **MCP-style server**. Agents can create, move, connect, resize, and configure conveyors, belts, stations, and test parts - but they still fail at basic **3D spatial reasoning**.

**My thesis:** Reliability comes from **structure** (scene graph, anchors, validation), not from hoping the LLM guesses coordinates correctly.

---

## 3 - The Scenario We Must Build

The brief requires a small industrial scene with:

| Requirement                                          | How we satisfy it                             |
| ---------------------------------------------------- | --------------------------------------------- |
| Floor / base plane                                   | `create_floor` tool + scenario JSON           |
| 2–3 conveyor-like objects                            | `create_conveyor` × N                         |
| A moving part (cube/box)                             | `create_part`                                 |
| Conveyors spatially connected so a part could travel | **`connect_conveyors`** (anchor-first)        |
| At least one compound-object operation               | `group_objects`, `move_group`, `resize_group` |

**Demo scenario:** [`scenarios/three_conveyors_line.json`](scenarios/three_conveyors_line.json)

---

## 4 - Four Failure Modes (Problem Decomposition)

These are the core failure modes from the challenge brief - each maps to explicit code.

| #   | Failure mode                     | Root cause                                                  | Our fix                                                    |
| --- | -------------------------------- | ----------------------------------------------------------- | ---------------------------------------------------------- |
| 1   | **X/Y/Z misalignment & gaps**    | LLM guesses absolute positions; errors accumulate in chains | Anchor-first `connect_conveyors`                           |
| 2   | **Rotation / orientation drift** | LLM outputs ~0° but not exactly 0°                          | `check_rotation` → `axis_align`                            |
| 3   | **Compound object mistreatment** | Agent transforms a child instead of the group root          | `check_group_integrity` → `regroup` + group-only tools     |
| 4   | **Error accumulation**           | No validation between sequential tool calls                 | `ToolRegistry.call()` validates + repairs **every** action |

> This table is the backbone of the presentation: **problem → detection → repair → prevention**.

---

## 5 - High-Level Architecture

```mermaid
flowchart TD
    ScenarioJSON[Scenario JSON] --> Runner[agent/runner.py\nactions_from_scenario]
    Runner --> Registry[ToolRegistry.call]
    Registry --> Tools[agent/tools.py\ncreate_/move_/connect_/group_]
    Tools --> Graph[SceneGraph]
    Registry --> Validate[check_all]
    Validate --> Repair[repair_all]
    Repair --> Snap[connect_conveyors\nsnap_to_anchor]
    Snap --> Graph
    Unity["unity/MCPBridge.cs.template\n(extension point - documented wire protocol)"] -.->|optional| Registry
    LLM["LLM backend\n(extension point - swap actions_from_scenario)"] -.->|optional| Registry
```

**Four layers (core):**

1. **Runner** - builds ordered action list from scenario JSON
2. **Tool registry** - single gateway; validates + repairs after every call
3. **Scene graph** - authoritative in-process world model; no 3D engine required
4. **Validation / repair** - four checks + four repair strategies

**Two extension points (not implemented in this POC):**

- **Unity bridge** - `unity/MCPBridge.cs.template` documents the line-delimited JSON
  wire protocol; the Python side would call `ToolRegistry.call()` exactly as today
- **LLM backend** - replace `actions_from_scenario()` in `runner.py` with an LLM call;
  the validation/repair pipeline is backend-agnostic and unchanged

---

## 6 - Repository Map (What Lives Where)

```
spatial-reasoning-agentic-ai/
├── agent/
│   ├── runner.py        ← scenario execution (actions_from_scenario + run_structured)
│   ├── tools.py         ← all domain tools + ToolRegistry (~360 LOC, one file)
│   ├── scene/           ← domain model (@dataclass: Vec3, anchors, SceneGraph)
│   ├── validation/      ← checks (4 failure modes) + auto-repair (4 strategies)
│   └── agent_core/      ← package stub (LLM backend is an extension point)
├── unity/
│   └── MCPBridge.cs.template  ← documented wire protocol (extension point, ~30 LOC)
├── scenarios/           ← JSON test scenarios
├── experiments/
│   └── compare.py       ← baseline vs structured A/B test (single file)
└── tests/               ← pytest (pure Python, no Unity required)
    ├── test_connect.py
    └── test_validate_repair.py
```

**Entry point:** `python -m experiments.compare --runs 5`

---

## 7 - Step 1: Scenario JSON (The Goal Specification)

Scenarios describe _what_ to build, not _how_ the agent reasons.

Example from [`scenarios/three_conveyors_line.json`](scenarios/three_conveyors_line.json):

- **Goal:** Three conveyors in a line; a box can travel A → B → C without gaps
- **Floor:** 12 m × 6 m
- **Conveyors:** Intentionally rough Z positions (3.2, 5.5) with gaps
- **Part:** Cube on `conveyor_a`
- **Optional fields:** `groups`, `compound_ops`, `perturbations` (for other scenarios)

**Key insight:** Rough placement is OK - **`connect_conveyors` corrects neighbours mathematically**.

---

## 8 - Step 2: Runner & Entry Point

**File:** [`agent/runner.py`](agent/runner.py)

```python
python -m experiments.compare --runs 5
python -m experiments.compare --scenario scenarios/misaligned_recovery.json
```

**What happens on startup:**

1. Load scenario JSON
2. `actions_from_scenario(scenario)` builds ordered action list:
    - `create_floor`
    - `create_conveyor` × N
    - `create_part`
    - `connect_conveyors` for each adjacent pair
    - Optional: `group_objects`, `compound_ops`, `perturbations`
3. `run_structured()` drives `ToolRegistry.call()` for each action
4. Validate + repair runs automatically inside every call

**Extension point:** Replace `actions_from_scenario()` with an LLM call -
`ToolRegistry` + validate + repair is unchanged. No other code modification needed.

---

## 9 - Step 3: The Execution Loop

**File:** [`agent/runner.py`](agent/runner.py)

```python
for action in actions_from_scenario(scenario):
    result = registry.call(action["tool"], action["args"])
    # result.issues  - spatial problems detected this step
    # result.repairs - repairs applied automatically
```

| Step          | Action                          | Code                                     |
| ------------- | ------------------------------- | ---------------------------------------- |
| 1. **Act**    | Execute tool against SceneGraph | `registry.call(tool, args)`              |
| 2. **Detect** | Run all four spatial checks     | `check_all(graph)` → `[Issue, ...]`      |
| 3. **Repair** | Apply targeted repair per issue | `repair_all(issues, graph)` → `[str...]` |
| 4. **Log**    | Record issues + repairs         | `ToolResult(result, issues, repairs)`    |
| 5. **Done**   | Final check after all actions   | `check_all(graph) == []` → `final_valid` |

**Important:** Validation/repair happens _inside_ `ToolRegistry.call()`, not as a
separate loop step - errors are caught at the point they originate.

---

## 10 - Step 4: Action Source (Inline Plan vs Extension Points)

**File:** [`agent/runner.py`](agent/runner.py) - `actions_from_scenario()`

### Inline mocked plan (implemented)

Deterministic action queue built directly from the scenario JSON:

1. `create_floor`
2. `create_conveyor` × N (sorted by Z)
3. `create_part`
4. `connect_conveyors` for each adjacent pair in the chain
5. Optional: `group_objects`, `compound_ops`, `perturbations`

No external API key, no network, runs in CI. Demonstrates the full structured workflow.

### Extension points (not implemented in this POC)

| Extension point  | How to add                                                                          |
| ---------------- | ----------------------------------------------------------------------------------- |
| **LLM backend**  | Replace `actions_from_scenario()` with an LLM call returning `{tool, args}` dicts   |
| **Unity bridge** | Use `unity/MCPBridge.cs.template` wire protocol; `ToolRegistry.call()` is unchanged |

**Brief explicitly permits a mocked agent if architecture and validation are clear.**
The validation/repair pipeline is backend-agnostic by construction.

---

## 11 - Step 5: 2D-First Planning (Inlined)

**Research direction from brief:** Let the agent reason in **top-down (X, Z) coordinates** first; let the engine handle height.

**Implementation in [`agent/runner.py:actions_from_scenario()`](agent/runner.py):**

- Reads conveyor X, Z, yaw from scenario JSON
- **Y is derived:** `y = height / 2` (sits on floor) - no Y guessing needed
- Sorts by Z and adjacent-pairs chain: A → B → C
- Emits `connect_conveyors(a_id, b_id)` for each consecutive pair

**Why it matters:** Halves the dimensionality of the placement problem. The agent only
reasons about X and Z; Y and fine-grained rotation are enforced by connect + repair.

**Simplification from original:** Separate `plan_2d.py` + `constraints.py` (176 LOC of
`PlacedConveyor` + `AnchorConstraintGraph`) was replaced by 12 lines of
`sorted()` + adjacent-pair iteration in `runner.py`.

---

## 12 - Step 6: Domain Primitives (The World Model)

**File:** [`agent/scene/primitives.py`](agent/scene/primitives.py)

Core types:

| Type          | Purpose                                           |
| ------------- | ------------------------------------------------- |
| `Vec3`        | Position; Unity coords (X right, Y up, Z forward) |
| `BBox`        | Axis-aligned bounding box for overlap checks      |
| `Pose`        | Position + Euler rotation (pitch, yaw, roll)      |
| `AnchorPt`    | Input/Output connector on a conveyor              |
| `SceneObject` | Floor, conveyor, part, or compound group          |
| `ObjectType`  | Enum: FLOOR, CONVEYOR, PART, COMPOUND_GROUP       |

**Anchors are the key abstraction:**

- Each conveyor has an **Input** anchor (where material enters) and **Output** anchor (where it exits)
- Alignment means: **Output(A) coincides with Input(B)** - not "place B at z=4.2"

---

## 13 - Step 7: Scene Graph (Authoritative State)

**File:** [`agent/scene/graph.py`](agent/scene/graph.py)

`SceneGraph` is the in-process world model:

- CRUD for objects (create, get, list, delete)
- Parent-child relationships for compound groups
- **Anchor world positions** recomputed after transforms
- `ordered_conveyor_chain()` - finds adjacent conveyors for validation
- `anchor_gap(a_id, b_id)` - distance between Output(A) and Input(B)
- `clone()` - deep copy for inspection without mutation

**Pure Python design:** no external engine required. The graph is the only
source of truth in this POC. With a Unity bridge (extension point), the bridge
would call the same `ToolRegistry.call()` and the graph would stay in sync.

---

## 14 - Step 8: Domain Tools (MCP-Style Actions)

**File:** [`agent/tools.py`](agent/tools.py) - all tools + ToolRegistry in one file

| Category  | Tools                                                                            |
| --------- | -------------------------------------------------------------------------------- |
| Scene     | `create_floor`, `create_conveyor`, `create_part`                                 |
| Transform | `move_to`, `rotate_to`, `resize`                                                 |
| Connect   | **`connect_conveyors`** (anchor-first; headline contribution)                    |
| Group     | `group_objects`, `ungroup_objects`, `move_group`, `rotate_group`, `resize_group` |

These are **MCP-style domain tools** - the same conceptual contract an industrial
simulation API (E3D, Unity MCP, etc.) would expose over TCP/JSON.

**Shared anchor math** (`_compute_anchors` / `_refresh_anchors`) is defined once and
used by `make_conveyor`, `connect_conveyors`, and all repair strategies - no duplication.

---

## 15 - Step 9: Anchor-First `connect_conveyors` (Headline Feature)

**File:** [`agent/tools.py`](agent/tools.py) - `connect_conveyors()`

**Algorithm:**

1. Read conveyor A's **OutputAnchor** world position
2. Read conveyor B's **InputAnchor** world position
3. Align B's **yaw** to A's yaw (same forward direction)
4. Translate B so Input(B) = Output(A) + optional gap along forward axis
5. Apply via local graph + optional Unity `move_object` / `rotate_object`

**Why this beats naive placement:**

```
Naive:   "place conveyor_b at z=4.2"     → floating-point drift, gaps
Ours:    connect_conveyors(a, b)         → gap ≈ 0 by construction
```

**Demo:** Scenario places B at z=3.2 (0.2 m gap) and C at z=5.5 (0.3 m gap) - connect closes both to flush.

---

## 16 - Step 10: Tool Registry (Anti-Error-Accumulation)

**File:** [`agent/tools.py`](agent/tools.py) - `ToolRegistry.call()`

Every tool call flows through `ToolRegistry.call()`:

```
1. Execute tool function against SceneGraph
2. issues  = check_all(graph)
3. repairs = repair_all(issues, graph)
4. Return ToolResult(result, issues, repairs)
```

**This directly addresses failure mode #4:** errors are caught at the call they originate - not 20 steps later when context is too long to debug.

---

## 17 - Step 11: Validation Checks

**Files:** [`agent/validation/rules.py`](agent/validation/rules.py), [`agent/validation/checks.py`](agent/validation/checks.py)

Four checks map 1:1 to the four failure modes in the brief:

| Check                   | Failure mode it catches                     | Tolerance |
| ----------------------- | ------------------------------------------- | --------- |
| `check_alignment`       | Anchor gap between chained conveyors        | Max 2 cm  |
| `check_rotation`        | Pitch/roll drift, yaw mismatch in chain     | 0.5° / 1° |
| `check_height`          | Conveyor top-surface mismatch / below floor | 5 mm      |
| `check_group_integrity` | Transform applied to child, not group root  | -         |

Each issue includes a **`repair_hint`** (e.g. `snap_to_anchor`, `axis_align`) for automatic routing.

Note: `check_gap_overlap` (AABB overlap) was dropped - once anchor-first `connect_conveyors`
is used, AABB overlap can only arise if `check_alignment` has already fired. One check per failure mode.

---

## 18 - Step 12: Repair Strategies

**File:** [`agent/validation/repair.py`](agent/validation/repair.py)

| Repair               | Trigger                                 | Action                                   |
| -------------------- | --------------------------------------- | ---------------------------------------- |
| **`snap_to_anchor`** | Gap/overlap between connected conveyors | Delegates to `_connect_conveyors`        |
| **`axis_align`**     | Rotation drift                          | Snap yaw to nearest 90°; zero pitch/roll |
| **`raise_to_floor`** | Conveyor below floor                    | Set `y = height/2`                       |
| **`regroup`**        | Child was transformed directly          | Clear flag; guide op to group root       |

**Philosophy:** Only auto-repair **small** errors (≤ 0.5 m gap). Large errors are flagged - likely a planning mistake, not noise.

**Live demo scenario:** [`scenarios/misaligned_recovery.json`](scenarios/misaligned_recovery.json) injects perturbations, then repair loop fixes them.

---

## 19 - Step 13: Unity MCP Bridge (Extension Point)

**Status:** Not implemented in this POC. Documented as a clear extension point.

**File:** [`unity/MCPBridge.cs.template`](unity/MCPBridge.cs.template) (~30 LOC)

```
Python Agent  ──line-delimited JSON──►  MCPBridgeServer (implement in C#)  ──►  Unity Scene
  Request:  {"id":"<uuid>","tool":"move_to","args":{"id":"conv_b","x":0,"y":0.1,"z":3.0}}
  Response: {"id":"<uuid>","ok":true,"result":{...}}
```

**What the template documents:**

- Transport: TCP loopback, default port 6400
- Request / response envelope schema
- Full list of tool names the Python agent sends
- Pointer to CoplayDev/unity-mcp for a reference C# implementation

**Why this is sufficient for the brief:**

- The brief says "you do not need access to our internal software"
- All spatial reasoning (anchor math, validate, repair) runs in Python
- Unity would receive only final `move_object` / `rotate_object` calls
- Tests and A/B experiments run without Unity today

**Reference:** [CoplayDev/unity-mcp](https://github.com/CoplayDev/unity-mcp)

---

## 20 - Step 14: Demo Scenarios

| Scenario                                                           | Purpose                                                         |
| ------------------------------------------------------------------ | --------------------------------------------------------------- |
| [`three_conveyors_line.json`](scenarios/three_conveyors_line.json) | Main demo: floor + 3 conveyors + part; rough Z → anchor connect |
| [`misaligned_recovery.json`](scenarios/misaligned_recovery.json)   | Injects gap, yaw drift, height error; repair loop fixes all     |

**three_conveyors_line** addresses failure modes 1 + 2 (gaps + rotation drift).

**misaligned_recovery** demonstrates all four failure modes in one run:
perturbations inject each error type; structured agent detects and repairs each.

**Group ops** are present in `three_conveyors_line.json` via the `groups` and
`compound_ops` fields - addresses failure mode #3 (compound mistreatment).

---

## 21 - Step 15: Experiments (Baseline vs Structured)

**File:** [`experiments/compare.py`](experiments/compare.py)

```
python -m experiments.compare --runs 5
python -m experiments.compare --scenario scenarios/misaligned_recovery.json --runs 5
```

| Approach                   | Anchor math?              | Per-action repair?   | Typical result             |
| -------------------------- | ------------------------- | -------------------- | -------------------------- |
| **Naive (control)**        | No - absolute Z placement | No                   | 0% valid scenes            |
| **Structured (treatment)** | Yes - `connect_conveyors` | Yes - `ToolRegistry` | 100% valid (after repairs) |

**Evidence for the brief's "baseline comparison" deliverable:** same scenario, same number of injected issues - structured workflow repairs all of them.

---

## 22 - Step 16: Unit Tests (Evidence Without Unity)

**Folder:** [`tests/`](tests/)

```bash
pytest tests/ -v   # → 44 passed
```

| Test file                 | Coverage                                                             |
| ------------------------- | -------------------------------------------------------------------- |
| `test_connect.py`         | SceneGraph CRUD, chain ordering, anchor math (gaps, yaw, 90°, chain) |
| `test_validate_repair.py` | All four checks + all four repair strategies                         |

All pure Python - fast, deterministic, CI-friendly. No Unity, no API keys.

---

## 23 - End-to-End Walkthrough (Live Demo Script)

**Command:**

```bash
pip install -r requirements.txt
python -m experiments.compare --runs 5
```

**What you narrate step by step:**

1. `actions_from_scenario` builds ordered action queue from JSON
2. `create_floor` - base plane appears in graph
3. `create_conveyor` × 3 - rough positions (3.2 m, 5.5 m); anchors computed
4. `create_part` - cube on first conveyor
5. `connect_conveyors(a→b)` - gap closes; yaw aligned
6. `connect_conveyors(b→c)` - second gap closes
7. Each step: ToolRegistry validates + repairs inline
8. Final `check_all()` - scene valid; comparison table printed

**Misaligned recovery demo:**

```bash
python -m experiments.compare --scenario scenarios/misaligned_recovery.json
```

Shows three injected errors (gap, yaw drift, height mismatch) all auto-repaired.

---

## 24 - What Works / What Fails (Honest Results)

### What works

- Anchor-first connect eliminates X/Z gap errors in conveyor chains
- Per-action validation catches drift before it compounds
- Scene graph enables fast iteration without any 3D engine
- Quantitative A/B shows structured >> naive (100% vs 0% valid)
- All four failure modes detected + repaired in misaligned_recovery scenario

### Known limitations

- Cascade repair: snapping A→B may require a second pass for B→C (currently each perturbation step triggers repair independently)
- Physics not validated (parts could fall through in real sim)
- LLM backend is an extension point, not implemented (though the validation/repair pipeline is LLM-ready)
- Unity bridge is a documented template (~30 LOC), not running C# code

---

## 25 - Future Directions (Toward E3D / Industrial Deployment)

From [`README.md`](README.md):

1. **Domain adapter layer** - swap Unity bridge for E3D API; same JSON tool contract
2. **Richer anchor types** - docking ports with height + facing for mechanical connections
3. **Constraint propagation** - re-snap downstream when upstream moves
4. **LLM fine-tuning** - log (state, action, repair) tuples from repair loop
5. **Physics validation** - simulation step after placement; check part stays on belt

**Bridge-agnostic design:** agent, validation, and repair layers do not depend on Unity.

---

## 26 - Evaluation Criteria Mapping

| Brief criterion        | How we address it                          |
| ---------------------- | ------------------------------------------ |
| Problem framing        | Four failure modes → four code paths       |
| Practical architecture | Layered: loop → tools → graph → validation |
| Testable components    | pytest + A/B experiments                   |
| 24-hour scope          | Mocked backend; `--no-unity` default       |
| Validation clarity     | Explicit tolerances in `rules.py`          |
| Communication          | This presentation + README tracing         |
| Future direction       | E3D adapter path documented                |

---

## 27 - Q&A Prompts

- Why anchors instead of absolute coordinates?
- Why validate after _every_ call instead of at the end?
- How would this plug into a real MCP server?
- What happens if the gap is > 0.5 m?
- Can the LLM override the mocked plan?
- How does compound group integrity work in Unity vs Python?

---

## Appendix A - Key Commands

```bash
# Install (only pytest needed)
pip install -r requirements.txt

# Main demo: baseline vs structured (5 runs)
python -m experiments.compare --runs 5

# Error injection + recovery scenario
python -m experiments.compare --scenario scenarios/misaligned_recovery.json --runs 5

# Unit tests (44 tests, pure Python)
pytest tests/ -v
```

---

## Appendix B - Failure Mode → Code Trace (Quick Reference)

| Symptom                | Detect                  | Repair           | Prevent                       |
| ---------------------- | ----------------------- | ---------------- | ----------------------------- |
| Gap between conveyors  | `check_alignment`       | `snap_to_anchor` | `connect_conveyors`           |
| Wrong yaw              | `check_rotation`        | `axis_align`     | yaw align in connect          |
| Child scaled not group | `check_group_integrity` | `regroup`        | `move_group` / `resize_group` |
| Errors compound        | -                       | -                | `ToolRegistry.call()`         |

---

## Appendix C - Suggested Timing (60 min)

| Section             | s     | Minutes |
| ------------------- | ----- | ------- |
| Context & problem   | 1–4   | 10      |
| Architecture & repo | 5–6   | 5       |
| Code walkthrough    | 7–19  | 25      |
| Demos & experiments | 20–23 | 10      |
| Results & future    | 24–25 | 5       |
| Q&A                 | 26–27 | 5       |
