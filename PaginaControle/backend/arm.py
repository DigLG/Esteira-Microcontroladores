import os
from math import pi
from threading import Event, Lock
from object import Object
from phantomx.robot import PhantomX

__arm: PhantomX | None = None
__arm_lock = Lock()
__abort_event = Event()

__OBJECT_HEIGHT = 0.1
__TRASH_HEIGHT = 0.1

__GRIP_FACING_FRONT = 0
__GRIP_FACING_DOWN = -pi / 2

__positions_by_state = {
    "confirmar": (0.146, 0.117, 0.093, -0.2),  # uso
    "cancelar": (0.143, 0.008, 0.112, 0.6),   # descarte
    "repetir": (0.149, 0.116, 0.089, 1.7),    # conserto
}


def init_arm(port: str | None = None, simulate: bool | None = None) -> PhantomX:
    """Inicializa o PhantomX sob demanda e o posiciona em HOME."""
    global __arm
    with __arm_lock:
        if __arm is None:
            resolved_port = port or os.getenv("PHANTOMX_PORT", "COM54")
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
    center_x = (vectors[0][0] + vectors[3][0]) / 2
    center_y = (vectors[0][1] + vectors[3][1]) / 2
    # TODO convert to robot space
    return 0.3, 0, 0.1


def __rotate_object(object: Object):
    arm = init_arm()
    arm.open_gripper()
    arm.move_to(x=0.198, y=0.001, z=0.100, pitch=-67.9)  # baixo
    arm.close_gripper()
    arm.move_to(x=0.230, y=0.008, z=0.111, pitch=-0.5)   # frente
    arm.open_gripper()


def __identify_poses():
    arm = init_arm()
    arm.relax()
    while True:
        print(arm.get_pose())