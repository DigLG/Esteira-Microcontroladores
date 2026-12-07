from phantomx.robot import PhantomX
from computer_vision.object import Object
from serial import Serial
from math import pi

__arm = PhantomX("COM54")
# __serial = Serial(port = 'COM3', baudrate = 9600, timeout = 0.01)

__OBJECT_HEIGHT = 0.1
__TRASH_HEIGHT = 0.1

__GRIP_FACING_FRONT = 0
__GRIP_FACING_DOWN = -pi/2

__positions_by_state = {
    "confirmar": (0.146, 0.117, 0.093, -0.2), # left
    "cancelar": (0.143, 0.008, 0.112, 0.6), # center
    "repetir": (0.149, 0.116, 0.089, 1.7), # right
}

def on_object_detected(object: Object):
    __arm.open_gripper()
    x, y, z = __get_coordinates_in_robot_space(object.rotation_points)
    __arm.move_to(x, y, z)
    __arm.close_gripper()

    x, y, z, pitch = __positions_by_state[object.qr_code]
    __arm.move_to(x, y, z, pitch)
    __arm.open_gripper()
    # __serial.write("object dropped\n".encode('UTF-8'))


def __get_coordinates_in_robot_space(vectors: list[list[int]]):
    center_x = (vectors[0][0] + vectors[3][0]) / 2
    center_y = (vectors[0][1] + vectors[3][1]) / 2
    # TODO convert to robot space
    return 0.3, 0, 0.1, 0


def __rotate_object(object: Object):
    __arm.open_gripper()
    __arm.move_to(x=0.198, y=0.001, z=0.100, pitch=-67.9) # baixo
    __arm.close_gripper()
    __arm.move_to(x=0.230, y=0.008, z=0.111, pitch=-0.5) # frente
    __arm.open_gripper()


def __identify_poses():
    __arm.relax()
    while True: print(__arm.get_pose())


# on_object_detected(Object("repetir", [[0, 0.2], [0, 0], [0, 0], [0.2, 0]], None))
