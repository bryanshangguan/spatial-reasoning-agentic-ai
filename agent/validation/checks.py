"""
Spatial validation checks.

Each check function returns a list of Issue objects.  check_all() runs every
check and aggregates the results.  ToolRegistry calls check_all() after
every tool invocation; repair.repair_all() then acts on the issues list.

Four checks map directly to the four failure modes in the challenge brief:
  check_alignment        → failure mode 1: X/Y/Z misalignment & gaps
  check_rotation         → failure mode 2: rotation / orientation drift
  check_height           → (supports failure mode 1: height mismatch)
  check_group_integrity  → failure mode 3: compound object mistreatment

Note: check_gap_overlap is omitted because once connect_conveyors is used
(anchor-first), AABB overlap can only arise if check_alignment has already
fired.  One check per failure mode keeps the output clean.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from agent.scene.graph import SceneGraph
from agent.scene.primitives import ObjectType, SceneObject
from agent.validation import rules


class Severity(str, Enum):
    ERROR   = "ERROR"
    WARNING = "WARNING"


@dataclass
class Issue:
    check:       str
    severity:    Severity
    description: str
    object_ids:  list[str] = field(default_factory=list)
    repair_hint: str       = ""


# ── Individual checks ─────────────────────────────────────────────────────────

def check_alignment(graph: SceneGraph) -> list[Issue]:
    """
    For every adjacent pair in the conveyor chain, verify the anchor gap
    is within MAX_ANCHOR_GAP.
    """
    issues: list[Issue] = []
    chain = graph.ordered_conveyor_chain()
    for i in range(len(chain) - 1):
        a = chain[i]
        b = chain[i + 1]
        gap = graph.anchor_gap(a.id, b.id)
        if gap is None:
            continue
        if gap > rules.MAX_ANCHOR_GAP:
            sev = Severity.ERROR if gap > rules.MAX_ANCHOR_GAP * 5 else Severity.WARNING
            issues.append(Issue(
                check="check_alignment",
                severity=sev,
                description=f"Anchor gap between '{a.id}' and '{b.id}' is {gap:.4f} m (max {rules.MAX_ANCHOR_GAP} m)",
                object_ids=[a.id, b.id],
                repair_hint="snap_to_anchor",
            ))
    return issues


def check_rotation(graph: SceneGraph) -> list[Issue]:
    """
    Conveyors in a chain should share the same yaw (within tolerance).
    Also flags non-zero pitch/roll (conveyors should be flat).
    """
    issues: list[Issue] = []
    chain = graph.ordered_conveyor_chain()

    if len(chain) >= 2:
        reference_yaw = chain[0].pose.rotation.y
        for conv in chain[1:]:
            yaw_delta = abs(_angle_diff(conv.pose.rotation.y, reference_yaw))
            if yaw_delta > rules.MAX_CONNECTED_YAW_DELTA:
                issues.append(Issue(
                    check="check_rotation",
                    severity=Severity.ERROR,
                    description=(
                        f"Conveyor '{conv.id}' yaw {conv.pose.rotation.y:.2f}deg deviates "
                        f"{yaw_delta:.2f}deg from chain yaw {reference_yaw:.2f}deg"
                    ),
                    object_ids=[conv.id],
                    repair_hint="axis_align",
                ))

    for conv in graph.conveyors():
        pitch = abs(conv.pose.rotation.x) % 360
        roll  = abs(conv.pose.rotation.z) % 360
        if min(pitch, 360 - pitch) > rules.MAX_ROTATION_DRIFT:
            issues.append(Issue(
                check="check_rotation",
                severity=Severity.ERROR,
                description=f"Conveyor '{conv.id}' has non-zero pitch ({conv.pose.rotation.x:.2f}deg)",
                object_ids=[conv.id],
                repair_hint="axis_align",
            ))
        if min(roll, 360 - roll) > rules.MAX_ROTATION_DRIFT:
            issues.append(Issue(
                check="check_rotation",
                severity=Severity.ERROR,
                description=f"Conveyor '{conv.id}' has non-zero roll ({conv.pose.rotation.z:.2f}deg)",
                object_ids=[conv.id],
                repair_hint="axis_align",
            ))
    return issues


def check_height(graph: SceneGraph) -> list[Issue]:
    """
    Conveyors in a chain should have the same top-surface height.
    Also checks no conveyor has sunk below the floor.
    """
    issues: list[Issue] = []
    chain = graph.ordered_conveyor_chain()
    if not chain:
        return issues

    def top_surface(c: SceneObject) -> float:
        return c.pose.position.y + c.pose.scale.y / 2.0

    reference_top = top_surface(chain[0])
    for conv in chain[1:]:
        delta = abs(top_surface(conv) - reference_top)
        if delta > rules.MAX_HEIGHT_DELTA:
            issues.append(Issue(
                check="check_height",
                severity=Severity.WARNING,
                description=(
                    f"Conveyor '{conv.id}' top surface {top_surface(conv):.4f} m differs "
                    f"from reference {reference_top:.4f} m (Δ={delta:.4f} m)"
                ),
                object_ids=[conv.id],
                repair_hint="raise_to_floor",
            ))

    for conv in graph.conveyors():
        if conv.pose.position.y < rules.MIN_CONVEYOR_Y - 0.001:
            issues.append(Issue(
                check="check_height",
                severity=Severity.ERROR,
                description=f"Conveyor '{conv.id}' is below the floor (y={conv.pose.position.y:.4f})",
                object_ids=[conv.id],
                repair_hint="raise_to_floor",
            ))
    return issues


def check_group_integrity(graph: SceneGraph) -> list[Issue]:
    """
    Detect cases where a child of a compound group was directly transformed
    instead of the group root.
    """
    issues: list[Issue] = []
    for obj in graph.all():
        if obj.parent is None:
            continue
        parent = graph.get(obj.parent)
        if parent is None or parent.type != ObjectType.group:
            continue
        op = graph.last_transform_op(obj.id)
        if op in ("move", "rotate", "resize"):
            issues.append(Issue(
                check="check_group_integrity",
                severity=Severity.ERROR,
                description=(
                    f"Child '{obj.id}' of group '{obj.parent}' was directly {op}d. "
                    f"All transforms must target the group root '{obj.parent}'."
                ),
                object_ids=[obj.id, obj.parent],
                repair_hint="regroup",
            ))
    return issues


# ── Aggregate ─────────────────────────────────────────────────────────────────

def check_all(graph: SceneGraph) -> list[Issue]:
    """Run all checks and return the combined issue list."""
    issues: list[Issue] = []
    issues.extend(check_alignment(graph))
    issues.extend(check_rotation(graph))
    issues.extend(check_height(graph))
    issues.extend(check_group_integrity(graph))
    return issues


# ── Internal helpers ──────────────────────────────────────────────────────────

def _angle_diff(a: float, b: float) -> float:
    """Signed minimum angular difference between two angles (degrees)."""
    d = (a - b) % 360
    if d > 180:
        d -= 360
    return d
