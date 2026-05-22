"""
Core domain primitives for the 3D scene.

Unity coordinate system: X → right, Y → up, Z → forward.
Rotation stored as (pitch, yaw, roll) in degrees (Euler XYZ order).

Anchors
-------
AnchorPt holds the world-space position of a conveyor's input or output
connector.  connect_conveyors() in agent/tools.py places conveyor B so its
InputAnchor exactly coincides with conveyor A's OutputAnchor (± gap).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


@dataclass
class Vec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __add__(self, other: "Vec3") -> "Vec3":
        return Vec3(x=self.x + other.x, y=self.y + other.y, z=self.z + other.z)

    def __sub__(self, other: "Vec3") -> "Vec3":
        return Vec3(x=self.x - other.x, y=self.y - other.y, z=self.z - other.z)

    def __mul__(self, s: float) -> "Vec3":
        return Vec3(x=self.x * s, y=self.y * s, z=self.z * s)

    def magnitude(self) -> float:
        return (self.x**2 + self.y**2 + self.z**2) ** 0.5

    def distance(self, other: "Vec3") -> float:
        return (self - other).magnitude()

    def to_dict(self) -> dict:
        return {"x": self.x, "y": self.y, "z": self.z}

    @classmethod
    def from_dict(cls, d: dict) -> "Vec3":
        return cls(x=float(d["x"]), y=float(d["y"]), z=float(d["z"]))


@dataclass
class BBox:
    """World-space axis-aligned bounding box."""
    min: Vec3
    max: Vec3

    @property
    def size(self) -> Vec3:
        return Vec3(
            x=self.max.x - self.min.x,
            y=self.max.y - self.min.y,
            z=self.max.z - self.min.z,
        )

    @classmethod
    def from_dict(cls, d: dict) -> "BBox":
        return cls(min=Vec3.from_dict(d["min"]), max=Vec3.from_dict(d["max"]))


class AnchorRole(str, Enum):
    input  = "input"
    output = "output"


@dataclass
class AnchorPt:
    role:      AnchorRole
    world_pos: Vec3


class ObjectType(str, Enum):
    floor    = "floor"
    conveyor = "conveyor"
    part     = "part"
    group    = "group"
    unknown  = "unknown"


@dataclass
class Pose:
    position: Vec3 = field(default_factory=Vec3)
    rotation: Vec3 = field(default_factory=Vec3)   # pitch, yaw, roll (degrees)
    scale:    Vec3 = field(default_factory=lambda: Vec3(x=1.0, y=1.0, z=1.0))


@dataclass
class SceneObject:
    id:      str
    type:    ObjectType = ObjectType.unknown
    pose:    Pose       = field(default_factory=Pose)
    bbox:    Optional[BBox]                  = None
    parent:  Optional[str]                   = None
    anchors: Optional[dict[str, AnchorPt]]   = None
    members: list[str]                       = field(default_factory=list)

    def input_anchor(self) -> Optional[AnchorPt]:
        return self.anchors.get("input") if self.anchors else None

    def output_anchor(self) -> Optional[AnchorPt]:
        return self.anchors.get("output") if self.anchors else None
