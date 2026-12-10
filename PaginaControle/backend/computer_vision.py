__DEBUG = False

from object import Object
from threading import Event, Lock, Thread
from time import monotonic, sleep
from cv2 import (
    VideoCapture,
    QRCodeDetector,
    COLOR_BGR2HSV,
    RETR_TREE,
    CHAIN_APPROX_SIMPLE,
    cvtColor,
    inRange,
    findContours,
    minAreaRect,
    boxPoints,
    imencode,
    imshow,
    drawContours,
    waitKey,
    destroyAllWindows,
)
from numpy import int32

picture_delay_seconds: float = 0.05

object_color_range_hsv = (
    (18, 90, 90),
    (35, 255, 255),
)

object_min_area = 11000

__qr_code_detector = QRCodeDetector()
__camera_capture = None
__camera_thread = None
__camera_running = Event()
# Identifica cada execução para que fluxos antigos não acompanhem uma câmera reiniciada
__camera_session = 0
__camera_state_lock = Lock()
__latest_frame_lock = Lock()
__latest_frame: bytes | None = None
__camera_error: str | None = None

on_object_identified: list[callable] = []
'''
Adicione funções nessa lista para ativarem quando um objeto for identificado (qr code e rotação).
As funções tem um parâmetro com o objeto identificado.
'''

__should_look_for_object: bool = False
__identified_objects: list[Object] = []
__last_identified_qr_code: str = None
__last_identified_rotation: list[list[int]] = None
__active_qr_code: str | None = None # Mantém o último QR code identificado
__qr_code_missing_since: float | None = None # Mantém o tempo desde que o QR code foi perdido
qr_code_reset_delay_seconds = 0.75 # Tempo em segundos para considerar que o QR code foi perdido e resetar o estado
on_qr_code_detected: list[callable] = [] # Lista de funções a serem chamadas quando um QR code for detectado


def get_last_identified_object() -> Object | None:
    if len(__identified_objects) == 0:
        return None
    return __identified_objects.pop()


def get_last_identified_rotation() -> list[list[int]] | None:
    return __last_identified_rotation


def on_movement_detected():
    global __should_look_for_object, __last_identified_qr_code, __last_identified_rotation
    global __active_qr_code, __qr_code_missing_since
    # Permitir uma nova detecção

    __active_qr_code = None
    __qr_code_missing_since = None
    __last_identified_qr_code = None
    __last_identified_rotation = None
    __should_look_for_object = True

def on_object_left_detection_area():
    global __should_look_for_object, __last_identified_qr_code, __last_identified_rotation
    global __active_qr_code, __qr_code_missing_since
    __should_look_for_object = False
    # Permitir uma nova detecção
    __active_qr_code = None
    __qr_code_missing_since = None
    __last_identified_qr_code = None
    __last_identified_rotation = None
    

def __look_for_qr_code(image) -> str | None:
    data, _, _ = __qr_code_detector.detectAndDecode(image)
    return data if data != '' else None


def __look_for_object(image) -> list[list[int]] | None:
    hsv = cvtColor(image, COLOR_BGR2HSV)
    filtered_image = inRange(hsv, object_color_range_hsv[0], object_color_range_hsv[1])
    contours, _ = findContours(filtered_image, RETR_TREE, CHAIN_APPROX_SIMPLE)

    for contour in contours:
        rect = minAreaRect(contour)
        _, (width, height), angle = rect

        if width * height > object_min_area:
            box = boxPoints(rect)
            if __DEBUG:
                print(f'Area: {width * height}')
                print(f'Angulo: {angle}')
                imshow('Imagem filtrada', filtered_image)
                drawContours(image, int32([box]), 0, color=(0, 0, 255), thickness=2)
                imshow('Objeto identificado', image)

            return [[int(x), int(y)] for x, y in box]

    return None


