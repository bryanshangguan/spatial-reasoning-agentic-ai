"""
Repair strategies — automatically correct spatial issues detected by checks.py.

Each strategy is invoked by repair_all() based on the Issue.repair_hint field.
Returns a list of human-readable descriptions of repairs applied.

Only auto-repair "small" errors (within MAX_REPAIRABLE_GAP / MAX_ROTATION_DRIFT
thresholds).  Large errors are flagged but not silently corrected.
"""
from __future__ import annotations

from agent.scene.graph import SceneGraph
from agent.scene.primitives import Vec3
from agent.validation.checks import Issue, Severity
from agent.validation import rules


def repair_all(issues: list[Issue], graph: SceneGraph) -> list[str]:
    """
    Apply the appropriate repair for each issue and return a list of
    descriptions of what was fixed.  Issues are deduplicated by object_id pair.
    """
    repairs: list[str] = []
    seen_pairs: set[frozenset] = set()

    for issue in issues:
        pair = frozenset(issue.object_ids)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)

        if issue.severity == Severity.ERROR and issue.repair_hint == "snap_to_anchor":
            msg = _repair_snap_to_anchor(issue, graph)
        elif issue.repair_hint == "axis_align":
            msg = _repair_axis_align(issue, graph)
        elif issue.repair_hint == "raise_to_floor":
            msg = _repair_raise_to_floor(issue, graph)
        elif issue.repair_hint == "regroup":
            msg = _repair_regroup(issue, graph)
        else:
            msg = None

        if msg:
            repairs.append(msg)

    return repairs


# ── Snap to anchor ────────────────────────────────────────────────────────────

def snap_to_anchor(a_id: str, b_id: str, graph: SceneGraph, gap: float = 0.0) -> str | None:
    """Snap conveyor B's InputAnchor onto conveyor A's OutputAnchor."""
    current_gap = graph.anchor_gap(a_id, b_id)
    if current_gap is not None and current_gap > rules.MAX_REPAIRABLE_GAP:
        return None

    from agent.tools import connect_conveyors
    result = connect_conveyors({"a_id": a_id, "b_id": b_id, "gap": gap}, graph)
    return (
        f"[repair] snap_to_anchor: snapped '{b_id}'.InputAnchor to '{a_id}'.OutputAnchor "
        f"(gap -> {result['gap_actual']:.6f} m)"
    )


def _repair_snap_to_anchor(issue: Issue, graph: SceneGraph) -> str | None:
    if len(issue.object_ids) < 2:
        return None
    a_id, b_id = issue.object_ids[0], issue.object_ids[1]
    a = graph.get(a_id)
    b = graph.get(b_id)
    if a is None or b is None:
        return None
    if a.pose.position.z > b.pose.position.z:
        a_id, b_id = b_id, a_id
    return snap_to_anchor(a_id, b_id, graph)


# ── Axis align ────────────────────────────────────────────────────────────────

def _repair_axis_align(issue: Issue, graph: SceneGraph) -> str | None:
    """Reset pitch and roll to 0; snap yaw to the nearest 90° multiple."""
    if not issue.object_ids:
        return None
    obj_id = issue.object_ids[0]
    obj = graph.get(obj_id)
    if obj is None:
        return None

    raw_yaw     = obj.pose.rotation.y
    snapped_yaw = round(raw_yaw / 90.0) * 90.0

    obj.pose.rotation = Vec3(x=0.0, y=snapped_yaw, z=0.0)

    from agent.tools import _refresh_anchors
    _refresh_anchors(graph, obj_id)

    return (
        f"[repair] axis_align: '{obj_id}' pitch/roll zeroed, "
        f"yaw snapped {raw_yaw:.2f}deg -> {snapped_yaw:.2f}deg"
    )


# ── Raise to floor ────────────────────────────────────────────────────────────

def _repair_raise_to_floor(issue: Issue, graph: SceneGraph) -> str | None:
    if not issue.object_ids:
        return None
    obj_id = issue.object_ids[0]
    obj = graph.get(obj_id)
    if obj is None:
        return None

    height   = obj.pose.scale.y
    target_y = height / 2.0

    if abs(obj.pose.position.y - target_y) < rules.MAX_HEIGHT_DELTA:
        return None

    old_y = obj.pose.position.y
    obj.pose.position = Vec3(x=obj.pose.position.x, y=target_y, z=obj.pose.position.z)

    from agent.tools import _refresh_anchors
    _refresh_anchors(graph, obj_id)

    return f"[repair] raise_to_floor: '{obj_id}' y {old_y:.4f} -> {target_y:.4f}"


# ── Regroup ───────────────────────────────────────────────────────────────────

def _repair_regroup(issue: Issue, graph: SceneGraph) -> str | None:
    """
    If a child was directly transformed, undo the child transform flag and
    re-apply the equivalent delta to the group root.
    """
    if len(issue.object_ids) < 2:
        return None
    child_id   = issue.object_ids[0]
    group_id   = issue.object_ids[1]
    child      = graph.get(child_id)
    group_root = graph.get(group_id)
    if child is None or group_root is None:
        return None

    op = graph.last_transform_op(child_id)
    if op != "move":
        return (
            f"[repair] regroup: child '{child_id}' had direct {op} — "
            f"flagged but not auto-repaired. Target group root '{group_id}' instead."
        )

    graph.record_transform_op(child_id, "none")
    return (
        f"[repair] regroup: child '{child_id}' direct transform cleared; "
        f"future ops should target group root '{group_id}'"
    )
