"""
All domain tools + ToolRegistry in one file.

Tools:
  create_floor, create_conveyor, create_part          — scene construction
  move_to, rotate_to, resize                          — transform primitives
  connect_conveyors                                   — anchor-first alignment (headline)
  group_objects, ungroup_objects, move_group,
  rotate_group, resize_group                          — compound objects

ToolRegistry wraps every call with validate + repair (anti-error-accumulation).
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any

from agent.scene.graph import SceneGraph
from agent.scene.primitives import ObjectType, Pose, SceneObject, Vec3
from agent.scene.serialization import make_conveyor, make_floor


# ── Shared anchor math ────────────────────────────────────────────────────────

def _compute_anchors(p: Vec3, yaw: float, length: float, height: float) -> dict:
    """
    Compute world-space input/output anchor positions for a conveyor.
    InputAnchor  = -Z face centre; OutputAnchor = +Z face centre.
    Both sit at the top surface (y + height/2).
    """
    half_len = length / 2.0
    yaw_rad  = math.radians(yaw)
    cos_y, sin_y = math.cos(yaw_rad), math.sin(yaw_rad)

    def rot_xz(dx: float, dz: float) -> tuple[float, float]:
        return cos_y * dx - sin_y * dz, sin_y * dx + cos_y * dz

    in_dx,  in_dz  = rot_xz(0.0, -half_len)
    out_dx, out_dz = rot_xz(0.0,  half_len)
    anchor_y = p.y + height / 2.0
    return {
        "input":  Vec3(x=p.x + in_dx,  y=anchor_y, z=p.z + in_dz),
        "output": Vec3(x=p.x + out_dx, y=anchor_y, z=p.z + out_dz),
    }


def _refresh_anchors(graph: SceneGraph, obj_id: str) -> None:
    """Recompute and update anchor world positions from current pose."""
    obj = graph.get(obj_id)
    if obj is None or obj.anchors is None:
        return
    positions = _compute_anchors(
        obj.pose.position, obj.pose.rotation.y,
        obj.pose.scale.z, obj.pose.scale.y,
    )
    obj.anchors["input"].world_pos  = positions["input"]
    obj.anchors["output"].world_pos = positions["output"]


# ── Scene construction ────────────────────────────────────────────────────────

def _create_floor(args: dict, graph: SceneGraph) -> dict:
    width = float(args.get("width", 10.0))
    depth = float(args.get("depth", 10.0))
    id_   = str(args.get("id", "floor"))
    graph.upsert(make_floor(id=id_, width=width, depth=depth))
    return {"id": id_}


def _create_conveyor(args: dict, graph: SceneGraph) -> dict:
    id_    = str(args.get("id", "conveyor"))
    length = float(args.get("length", 2.0))
    width  = float(args.get("width",  0.5))
    height = float(args.get("height", 0.2))
    x      = float(args.get("x",     0.0))
    y      = float(args.get("y",     height / 2.0))
    z      = float(args.get("z",     0.0))
    yaw    = float(args.get("yaw",   0.0))
    graph.upsert(make_conveyor(id=id_, x=x, y=y, z=z, yaw=yaw,
                               length=length, width=width, height=height))
    return {"id": id_, "length": length, "width": width, "height": height}


def _create_part(args: dict, graph: SceneGraph) -> dict:
    id_  = str(args.get("id", "part_0"))
    size = float(args.get("size", 0.15))
    x    = float(args.get("x", 0.0))
    y    = float(args.get("y", size / 2.0))
    z    = float(args.get("z", 0.0))
    graph.upsert(SceneObject(
        id=id_, type=ObjectType.part,
        pose=Pose(position=Vec3(x=x, y=y, z=z), scale=Vec3(x=size, y=size, z=size)),
    ))
    return {"id": id_}


# ── Transform primitives ──────────────────────────────────────────────────────

def _move_to(args: dict, graph: SceneGraph) -> dict:
    id_  = str(args["id"])
    obj  = _require(graph, id_)
    x    = float(args.get("x", obj.pose.position.x))
    y    = float(args.get("y", obj.pose.position.y))
    z    = float(args.get("z", obj.pose.position.z))
    delta = Vec3(x=x - obj.pose.position.x, y=y - obj.pose.position.y, z=z - obj.pose.position.z)
    obj.pose.position = Vec3(x=x, y=y, z=z)
    if obj.anchors:
        for ap in obj.anchors.values():
            ap.world_pos = ap.world_pos + delta
    graph.record_transform_op(id_, "move")
    return {"id": id_, "position": {"x": x, "y": y, "z": z}}


def _rotate_to(args: dict, graph: SceneGraph) -> dict:
    id_   = str(args["id"])
    obj   = _require(graph, id_)
    pitch = float(args.get("pitch", obj.pose.rotation.x))
    yaw   = float(args.get("yaw",   obj.pose.rotation.y))
    roll  = float(args.get("roll",  obj.pose.rotation.z))
    obj.pose.rotation = Vec3(x=pitch, y=yaw, z=roll)
    _refresh_anchors(graph, id_)
    graph.record_transform_op(id_, "rotate")
    return {"id": id_, "rotation": {"pitch": pitch, "yaw": yaw, "roll": roll}}


def _resize(args: dict, graph: SceneGraph) -> dict:
    id_  = str(args["id"])
    obj  = _require(graph, id_)
    sx   = float(args.get("sx", obj.pose.scale.x))
    sy   = float(args.get("sy", obj.pose.scale.y))
    sz   = float(args.get("sz", obj.pose.scale.z))
    obj.pose.scale = Vec3(x=sx, y=sy, z=sz)
    _refresh_anchors(graph, id_)
    graph.record_transform_op(id_, "resize")
    return {"id": id_, "scale": {"sx": sx, "sy": sy, "sz": sz}}


# ── connect_conveyors — anchor-first alignment ────────────────────────────────

def connect_conveyors(args: dict, graph: SceneGraph) -> dict:
    """
    Snap conveyor B's InputAnchor onto conveyor A's OutputAnchor.
    This is the headline contribution: eliminates X/Z misalignment by
    computing exact position mathematically instead of guessing coordinates.
    """
    a_id      = str(args["a_id"])
    b_id      = str(args["b_id"])
    gap       = float(args.get("gap",       0.0))
    align_yaw = bool(args.get("align_yaw", True))

    a = graph.get(a_id)
    b = graph.get(b_id)
    if a is None:
        raise KeyError(f"Conveyor '{a_id}' not found in scene graph")
    if b is None:
        raise KeyError(f"Conveyor '{b_id}' not found in scene graph")

    out_a = a.output_anchor()
    in_b  = b.input_anchor()
    if out_a is None:
        raise ValueError(f"Conveyor '{a_id}' has no OutputAnchor")
    if in_b is None:
        raise ValueError(f"Conveyor '{b_id}' has no InputAnchor")

    if align_yaw and abs(b.pose.rotation.y - a.pose.rotation.y) > 0.01:
        b.pose.rotation.y = a.pose.rotation.y
        _refresh_anchors(graph, b_id)
        in_b = b.input_anchor()

    yaw_rad = math.radians(a.pose.rotation.y)
    forward = Vec3(x=math.sin(yaw_rad), y=0.0, z=math.cos(yaw_rad))
    target_in_b = Vec3(
        x=out_a.world_pos.x + forward.x * gap,
        y=out_a.world_pos.y,
        z=out_a.world_pos.z + forward.z * gap,
    )
    offset = Vec3(
        x=in_b.world_pos.x - b.pose.position.x,
        y=in_b.world_pos.y - b.pose.position.y,
        z=in_b.world_pos.z - b.pose.position.z,
    )
    new_pos = Vec3(
        x=target_in_b.x - offset.x,
        y=b.pose.position.y,
        z=target_in_b.z - offset.z,
    )
    b.pose.position = new_pos
    _refresh_anchors(graph, b_id)
    graph.record_transform_op(b_id, "connect")

    final_gap = graph.anchor_gap(a_id, b_id) or 0.0
    return {
        "a_id":       a_id,
        "b_id":       b_id,
        "gap_actual": round(final_gap, 6),
        "b_position": new_pos.to_dict(),
        "b_yaw":      b.pose.rotation.y,
    }


# ── Compound-group tools ──────────────────────────────────────────────────────

def _group_objects(args: dict, graph: SceneGraph) -> dict:
    group_id = str(args.get("group_id", f"group_{uuid.uuid4().hex[:6]}"))
    members  = [str(m) for m in args["members"]]
    for mid in members:
        if graph.get(mid) is None:
            raise KeyError(f"Cannot group: object '{mid}' not in scene graph")
    positions = [graph.get(m).pose.position for m in members]
    cx = sum(p.x for p in positions) / len(positions)
    cy = sum(p.y for p in positions) / len(positions)
    cz = sum(p.z for p in positions) / len(positions)
    root = SceneObject(
        id=group_id, type=ObjectType.group,
        pose=Pose(position=Vec3(x=cx, y=cy, z=cz)),
        members=members,
    )
    graph.upsert(root)
    for mid in members:
        obj = graph.get(mid)
        if obj:
            obj.parent = group_id
    return {"group_id": group_id, "members": members}


def _ungroup_objects(args: dict, graph: SceneGraph) -> dict:
    group_id = str(args["group_id"])
    root     = graph.get(group_id)
    if root is None:
        raise KeyError(f"Group '{group_id}' not found")
    for mid in root.members:
        obj = graph.get(mid)
        if obj:
            obj.parent = None
    graph.remove(group_id)
    return {"group_id": group_id, "released": root.members}


def _move_group(args: dict, graph: SceneGraph) -> dict:
    group_id = str(args["group_id"])
    root     = _require_group(graph, group_id)
    x = float(args.get("x", root.pose.position.x))
    y = float(args.get("y", root.pose.position.y))
    z = float(args.get("z", root.pose.position.z))
    delta = Vec3(x=x - root.pose.position.x, y=y - root.pose.position.y, z=z - root.pose.position.z)
    root.pose.position = Vec3(x=x, y=y, z=z)
    for mid in root.members:
        child = graph.get(mid)
        if child:
            p = child.pose.position
            child.pose.position = Vec3(x=p.x + delta.x, y=p.y + delta.y, z=p.z + delta.z)
            if child.anchors:
                for ap in child.anchors.values():
                    ap.world_pos = ap.world_pos + delta
    graph.record_transform_op(group_id, "move_group")
    return {"group_id": group_id, "position": {"x": x, "y": y, "z": z}}


def _rotate_group(args: dict, graph: SceneGraph) -> dict:
    group_id = str(args["group_id"])
    root     = _require_group(graph, group_id)
    yaw      = float(args.get("yaw", root.pose.rotation.y))
    root.pose.rotation.y = yaw
    graph.record_transform_op(group_id, "rotate_group")
    return {"group_id": group_id, "yaw": yaw}


def _resize_group(args: dict, graph: SceneGraph) -> dict:
    group_id = str(args["group_id"])
    root     = _require_group(graph, group_id)
    sx       = float(args.get("sx", root.pose.scale.x))
    sy       = float(args.get("sy", root.pose.scale.y))
    sz       = float(args.get("sz", root.pose.scale.z))
    root.pose.scale = Vec3(x=sx, y=sy, z=sz)
    graph.record_transform_op(group_id, "resize_group")
    return {"group_id": group_id, "scale": {"sx": sx, "sy": sy, "sz": sz}}


# ── helpers ───────────────────────────────────────────────────────────────────

def _require(graph: SceneGraph, id_: str) -> SceneObject:
    obj = graph.get(id_)
    if obj is None:
        raise KeyError(f"Object not found in scene graph: {id_}")
    return obj


def _require_group(graph: SceneGraph, group_id: str) -> SceneObject:
    obj = graph.get(group_id)
    if obj is None or obj.type != ObjectType.group:
        raise KeyError(f"No group with id '{group_id}'")
    return obj


# ── ToolResult / ToolRegistry ─────────────────────────────────────────────────

@dataclass
class ToolResult:
    tool:    str
    args:    dict[str, Any]
    result:  dict[str, Any]
    issues:  list[str] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)

    @property
    def had_issues(self) -> bool:
        return bool(self.issues)

    @property
    def all_repaired(self) -> bool:
        return len(self.issues) == len(self.repairs)


_TOOLS: dict[str, Any] = {
    "create_floor":     _create_floor,
    "create_conveyor":  _create_conveyor,
    "create_part":      _create_part,
    "move_to":          _move_to,
    "rotate_to":        _rotate_to,
    "resize":           _resize,
    "connect_conveyors": connect_conveyors,
    "group_objects":    _group_objects,
    "ungroup_objects":  _ungroup_objects,
    "move_group":       _move_group,
    "rotate_group":     _rotate_group,
    "resize_group":     _resize_group,
}


class ToolRegistry:
    """
    Single gateway for every agent action.
    Validates + repairs after every call to prevent error accumulation.
    """

    def __init__(self, graph: SceneGraph) -> None:
        self._graph = graph

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        if tool not in _TOOLS:
            raise KeyError(f"Unknown tool: '{tool}'. Available: {list(_TOOLS)}")

        raw_result = _TOOLS[tool](args, self._graph)

        from agent.validation.checks import check_all
        from agent.validation.repair import repair_all

        issues  = check_all(self._graph)
        repairs = repair_all(issues, self._graph)

        return ToolResult(
            tool=tool,
            args=args,
            result=raw_result,
            issues=[i.description for i in issues],
            repairs=repairs,
        )

    def list_tools(self) -> list[str]:
        return list(_TOOLS.keys())
