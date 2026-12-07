"""High-level, student-facing interface to the PhantomX Pincher arm."""

import time
from collections import namedtuple
from math import radians, degrees, pi

from . import kinematics as kin
from .arbotix import P_TORQUE_LIMIT_L

Pose = namedtuple("Pose", "x y z pitch")
Pose.__str__ = lambda p: "Pose(x=%.3f, y=%.3f, z=%.3f, pitch=%.1f deg)" % (
    p.x, p.y, p.z, degrees(p.pitch))

# --- Hardware configuration (from phantomx_arm_bringup/config/phantomx_arm.yaml)
ARM_IDS = [1, 2, 3, 4]         # shoulder_pan, shoulder_lift, elbow_flex, wrist_flex
GRIPPER_ID = 5
# Gripper servo travel, measured on the real arm (2026-12-07). The gripper is a
# crank linkage: the fingers are widest near -0.4 rad and close steadily down
# to -2.5 rad. Past -0.4 the linkage starts closing again, so it is the limit.
GRIPPER_LIMITS = (-2.5, -0.4)
GRIPPER_TORQUE = 512           # out of 1023: grip force, also stops it overheating
DISTANCE_PIN = 0               # analog pin of the IR distance sensor

# AX-12: 1024 ticks over 300 degrees, 512 = 0 rad
TICKS = 1024
NEUTRAL = 512
RAD_PER_TICK = radians(300) / TICKS
# AX-12 moving-speed unit: 0.111 rpm
RADPS_PER_SPEED_UNIT = 0.111 * 2 * pi / 60
MAX_SPEED = radians(90)        # rad/s, same limit the ROS config used

HOME = [0.0, 0.0, 0.0, 0.0]    # arm straight up


def angle_to_ticks(angle):
    return int(round(min(TICKS - 1, max(0, NEUTRAL + angle / RAD_PER_TICK))))


def ticks_to_angle(ticks):
    return (ticks - NEUTRAL) * RAD_PER_TICK


