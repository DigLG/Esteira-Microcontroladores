from phantomx.robot import PhantomX
from computer_vision.object import Object
from serial import Serial
from math import pi, radians

__arm = PhantomX("COM54")
# __serial = Serial(port = 'COM3', baudrate = 9600, timeout = 0.01)

__CAMERA_CENTER_X = 0.256
__CAMERA_CENTER_Y = -0.009
__CAMERA_WIDTH_M = 0.15
__CAMERA_HEIGHT_M = 0.11

__IMAGE_HEIGHT = 480
__IMAGE_WIDTH = 540

__positions_by_state = {
    "confirmar": (0.060, 0.150, -0.051, radians(-81.4)),
    "cancelar": (-0.092, 0.082, -0.045, radians(-90.5)),
    "repetir": (-0.060, 0.17, -0.03, radians(-89.9)),
}

def on_object_detected(object: Object):
    __arm.open_gripper()
    x, y, z, pitch = __get_coordinates_in_robot_space(object.rotation_points)
    __arm.move_to(x, y, z, pitch)
    __arm.close_gripper()

    __arm.move_to(x=0.210, y=0.068, z=0.096, pitch=radians(-18.1))
    __arm.move_to(0.108, 0.125, 0.179, radians(-0.5))

    x, y, z, pitch = __positions_by_state[object.qr_code]
    __arm.move_to(x, y, z, pitch)
    __arm.open_gripper()
    # __serial.write("object dropped\n".encode('UTF-8'))


def __get_coordinates_in_robot_space(vectors: list[list[int]]):
    center_px = sum(p[0] for p in vectors) / len(vectors)
    center_py = sum(p[1] for p in vectors) / len(vectors)

    norm_u = (center_px / __IMAGE_WIDTH) - 0.5
    norm_v = (center_py / __IMAGE_HEIGHT) - 0.5

    x = __CAMERA_CENTER_X - norm_v * __CAMERA_HEIGHT_M
    y = __CAMERA_CENTER_Y - norm_u * __CAMERA_WIDTH_M

    return x, y, 0.03, None


def __rotate_object(object: Object):
    x, y, z, pitch = __get_coordinates_in_robot_space(object.rotation_points)

    __arm.open_gripper()
    __arm.move_to(x, y, z, pitch=radians(-86.7)) # baixo
    __arm.close_gripper()
    __arm.move_to(x, y, z, pitch=radians(-7.6)) # frente
    __arm.open_gripper()


def __identify_poses():
    __arm.open_gripper()
    __arm.relax()
    while True: print(__arm.get_pose())


# object = Object("confirmar", [[362, 290], [244, 246], [297, 107], [414, 152]], None)
