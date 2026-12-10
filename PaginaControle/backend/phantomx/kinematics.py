"""Forward and inverse kinematics of the PhantomX Pincher arm.

Coordinate frame ("arm base frame"):
    origin  : bottom of the arm, directly below the shoulder pan axis
    z       : up
    x       : forward (toward the work area in front of the robot)
    y       : to the robot's left
    This is the URDF ``arm_base_link`` frame rotated 180 deg around z
    (x_here = -x_urdf, y_here = -y_urdf).
Units are meters and radians.

Joint angles are the same values MoveIt/ROS used for this robot, so joint
lists recorded with the old ROS scripts can be reused unchanged:
    [shoulder_pan, shoulder_lift, elbow_flex, wrist_flex]

Geometry (taken from phantomx_arm_description/urdf/phantomx_arm.urdf):
    the shoulder, elbow and wrist joints are parallel, so the arm is a
    planar 3-link chain that the pan joint rotates around the z axis.
    Lift/elbow/wrist angles are measured from the vertical; 0 = straight up.

"pitch" is the angle of the gripper relative to the horizontal, measured
toward the outside of the robot:
    pitch =  0      gripper horizontal, pointing away from the base
    pitch = -pi/2   gripper pointing straight down
    pitch = +pi/2   gripper pointing straight up
"""

from math import atan2, acos, cos, sin, hypot, pi, radians, degrees

# --- Geometry (meters) -------------------------------------------------------
SHOULDER_HEIGHT = 0.0605  # arm base -> shoulder lift axis
UPPER_ARM = 0.106         # shoulder lift axis -> elbow axis
FOREARM = 0.106           # elbow axis -> wrist axis
HAND = 0.112              # wrist axis -> gripper_link (end-effector point)

# --- Joint limits (radians)
# For each side, the wider of:
#   - the old ROS limits (phantomx_arm_bringup/config/phantomx_arm.yaml)
#   - the range measured by hand on the real arm with examples/calibrate_limits.py
#     (2026-12-07), minus a 3 degree margin so the servo never pushes on a hard stop.
# To recalibrate: run examples/calibrate_limits.py and edit these numbers.
JOINT_NAMES = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex"]
JOINT_LIMITS = [
    (radians(-140), radians(140)),   # yaml (measured range was inside it)
    (radians(-128.5), radians(126)), # min measured -131.5 deg; max from yaml
    (radians(-139), radians(142.9)), # min from yaml; max measured 145.9 deg
    (radians(-104.2), radians(96)),  # min measured -107.2 deg; max from yaml
]


class UnreachableError(ValueError):
    """Raised when no joint configuration reaches the requested pose."""


def wrap(a):
    """Wrap an angle to (-pi, pi]."""
    while a > pi:
        a -= 2 * pi
    while a <= -pi:
        a += 2 * pi
    return a


def within_limits(joints, tol=1e-9):
    return all(lo - tol <= q <= hi + tol for q, (lo, hi) in zip(joints, JOINT_LIMITS))


def check_limits(joints):
    """Raise ValueError naming the first joint outside its limits."""
    if len(joints) != 4:
        raise ValueError("expected 4 joint angles, got %d" % len(joints))
    for name, q, (lo, hi) in zip(JOINT_NAMES, joints, JOINT_LIMITS):
        if not lo - 1e-9 <= q <= hi + 1e-9:
            raise ValueError(
                "%s = %.3f rad is outside its limits [%.3f, %.3f]" % (name, q, lo, hi))


def forward(joints):
    """Joint angles -> (x, y, z, pitch) of the gripper in the arm base frame."""
    pan, q2, q3, q4 = joints
    a1 = q2
    a2 = q2 + q3
    a3 = q2 + q3 + q4
    # s: signed horizontal distance along the pan direction
    s = UPPER_ARM * sin(a1) + FOREARM * sin(a2) + HAND * sin(a3)
    z = SHOULDER_HEIGHT + UPPER_ARM * cos(a1) + FOREARM * cos(a2) + HAND * cos(a3)
    # minus sign: x points forward, the opposite of the URDF x axis
    x = -s * cos(pan)
    y = -s * sin(pan)
    # gripper direction in the (s, z) plane is (sin a3, cos a3).
    # Pitch is measured toward the outside, i.e. along sign(s).
    outward = 1.0 if s >= 0 else -1.0
    pitch = atan2(cos(a3), outward * sin(a3))
    return x, y, z, pitch