# Cada thread usa seu próprio sinal para encerrar
def __capture_frames(capture, running_event, session):
    global __camera_error, __latest_frame
    global __last_identified_qr_code, __last_identified_rotation
    global __should_look_for_object
    global __active_qr_code, __qr_code_missing_since

    # Captura frames da câmera, detecta QR codes e objetos, chama funções de callback e atualiza o último frame
    try:
        while running_event.is_set():
            success, image = capture.read()
            if not success or image is None:
                __camera_error = 'Falha ao capturar imagem da câmera.'
                break
            # Detecta QR code e objeto apenas se necessário
            if __DEBUG or __should_look_for_object:
                #print(f"Buscando qr code? = {__should_look_for_object}")
                qr_code = __look_for_qr_code(image)
                if qr_code is not None:
                    __qr_code_missing_since = None
                    if qr_code != __active_qr_code:
                        __active_qr_code = qr_code
                        for function in on_qr_code_detected:
                            function(qr_code)
                        if __DEBUG:
                            print(f'QR Code: {qr_code}')
                    if __last_identified_qr_code is None:
                        __last_identified_qr_code = qr_code
                elif __active_qr_code is not None:
                    if __qr_code_missing_since is None:
                        __qr_code_missing_since = monotonic()
                    elif monotonic() - __qr_code_missing_since >= qr_code_reset_delay_seconds:
                        __active_qr_code = None
                        __qr_code_missing_since = None
                        __last_identified_qr_code = None

                if __last_identified_rotation is None:
                    __last_identified_rotation = __look_for_object(image)
                    print(image.shape)
                    if __DEBUG and __last_identified_rotation is not None:
                        print(f'Pontos: {__last_identified_rotation}')

                if (
                    __last_identified_qr_code is not None
                    and __last_identified_rotation is not None
                ):
                    identified_object = Object(
                        __last_identified_qr_code,
                        __last_identified_rotation,
                        image,
                    )

                    for function in on_object_identified:
                        function(identified_object)
                    __identified_objects.append(identified_object)

                    __should_look_for_object = False
                    __last_identified_qr_code = None
                    __last_identified_rotation = None

            if __DEBUG:
                imshow('Camera', image)
                if waitKey(1) & 0xFF == ord('q'):
                    break

            # Codifica a imagem em JPEG para envio ao cliente
            encoded, frame = imencode('.jpg', image)
            if encoded:
                with __latest_frame_lock:
                    __latest_frame = frame.tobytes()
            else:
                __camera_error = 'Falha ao codificar imagem da câmera.'

            sleep(picture_delay_seconds)
    finally:
        capture.release()
        if __DEBUG:
            destroyAllWindows()
        running_event.clear()
        if __camera_session == session:
            __camera_running.clear()

# Função para iniciar a captura da câmera
def start_camera() -> bool:
    global __camera_capture, __camera_thread, __camera_error
    global __camera_running, __camera_session, __latest_frame
    global __active_qr_code, __qr_code_missing_since
    global __last_identified_qr_code, __last_identified_rotation

    with __camera_state_lock:
        if __camera_thread is not None and __camera_thread.is_alive():
            if __camera_running.is_set():
                return True
            # Aguarda a liberação anterior antes de tentar abrir
            __camera_thread.join(timeout=3)
            if __camera_thread.is_alive():
                __camera_error = 'A captura anterior ainda está encerrando.'
                return False

        __camera_thread = None
        __camera_capture = None

        capture = VideoCapture(0)
        if not capture.isOpened():
            capture.release()
            __camera_error = 'Não foi possível abrir a câmera (índice 0).'
            return False

        __camera_capture = capture
        __camera_error = None
        with __latest_frame_lock:
            __latest_frame = None
        __active_qr_code = None
        __qr_code_missing_since = None
        __last_identified_qr_code = None
        __last_identified_rotation = None
        
        # Associa a nova thread a uma sessão e a um sinal de execução únicos
        __camera_session += 1
        session = __camera_session
        running_event = Event()
        running_event.set()
        __camera_running = running_event
        __camera_thread = Thread(
            target=__capture_frames,
            args=(capture, running_event, session),
            daemon=True, # Mantém a thread em segundo plano para que o programa possa encerrar sem aguardar
        )
        __camera_thread.start()
        return True

# Expõe o último frame ao cliente
def get_latest_frame() -> bytes | None:
    with __latest_frame_lock:
        return __latest_frame


def get_camera_error() -> str | None:
    return __camera_error

# Estado da câmera
def is_camera_running() -> bool:
    return __camera_running.is_set()


def get_camera_session() -> int:
    return __camera_session


def is_camera_session_running(session: int) -> bool:
    # Retorna falso para clientes conectados a uma sessão encerrada ou substituída
    return session == __camera_session and __camera_running.is_set()


def stop_camera() -> bool:
    global __camera_capture, __camera_thread, __camera_error
    global __should_look_for_object

    with __camera_state_lock:
        __should_look_for_object = False # Evita detecções durante encerramento
        __camera_running.clear()
        capture = __camera_capture
        thread = __camera_thread
        if capture is not None:
            # Liberar antes de aguardar pode desbloquear uma leitura pendente da câmera
            capture.release()
        if thread is not None:
            thread.join(timeout=3)
            if thread.is_alive():
                __camera_error = 'A câmera não encerrou a captura dentro do prazo.'
                return False
        __camera_thread = None
        __camera_capture = None
        with __latest_frame_lock:
            __latest_frame = None
        return True


if __name__ == '__main__':
    __DEBUG = True
    if not start_camera():
        raise RuntimeError(get_camera_error())
    try:
        while is_camera_running():
            sleep(0.1)
    except KeyboardInterrupt:
        stop_camera()
