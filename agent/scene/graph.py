"""
SceneGraph — the authoritative in-process representation of the 3D scene.

Maintains SceneObjects keyed by id. Provides:
  - Fast lookups by type and parent-child traversal
  - Transform-op tracking (for compound-group integrity check)
  - Conveyor chain ordering and anchor-gap measurement
"""
from __future__ import annotations

import copy
from typing import Iterator, Optional

from agent.scene.primitives import ObjectType, SceneObject


class SceneGraph:
    def __init__(self) -> None:
        self._objects: dict[str, SceneObject] = {}
        self._last_transform_op: dict[str, str] = {}

    # ── CRUD ──────────────────────────────────────────────────────────────────

    def upsert(self, obj: SceneObject) -> None:
        self._objects[obj.id] = obj

    def remove(self, obj_id: str) -> None:
        self._objects.pop(obj_id, None)

    def get(self, obj_id: str) -> Optional[SceneObject]:
        return self._objects.get(obj_id)

    def all(self) -> list[SceneObject]:
        return list(self._objects.values())

    def by_type(self, t: ObjectType) -> list[SceneObject]:
        return [o for o in self._objects.values() if o.type == t]

    def conveyors(self) -> list[SceneObject]:
        return self.by_type(ObjectType.conveyor)

    def groups(self) -> list[SceneObject]:
        return self.by_type(ObjectType.group)

    def children_of(self, parent_id: str) -> list[SceneObject]:
        return [o for o in self._objects.values() if o.parent == parent_id]

    def __contains__(self, obj_id: str) -> bool:
        return obj_id in self._objects

    def __iter__(self) -> Iterator[SceneObject]:
        return iter(self._objects.values())

    def __len__(self) -> int:
        return len(self._objects)

    # ── transform op tracking (for group integrity) ───────────────────────────

    def record_transform_op(self, obj_id: str, op: str) -> None:
        self._last_transform_op[obj_id] = op

    def last_transform_op(self, obj_id: str) -> Optional[str]:
        return self._last_transform_op.get(obj_id)

    # ── conveyor chain helpers ────────────────────────────────────────────────

    def ordered_conveyor_chain(self) -> list[SceneObject]:
        """Sort conveyors by Z then X — chain order for validation."""
        return sorted(self.conveyors(), key=lambda c: (c.pose.position.z, c.pose.position.x))

    def anchor_gap(self, a_id: str, b_id: str) -> Optional[float]:
        """World-space distance between A's OutputAnchor and B's InputAnchor."""
        a = self.get(a_id)
        b = self.get(b_id)
        if a is None or b is None:
            return None
        out_a = a.output_anchor()
        in_b  = b.input_anchor()
        if out_a is None or in_b is None:
            return None
        return out_a.world_pos.distance(in_b.world_pos)

    # ── clone ─────────────────────────────────────────────────────────────────

    def clone(self) -> "SceneGraph":
        g = SceneGraph()
        for obj in self._objects.values():
            g.upsert(copy.deepcopy(obj))
        return g

    def __repr__(self) -> str:
        return f"SceneGraph({len(self._objects)} objects)"
