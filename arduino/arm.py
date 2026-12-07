from phantomx.robot import PhantomX
from computer_vision.object import Object
from serial import Serial

__arm = PhantomX("COM3")
__serial = Serial(port = 'COM3', baudrate = 9600, timeout = 0.01)

__OBJECT_HEIGHT = 130
__TRASH_HEIGHT = 100

__positions_by_state = {
    "confirmar": (-50, 0, __TRASH_HEIGHT),
    "cancelar": (0, 0, __TRASH_HEIGHT),
    "repetir": (50, 0, __TRASH_HEIGHT),
}

def on_object_detected(object: Object):
    __arm.open_gripper()
    x, y, z = __get_coordinates_in_robot_space(object.rotation_points)
    __arm.move_to(x, y, z)
    __arm.close_gripper()

    __arm.move_to(__positions_by_state[object.qr_code])
    __arm.open_gripper()
    __serial.write("object dropped\n".encode('UTF-8'))


def __get_coordinates_in_robot_space(vectors: list[list[int]]):
    center_x = (vectors[0][0] + vectors[3][0]) / 2
    center_x = (vectors[0][1] + vectors[3][1]) / 2
    # TODO convert to robot space
    return center_x, center_x, __OBJECT_HEIGHT