class PhantomX:
    """Control the PhantomX arm through an ArbotiX board.

    robot = PhantomX("/dev/ttyUSB0")   # real robot (Windows: "COM3")
    robot = PhantomX(simulate=True)    # no hardware needed

    All angles are in radians, all distances in meters.
    """

    gripper_open_angle = -0.4
    gripper_closed_angle = -2.5   # fully closed; it stops earlier on an object

    def __init__(self, port="/dev/ttyUSB0", simulate=False, speed=0.8, verbose=True):
        """speed: default speed of the fastest joint, in rad/s (max 1.57)."""
        self.simulate = simulate
        self.speed = speed
        self.verbose = verbose
        if simulate:
            self._bus = None
            self._sim_joints = list(HOME)
            self._sim_gripper = self.gripper_open_angle
            self.sim_distance = 0.05  # what distance() returns in simulation (m)
            self._log("simulation mode: no robot connected")
        else:
            from .arbotix import ArbotiX
            self._bus = ArbotiX(port)
            missing = [i for i in ARM_IDS + [GRIPPER_ID] if not self._bus.ping(i)]
            if missing:
                raise RuntimeError(
                    "servos %s do not answer. Is the 12V power supply on?" % missing)
            for i in ARM_IDS + [GRIPPER_ID]:
                self._bus.set_torque(i, True)
            self._log("connected to PhantomX on %s" % port)

    # ------------------------------------------------------------------ utils
    def _log(self, msg):
        if self.verbose:
            print("[phantomx] " + msg)

    def close(self):
        """Close the serial port. The servos keep holding their position."""
        if self._bus is not None:
            self._bus.close()
            self._bus = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---------------------------------------------------------------- reading
    def get_joints(self):
        """Current joint angles [pan, lift, elbow, wrist] in radians."""
        if self.simulate:
            return list(self._sim_joints)
        return [ticks_to_angle(self._bus.get_position(i)) for i in ARM_IDS]

    def get_pose(self):
        """Current gripper pose: Pose(x, y, z, pitch) in the arm base frame."""
        return Pose(*kin.forward(self.get_joints()))

    def get_gripper(self):
        if self.simulate:
            return self._sim_gripper
        return ticks_to_angle(self._bus.get_position(GRIPPER_ID))

    def distance_raw(self):
        """Raw 8-bit value (0-255) of the IR distance sensor."""
        if self.simulate:
            return None
        return self._bus.get_analog(DISTANCE_PIN)

    def distance(self):
        """Distance measured by the IR sensor, in meters (None if out of range).

        Uses the Sharp GP2Y0A21 conversion from the original pick-and-place script.
        """
        if self.simulate:
            return self.sim_distance
        raw = self.distance_raw()
        volts = raw * 5.0 / 255
        denom = volts * 200 - 11
        if denom <= 0:
            return None
        return 2076.0 / denom / 100.0

    def status(self):
        """Voltage and temperature of every servo (for debugging)."""
        if self.simulate:
            return {}
        return {i: {"voltage": self._bus.get_voltage(i),
                    "temperature": self._bus.get_temperature(i)}
                for i in ARM_IDS + [GRIPPER_ID]}

    # ----------------------------------------------------------------- moving
    def move_joints(self, joints, speed=None, wait=True):
        """Move to joint angles [pan, lift, elbow, wrist] (radians).

        All joints start and finish together. A 5th value (the old MoveIt
        gripper_link_joint) is accepted and ignored, so old joint lists work.
        """
        joints = [float(q) for q in list(joints)[:4]]
        kin.check_limits(joints)
        speed = min(speed or self.speed, MAX_SPEED)
        current = self.get_joints()
        deltas = [abs(a - b) for a, b in zip(joints, current)]
        duration = max(deltas) / speed
        if self.simulate:
            self._sim_joints = joints
            return

        items = []
        for sid, target, delta in zip(ARM_IDS, joints, deltas):
            joint_speed = delta / duration if duration > 0 else speed
            # speed 0 means "no limit" on an AX-12, so never send 0
            units = max(1, min(1023, int(round(joint_speed / RADPS_PER_SPEED_UNIT))))
            items.append((sid, angle_to_ticks(target), units))
        self._bus.set_positions_and_speeds(items)
        if wait:
            self._wait(ARM_IDS, timeout=duration * 2 + 2.0)
            self._correct(joints)
            err = max(abs(a - b) for a, b in zip(self.get_joints(), joints))
            if err > radians(5):
                self._log("warning: arm stopped %.1f deg away from the target "
                          "(blocked or overloaded?)" % degrees(err))

    def move_to(self, x, y, z, pitch=None, speed=None, wait=True):
        """Move the gripper to (x, y, z) in meters.

        pitch: gripper angle from horizontal in radians (-pi/2 = pointing down).
               None lets the robot pick a reachable pitch, preferring "down".
        Raises kinematics.UnreachableError if the pose cannot be reached.
        """
        joints = kin.inverse(x, y, z, pitch, current=self.get_joints())
        self.move_joints(joints, speed=speed, wait=wait)

    def move_relative(self, dx=0.0, dy=0.0, dz=0.0, dpitch=0.0, speed=None, wait=True):
        """Move the gripper by an offset, keeping its pitch (unless dpitch is given)."""
        p = self.get_pose()
        self.move_to(p.x + dx, p.y + dy, p.z + dz, p.pitch + dpitch, speed=speed, wait=wait)

    def can_reach(self, x, y, z, pitch=None):
        """True if (x, y, z) (with this pitch, if given) is reachable."""
        try:
            kin.inverse(x, y, z, pitch)
            return True
        except kin.UnreachableError:
            return False

    def home(self, speed=None):
        """Arm straight up."""
        self.move_joints(HOME, speed=speed)

    def _correct(self, joints, passes=2):
        """Compensate for gravity sag.

        AX-12 servos stop a little short of the goal when they carry a load,
        so the gripper ends up a few mm too low. Read where each joint stopped
        and send the goal again, shifted by that error.
        """
        command = list(joints)
        for _ in range(passes):
            actual = self.get_joints()
            errors = [t - a for t, a in zip(joints, actual)]
            if max(abs(e) for e in errors) < 1.5 * RAD_PER_TICK:
                return
            items = []
            for k, (sid, e) in enumerate(zip(ARM_IDS, errors)):
                # limit the shift so a blocked joint is not pushed hard
                command[k] += max(-radians(4), min(radians(4), e))
                items.append((sid, angle_to_ticks(command[k]), 40))
            self._bus.set_positions_and_speeds(items)
            self._wait(ARM_IDS, timeout=1.5)

    def _wait(self, ids, timeout):
        time.sleep(0.1)  # let the servos start moving
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not any(self._bus.is_moving(i) for i in ids):
                return
            time.sleep(0.02)
        self._log("warning: timed out waiting for the move to finish")

    # ---------------------------------------------------------------- gripper
    def set_gripper(self, angle, wait=True):
        """Gripper servo angle in radians: -0.4 = open ... -2.5 = closed."""
        lo, hi = GRIPPER_LIMITS
        if not lo <= angle <= hi:
            raise ValueError("gripper angle %.2f outside [%.2f, %.2f]" % (angle, lo, hi))
        if self.simulate:
            self._sim_gripper = angle
            return
        self._bus.write(GRIPPER_ID, P_TORQUE_LIMIT_L, [GRIPPER_TORQUE & 0xFF, GRIPPER_TORQUE >> 8])
        self._bus.set_speed(GRIPPER_ID, 200)
        self._bus.set_position(GRIPPER_ID, angle_to_ticks(angle))
        if wait:
            # when it grabs an object the servo stalls and keeps "moving", so
            # a fixed delay is more reliable than waiting for it to stop
            time.sleep(1.5)

    def open_gripper(self):
        self.set_gripper(self.gripper_open_angle)

    def close_gripper(self):
        self.set_gripper(self.gripper_closed_angle)

    # ----------------------------------------------------------------- torque
    def relax(self):
        """Turn off the motors so you can move the arm by hand.

        Hold the arm first: it falls when the torque goes off!
        """
        if not self.simulate:
            for i in ARM_IDS + [GRIPPER_ID]:
                self._bus.set_torque(i, False)

    def stiffen(self):
        """Turn the motors back on (they hold their current position)."""
        if not self.simulate:
            for i in ARM_IDS + [GRIPPER_ID]:
                self._bus.set_position(i, self._bus.get_position(i))
                self._bus.set_torque(i, True)

    # ------------------------------------------------------------------- plot
    def plot(self, joints=None, ax=None, show=True):
        """Draw the arm as a 3D stick figure (needs matplotlib)."""
        import matplotlib.pyplot as plt
        from math import sin, cos
        q = joints if joints is not None else self.get_joints()
        pan, a = q[0], 0.0
        pts, s, z = [(0, 0, 0), (0, 0, kin.SHOULDER_HEIGHT)], 0.0, kin.SHOULDER_HEIGHT
        for qi, L in zip(q[1:], (kin.UPPER_ARM, kin.FOREARM, kin.HAND)):
            a += qi
            s += L * sin(a)
            z += L * cos(a)
            pts.append((-s * cos(pan), -s * sin(pan), z))
        if ax is None:
            ax = plt.figure().add_subplot(projection="3d")
        xs, ys, zs = zip(*pts)
        ax.plot(xs, ys, zs, "-o", lw=3)
        lim = 0.35
        ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim); ax.set_zlim(-0.05, 0.45)
        ax.set_xlabel("x"); ax.set_ylabel("y"); ax.set_zlabel("z")
        if show:
            plt.show()
        return ax
