"""Control the PhantomX Pincher arm through an ArbotiX board, without ROS.

    from phantomx import PhantomX
    robot = PhantomX("/dev/ttyUSB0")     # or PhantomX(simulate=True)
    robot.move_to(0.15, 0.0, 0.05, pitch=-1.57)
"""

from .robot import PhantomX, Pose, HOME
from .kinematics import forward, inverse, UnreachableError

__all__ = ["PhantomX", "Pose", "HOME", "forward", "inverse", "UnreachableError"]
