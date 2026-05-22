"""
Tests for SceneGraph CRUD + connect_conveyors anchor math.

Covers (merged from test_scene_graph + test_connect_conveyors):
  - SceneGraph upsert / get / remove / len / iteration
  - parent-child and ordered_conveyor_chain
  - anchor_gap and clone
  - connect_conveyors: gap → 0, overlap → 0, lateral offset, yaw mismatch
  - connect_conveyors: explicit gap, chain of three, chain preservation
  - connect_conveyors: 90° yaw chain, result dict
"""
from __future__ import annotations

import pytest

from agent.scene.graph import SceneGraph
from agent.scene.primitives import ObjectType, Pose, SceneObject, Vec3
from agent.scene.serialization import make_conveyor
from agent.tools import connect_conveyors

EPS = 1e-5


# ── SceneGraph basics ─────────────────────────────────────────────────────────

class TestSceneGraph:
    def test_upsert_and_get(self):
        g = SceneGraph()
        c = make_conveyor("c0", z=0.0)
        g.upsert(c)
        assert g.get("c0") is c

    def test_len_and_iter(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        g.upsert(make_conveyor("c1", z=2.0))
        assert len(g) == 2
        ids = {obj.id for obj in g}
        assert ids == {"c0", "c1"}

    def test_remove(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        g.remove("c0")
        assert g.get("c0") is None
        assert len(g) == 0

    def test_contains(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        assert "c0" in g
        assert "c1" not in g

    def test_by_type(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        from agent.scene.serialization import make_floor
        g.upsert(make_floor("floor"))
        assert len(g.conveyors()) == 1
        assert len(g.by_type(ObjectType.floor)) == 1

    def test_parent_child(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        g.upsert(make_conveyor("c1", z=2.0))
        g.get("c1").parent = "c0"
        assert len(g.children_of("c0")) == 1

    def test_ordered_conveyor_chain(self):
        g = SceneGraph()
        for z in [4.0, 0.0, 2.0]:
            g.upsert(make_conveyor(f"c{z}", z=z))
        chain = g.ordered_conveyor_chain()
        assert [obj.pose.position.z for obj in chain] == [0.0, 2.0, 4.0]

    def test_anchor_gap_missing_returns_none(self):
        g = SceneGraph()
        assert g.anchor_gap("x", "y") is None

    def test_clone_is_independent(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        g2 = g.clone()
        g2.get("c0").pose.position.x = 99.0
        assert g.get("c0").pose.position.x != 99.0

    def test_record_transform_op(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=0.0))
        g.record_transform_op("c0", "move")
        assert g.last_transform_op("c0") == "move"
        assert g.last_transform_op("missing") is None


# ── connect_conveyors ─────────────────────────────────────────────────────────

def two_graph(a_z=0.0, b_z=3.0, a_x=0.0, b_x=0.0, a_yaw=0.0, b_yaw=0.0, length=2.0) -> SceneGraph:
    g = SceneGraph()
    g.upsert(make_conveyor("ca", x=a_x, z=a_z, yaw=a_yaw, length=length))
    g.upsert(make_conveyor("cb", x=b_x, z=b_z, yaw=b_yaw, length=length))
    return g


class TestConnectAligned:
    def test_gap_becomes_zero(self):
        g = two_graph(a_z=0.0, b_z=3.0)
        connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert g.anchor_gap("ca", "cb") < EPS

    def test_overlap_becomes_zero(self):
        g = two_graph(a_z=0.0, b_z=1.5)
        connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert g.anchor_gap("ca", "cb") < EPS

    def test_large_gap_becomes_zero(self):
        g = two_graph(a_z=0.0, b_z=10.0)
        connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert g.anchor_gap("ca", "cb") < EPS

    def test_lateral_offset_corrected(self):
        g = two_graph(a_x=0.0, b_x=2.0, b_z=3.0)
        connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert g.anchor_gap("ca", "cb") < EPS

    def test_yaw_mismatch_corrected(self):
        g = two_graph(a_yaw=0.0, b_yaw=15.0, b_z=3.0)
        connect_conveyors({"a_id": "ca", "b_id": "cb", "align_yaw": True}, g)
        assert g.anchor_gap("ca", "cb") < EPS
        assert abs(g.get("cb").pose.rotation.y - g.get("ca").pose.rotation.y) < 0.01

    def test_yaw_unchanged_when_align_false(self):
        g = two_graph(a_yaw=0.0, b_yaw=15.0, b_z=3.0)
        connect_conveyors({"a_id": "ca", "b_id": "cb", "align_yaw": False}, g)
        assert abs(g.get("cb").pose.rotation.y - 15.0) < 0.01


class TestConnectWithGap:
    def test_explicit_gap(self):
        g = two_graph(b_z=5.0)
        gap = 0.05
        connect_conveyors({"a_id": "ca", "b_id": "cb", "gap": gap}, g)
        assert abs(g.anchor_gap("ca", "cb") - gap) < EPS

    def test_zero_gap_default(self):
        g = two_graph()
        result = connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert result["gap_actual"] < EPS


class TestChainConnect:
    def test_chain_of_three(self):
        g = SceneGraph()
        for i, z in enumerate([0.0, 3.0, 6.5]):
            g.upsert(make_conveyor(f"c{i}", z=z, length=2.0))
        connect_conveyors({"a_id": "c0", "b_id": "c1"}, g)
        connect_conveyors({"a_id": "c1", "b_id": "c2"}, g)
        assert g.anchor_gap("c0", "c1") < EPS
        assert g.anchor_gap("c1", "c2") < EPS

    def test_chain_preserves_upstream_gap(self):
        g = SceneGraph()
        for i, z in enumerate([0.0, 3.0, 6.5]):
            g.upsert(make_conveyor(f"c{i}", z=z, length=2.0))
        connect_conveyors({"a_id": "c0", "b_id": "c1"}, g)
        before = g.anchor_gap("c0", "c1")
        connect_conveyors({"a_id": "c1", "b_id": "c2"}, g)
        assert abs(before - g.anchor_gap("c0", "c1")) < EPS

    def test_90_degree_yaw_chain(self):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", x=0.0, z=0.0, yaw=90.0, length=2.0))
        g.upsert(make_conveyor("cb", x=3.0, z=0.0, yaw=90.0, length=2.0))
        connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert g.anchor_gap("ca", "cb") < EPS

    def test_result_contains_position(self):
        g = two_graph()
        result = connect_conveyors({"a_id": "ca", "b_id": "cb"}, g)
        assert "b_position" in result
        assert "x" in result["b_position"]
