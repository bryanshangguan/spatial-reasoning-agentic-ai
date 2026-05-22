"""
Tests for validation checks and repair strategies.

Covers (merged from test_validation_rules + test_repair_snap):
  check_alignment  — gap detection, clean after connect
  check_rotation   — yaw drift, non-zero pitch
  check_height     — height mismatch, below floor
  check_group_integrity — direct child op, clean when root op

  snap_to_anchor   — closes gap, noop when too large
  axis_align       — yaw snapped to nearest 90°, pitch zeroed
  raise_to_floor   — y corrected, noop when already correct
  regroup          — clears direct-transform flag
"""
from __future__ import annotations

import pytest

from agent.scene.graph import SceneGraph
from agent.scene.primitives import BBox, ObjectType, Pose, SceneObject, Vec3
from agent.scene.serialization import make_conveyor, make_floor
from agent.tools import connect_conveyors
from agent.validation.checks import (
    Issue, Severity,
    check_alignment,
    check_group_integrity,
    check_height,
    check_rotation,
)
from agent.validation.repair import (
    snap_to_anchor,
    _repair_axis_align,
    _repair_raise_to_floor,
    _repair_regroup,
)


# ── helpers ───────────────────────────────────────────────────────────────────

def connected_chain(n: int = 3) -> SceneGraph:
    g = SceneGraph()
    for i in range(n):
        g.upsert(make_conveyor(f"c{i}", z=float(i) * 2.5, length=2.0))
    for i in range(n - 1):
        connect_conveyors({"a_id": f"c{i}", "b_id": f"c{i+1}"}, g)
    return g


# ── check_alignment ───────────────────────────────────────────────────────────

class TestCheckAlignment:
    def test_no_issues_when_connected(self):
        assert check_alignment(connected_chain(3)) == []

    def test_gap_detected(self):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0, length=2.0))
        g.upsert(make_conveyor("cb", z=4.0, length=2.0))
        issues = check_alignment(g)
        assert any("ca" in i.description and "cb" in i.description for i in issues)

    def test_single_conveyor_no_issues(self):
        g = SceneGraph()
        g.upsert(make_conveyor("c0", z=1.0))
        assert check_alignment(g) == []


# ── check_rotation ────────────────────────────────────────────────────────────

class TestCheckRotation:
    def test_no_issues_when_aligned(self):
        assert check_rotation(connected_chain(3)) == []

    def test_yaw_drift_detected(self):
        g = connected_chain(3)
        g.get("c1").pose.rotation.y = 5.0
        issues = check_rotation(g)
        assert any("c1" in i.description for i in issues)

    def test_nonzero_pitch_detected(self):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=1.0))
        g.get("ca").pose.rotation.x = 3.0
        issues = check_rotation(g)
        assert any("pitch" in i.description.lower() for i in issues)


# ── check_height ──────────────────────────────────────────────────────────────

class TestCheckHeight:
    def test_no_issues_same_height(self):
        assert check_height(connected_chain(3)) == []

    def test_below_floor_detected(self):
        g = connected_chain(3)
        g.get("c1").pose.position.y = -0.05
        issues = check_height(g)
        assert any("c1" in i.description for i in issues)

    def test_top_surface_mismatch_detected(self):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0, height=0.2))
        g.upsert(make_conveyor("cb", z=3.0, height=0.2))
        g.get("cb").pose.position.y = 0.3
        if g.get("cb").bbox:
            g.get("cb").bbox = BBox(
                min=Vec3(x=-0.25, y=0.3, z=2.0),
                max=Vec3(x= 0.25, y=0.5, z=4.0),
            )
        assert len(check_height(g)) > 0


# ── check_group_integrity ─────────────────────────────────────────────────────

class TestCheckGroupIntegrity:
    def test_no_issues_when_root_op(self):
        g = connected_chain(2)
        root = SceneObject(id="grp", type=ObjectType.group, pose=Pose(), members=["c0", "c1"])
        g.get("c0").parent = "grp"
        g.get("c1").parent = "grp"
        g.upsert(root)
        g.record_transform_op("grp", "move")
        assert check_group_integrity(g) == []

    def test_child_direct_op_detected(self):
        g = connected_chain(2)
        root = SceneObject(id="grp", type=ObjectType.group, pose=Pose(), members=["c0", "c1"])
        g.get("c0").parent = "grp"
        g.get("c1").parent = "grp"
        g.upsert(root)
        g.record_transform_op("c0", "move")
        issues = check_group_integrity(g)
        assert len(issues) == 1
        assert "c0" in issues[0].description
        assert issues[0].severity == Severity.ERROR


