"""
Tolerance constants and axis conventions for the validation layer.

Tuned for the 24-hour POC scenario (conveyors ~2 m long, parts ~0.15 m).
All distances in metres, angles in degrees.
"""

# ── Spatial tolerances ────────────────────────────────────────────────────────

# Maximum allowed gap between connected conveyor anchor pairs
MAX_ANCHOR_GAP: float = 0.02         # 2 cm

# Maximum allowed overlap between adjacent conveyor bounding boxes (X/Z plane)
MAX_OVERLAP: float = 0.01            # 1 cm

# Maximum allowed Y-axis height difference between adjacent conveyor surfaces
MAX_HEIGHT_DELTA: float = 0.005      # 5 mm

# Maximum allowed rotation deviation from axis-aligned (0°, 90°, 180°, 270°)
# when no explicit yaw was requested
MAX_ROTATION_DRIFT: float = 0.5      # degrees

# Maximum allowed yaw mismatch between two connected conveyors
MAX_CONNECTED_YAW_DELTA: float = 1.0 # degree

# Minimum conveyor surface height above the floor
MIN_CONVEYOR_Y: float = 0.0          # conveyors must not sink below floor

# ── Repair aggressiveness ─────────────────────────────────────────────────────

# Snap will not be applied if the gap is larger than this (too large = not a
# "small error", likely a planning mistake that should be flagged instead)
MAX_REPAIRABLE_GAP: float = 0.5      # 0.5 m

# ── Coordinate conventions ───────────────────────────────────────────────────

# Unity convention: Y is up, X is right, Z is forward
UP_AXIS   = "y"
FORWARD   = "z"
RIGHT     = "x"

# Conveyor anchor offset direction: along local +Z (forward) for output,
# -Z for input.  This is defined in SceneHandlers.cs and make_conveyor().
ANCHOR_FORWARD_AXIS = "z"
