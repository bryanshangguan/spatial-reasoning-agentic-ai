"""
agent — domain-specific MCP-style agent for 3D conveyor-line assembly.

Sub-packages
------------
scene         — SceneGraph, primitives, serialization
unity_bridge  — TCP/JSON socket client to the Unity MCPBridgeServer
tools         — MCP-style tool registry + domain tools (place, connect, group, …)
validation    — Spatial checks (alignment, gap/overlap, rotation, group integrity)
                and repair strategies (snap, axis-align, raise-to-floor, regroup)
planner       — 2D top-down layout planner + anchor-chain constraint graph
"""