# ── snap_to_anchor ────────────────────────────────────────────────────────────

class TestSnapToAnchor:
    def _gapped(self, gap: float) -> SceneGraph:
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0, length=2.0))
        g.upsert(make_conveyor("cb", z=2.0 + gap, length=2.0))
        return g

    def test_snap_closes_gap(self):
        g = self._gapped(0.3)
        snap_to_anchor("ca", "cb", g)
        assert g.anchor_gap("ca", "cb") < 1e-6

    def test_snap_returns_message(self):
        g = self._gapped(0.1)
        msg = snap_to_anchor("ca", "cb", g)
        assert msg is not None and "snap_to_anchor" in msg

    def test_snap_none_when_too_large(self):
        g = self._gapped(10.0)
        assert snap_to_anchor("ca", "cb", g) is None

    def test_clean_after_snap(self):
        g = self._gapped(0.4)
        snap_to_anchor("ca", "cb", g)
        assert check_alignment(g) == []


# ── axis_align ────────────────────────────────────────────────────────────────

class TestAxisAlign:
    def _drifted(self, yaw: float):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0))
        g.get("ca").pose.rotation.y = yaw
        issue = Issue(check="check_rotation", severity=Severity.ERROR,
                      description="yaw drift", object_ids=["ca"], repair_hint="axis_align")
        return g, issue

    def test_yaw_snapped_to_nearest_90(self):
        g, issue = self._drifted(3.5)
        _repair_axis_align(issue, g)
        assert abs(g.get("ca").pose.rotation.y) < 0.001

    def test_large_yaw_snapped(self):
        g, issue = self._drifted(92.0)
        _repair_axis_align(issue, g)
        assert abs(g.get("ca").pose.rotation.y - 90.0) < 0.001

    def test_pitch_zeroed(self):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0))
        g.get("ca").pose.rotation.x = 5.0
        issue = Issue(check="check_rotation", severity=Severity.ERROR,
                      description="pitch", object_ids=["ca"], repair_hint="axis_align")
        _repair_axis_align(issue, g)
        assert abs(g.get("ca").pose.rotation.x) < 0.001

    def test_clean_after_repair(self):
        g, issue = self._drifted(2.0)
        _repair_axis_align(issue, g)
        assert check_rotation(g) == []


# ── raise_to_floor ────────────────────────────────────────────────────────────

class TestRaiseToFloor:
    def _sunken(self, y: float):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0, height=0.2))
        g.get("ca").pose.position.y = y
        issue = Issue(check="check_height", severity=Severity.ERROR,
                      description="below floor", object_ids=["ca"], repair_hint="raise_to_floor")
        return g, issue

    def test_raise_to_correct_y(self):
        g, issue = self._sunken(-0.05)
        _repair_raise_to_floor(issue, g)
        assert abs(g.get("ca").pose.position.y - 0.1) < 1e-6

    def test_noop_when_already_correct(self):
        g, issue = self._sunken(0.1)
        assert _repair_raise_to_floor(issue, g) is None


# ── regroup ───────────────────────────────────────────────────────────────────

class TestRegroup:
    def _group_with_child_op(self):
        g = SceneGraph()
        g.upsert(make_conveyor("ca", z=0.0))
        g.upsert(make_conveyor("cb", z=2.0))
        root = SceneObject(id="grp", type=ObjectType.group, pose=Pose(), members=["ca", "cb"])
        g.get("ca").parent = "grp"
        g.get("cb").parent = "grp"
        g.upsert(root)
        g.record_transform_op("ca", "move")
        issue = Issue(check="check_group_integrity", severity=Severity.ERROR,
                      description="child direct move", object_ids=["ca", "grp"], repair_hint="regroup")
        return g, issue

    def test_regroup_clears_flag(self):
        g, issue = self._group_with_child_op()
        msg = _repair_regroup(issue, g)
        assert msg is not None
        assert check_group_integrity(g) == []
