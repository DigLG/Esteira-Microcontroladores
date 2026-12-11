import os
from math import pi, radians
from threading import Event, Lock
from object import Object
from phantomx.robot import PhantomX

__arm: PhantomX | None = None
__arm_lock = Lock()
__abort_event = Event()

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


def init_arm(port: str | None = None, simulate: bool | None = None) -> PhantomX:
    """Inicializa o PhantomX sob demanda e o posiciona em HOME."""
    global __arm
    with __arm_lock:
        if __arm is None:
            resolved_port = port or os.getenv("PHANTOMX_PORT", "COM21")
            resolved_sim = (
                simulate
                if simulate is not None
                else os.getenv("PHANTOMX_SIMULATE", "0") == "1"
            )
            __arm = PhantomX(port=resolved_port, simulate=resolved_sim)
            __arm.home()
        return __arm


def prepare_for_cycle():
    """Limpa o sinal de interrupcao antes de iniciar ou retomar um ciclo."""
    __abort_event.clear()


def abort_and_go_home():
    """Interrompe o ciclo atual do braco, abre a garra e retorna para HOME."""
    __abort_event.set()
    with __arm_lock:
        if __arm is not None:
            try:
                __arm.open_gripper()
                __arm.home()
            except Exception as error:
                print(f"[arm] Erro ao retornar para HOME no Stop: {error}")


def on_object_detected(object: Object) -> bool:
    """Executa coleta, transporte e retorno a HOME. Retorna False se interrompido por Stop."""
    arm = init_arm()
    with __arm_lock:
        if __abort_event.is_set():
            return False

        arm.open_gripper()
        if __abort_event.is_set():
            arm.home()
            return False

        x, y, z = __get_coordinates_in_robot_space(object.rotation_points)
        arm.move_to(x, y, z)
        if __abort_event.is_set():
            arm.home()
            return False

        arm.close_gripper()
        if __abort_event.is_set():
            arm.open_gripper()
            arm.home()
            return False

        destino = object.qr_code.strip().lower()
        if destino not in __positions_by_state:
            print(f"[arm] Destino desconhecido para QR Code: {object.qr_code!r}")
            arm.open_gripper()
            arm.home()
            return False

        __arm.move_to(x=0.210, y=0.068, z=0.096, pitch=radians(-18.1))
        if __abort_event.is_set():
            arm.open_gripper()
            arm.home()
            return False

        __arm.move_to(0.108, 0.125, 0.179, radians(-0.5))
        if __abort_event.is_set():
            arm.open_gripper()
            arm.home()
            return False

        dest_x, dest_y, dest_z, pitch = __positions_by_state[destino]
        arm.move_to(dest_x, dest_y, dest_z, pitch)
        if __abort_event.is_set():
            arm.open_gripper()
            arm.home()
            return False

        arm.open_gripper()
        arm.home()
        return True


def __get_coordinates_in_robot_space(vectors: list[list[int]]):
    center_px = sum(p[0] for p in vectors) / len(vectors)
    center_py = sum(p[1] for p in vectors) / len(vectors)

    norm_u = (center_px / __IMAGE_WIDTH) - 0.5
    norm_v = (center_py / __IMAGE_HEIGHT) - 0.5

    x = __CAMERA_CENTER_X - norm_v * __CAMERA_HEIGHT_M
    y = __CAMERA_CENTER_Y - norm_u * __CAMERA_WIDTH_M

    return x, y, 0.03


def __rotate_object(object: Object):
    x, y, z = __get_coordinates_in_robot_space(object.rotation_points)

    arm = init_arm()
    arm.open_gripper()
    arm.move_to(x, y, z, pitch=radians(-86.7))  # looking down
    arm.close_gripper()
    arm.move_to(x, y, z, pitch=radians(-7.6))   # looking forward
    arm.open_gripper()
