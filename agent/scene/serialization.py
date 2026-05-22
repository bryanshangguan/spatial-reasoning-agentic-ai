"""
Convenience builders for tests and the runner.
"""
from __future__ import annotations

import math

from agent.scene.primitives import (
    AnchorPt,
    AnchorRole,
    BBox,
    ObjectType,
    Pose,
    SceneObject,
    Vec3,
)


def make_conveyor(
    id: str,
    x: float = 0.0,
    y: float = 0.1,
    z: float = 0.0,
    yaw: float = 0.0,
    length: float = 2.0,
    width: float = 0.5,
    height: float = 0.2,
) -> SceneObject:
    """
    Build a conveyor SceneObject with analytically derived anchors.
    InputAnchor at -Z face; OutputAnchor at +Z face; both at top surface height.
    """
    half_len = length / 2.0
    yaw_rad  = math.radians(yaw)
    cos_y, sin_y = math.cos(yaw_rad), math.sin(yaw_rad)

    def rotate_xz(dx: float, dz: float) -> tuple[float, float]:
        return cos_y * dx - sin_y * dz, sin_y * dx + cos_y * dz

    in_dx,  in_dz  = rotate_xz(0.0, -half_len)
    out_dx, out_dz = rotate_xz(0.0,  half_len)
    anchor_y = y + height / 2.0

    anchors = {
        "input":  AnchorPt(role=AnchorRole.input,  world_pos=Vec3(x=x + in_dx,  y=anchor_y, z=z + in_dz)),
        "output": AnchorPt(role=AnchorRole.output, world_pos=Vec3(x=x + out_dx, y=anchor_y, z=z + out_dz)),
    }

    bbox = BBox(
        min=Vec3(x=x - width/2, y=y,          z=z - half_len),
        max=Vec3(x=x + width/2, y=y + height, z=z + half_len),
    )

    return SceneObject(
        id=id,
        type=ObjectType.conveyor,
        pose=Pose(
            position=Vec3(x=x, y=y, z=z),
            rotation=Vec3(x=0.0, y=yaw, z=0.0),
            scale=Vec3(x=width, y=height, z=length),
        ),
        bbox=bbox,
        anchors=anchors,
    )


def make_floor(id: str = "floor", width: float = 10.0, depth: float = 10.0) -> SceneObject:
    return SceneObject(
        id=id,
        type=ObjectType.floor,
        pose=Pose(
            position=Vec3(x=0, y=-0.025, z=0),
            scale=Vec3(x=width, y=0.05, z=depth),
        ),
        bbox=BBox(
            min=Vec3(x=-width/2, y=-0.05, z=-depth/2),
            max=Vec3(x= width/2, y=0,     z= depth/2),
        ),
    )