def _planar_ik(r, z, pitch, elbow_sign):
    """Solve the planar chain for an outward distance r >= 0.

    Returns (q2, q3, q4) with angles measured toward the outside, or None.
    """
    # wrist position = target minus the hand vector
    wr = r - HAND * cos(pitch)
    wz = z - HAND * sin(pitch) - SHOULDER_HEIGHT
    d2 = wr * wr + wz * wz
    c3 = (d2 - UPPER_ARM ** 2 - FOREARM ** 2) / (2 * UPPER_ARM * FOREARM)
    if c3 > 1 + 1e-9 or c3 < -1 - 1e-9:
        return None
    c3 = max(-1.0, min(1.0, c3))
    q3 = elbow_sign * acos(c3)
    # angles measured from vertical: atan2(horizontal, vertical)
    q2 = atan2(wr, wz) - atan2(FOREARM * sin(q3), UPPER_ARM + FOREARM * cos(q3))
    a3 = pi / 2 - pitch  # gripper angle from vertical
    q4 = a3 - q2 - q3
    return wrap(q2), wrap(q3), wrap(q4)


def inverse_all(x, y, z, pitch, rejected=None):
    """All joint solutions (within limits) reaching (x, y, z) with this pitch.

    Solutions that reach the point but break a joint limit are appended to
    ``rejected`` (if a list is given), to explain the failure.
    """
    r = hypot(x, y)
    if r < 1e-9:
        pans = [(0.0, 1.0), (pi, -1.0)]  # directly above the base: any pan works
    else:
        base = atan2(-y, -x)  # pan angle that points the arm's +s side at the target
        # reach forward (pan toward target) or backward (pan away, arm leans back)
        pans = [(base, 1.0), (wrap(base + pi), -1.0)]
    out = []
    for pan, side in pans:
        for elbow_sign in (1.0, -1.0):
            sol = _planar_ik(r, z, pitch, elbow_sign)
            if sol is None:
                continue
            joints = [wrap(pan)] + [side * q for q in sol]
            if within_limits(joints):
                out.append(joints)
            elif rejected is not None:
                rejected.append(joints)
    return out


def _limit_reason(rejected):
    """Describe the joint limit that the 'least bad' rejected solution breaks."""
    def excess(j):
        return sum(max(0.0, lo - q, q - hi) for q, (lo, hi) in zip(j, JOINT_LIMITS))
    best = min(rejected, key=excess)
    parts = []
    for name, q, (lo, hi) in zip(JOINT_NAMES, best, JOINT_LIMITS):
        if q < lo or q > hi:
            parts.append("%s would need %.0f deg (limits %.0f..%.0f)"
                         % (name, degrees(q), degrees(lo), degrees(hi)))
    return ", ".join(parts)


def _closest(solutions, current):
    if current is None:
        current = [0.0, 0.0, 0.0, 0.0]
    return min(solutions, key=lambda j: sum((a - b) ** 2 for a, b in zip(j, current)))


def inverse(x, y, z, pitch=None, current=None):
    """(x, y, z[, pitch]) -> joint angles [pan, lift, elbow, wrist].

    pitch=None lets the solver choose the pitch closest to "pointing down"
    that it can reach. Among valid solutions, the one closest to ``current``
    (a joint list) is returned so the arm moves as little as possible.
    Raises UnreachableError if the pose cannot be reached.
    """
    if pitch is not None:
        rejected = []
        sols = inverse_all(x, y, z, pitch, rejected)
        if not sols:
            where = "x=%.3f y=%.3f z=%.3f with pitch=%.2f rad" % (x, y, z, pitch)
            if not rejected:
                raise UnreachableError("cannot reach %s: too far from the shoulder" % where)
            raise UnreachableError("cannot reach %s: %s. Try another pitch, or pitch=None"
                                   % (where, _limit_reason(rejected)))
        return _closest(sols, current)

    # search pitches starting at straight down, moving away in 1 degree steps
    for k in range(0, 181):
        for p in ((-pi / 2 + radians(k)), (-pi / 2 - radians(k))):
            sols = inverse_all(x, y, z, p)
            if sols:
                return _closest(sols, current)
    raise UnreachableError("cannot reach x=%.3f y=%.3f z=%.3f with any pitch" % (x, y, z))
