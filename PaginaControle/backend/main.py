import atexit
import os
from time import monotonic, sleep
from flask import Flask, jsonify, request
from flask import Response, stream_with_context
from flask_cors import CORS
from datetime import datetime, timedelta
from threading import Event, Lock, Thread
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from serial import Serial, SerialException

import arm
from object import Object
from computer_vision import (
    get_camera_error,
    get_camera_session,
    get_latest_frame,
    is_camera_session_running,
    on_movement_detected,
    on_object_identified,
    on_object_left_detection_area,
    on_qr_code_detected,
    start_camera,
    stop_camera,
)

app = Flask(__name__)
CORS(app, origins = ["http://localhost:5173"])

servidor = MongoClient("localhost", 27017)
databank = servidor["DailyLog"]
registrosDiarios = databank["Daily Log"]
registrosTotais = databank["Total Log"]
caixasAvaliadas = databank["Caixas Avaliadas"]
inicioBackend = datetime.now()
ultimaHoraPublicada = 0
avaliadasUltimaHora = 0
lockContagemHora = Lock()

contagensIniciais = {
    "descarte": 0,
    "conserto": 0,
    "uso": 0,
    "total": 0,
}

def obterContagensLegadas():
    resultados = registrosDiarios.aggregate([
        {
            "$group": {
                "_id": None,
                **{
                    campo: {"$sum": {"$ifNull": [f"${campo}", 0]}}
                    for campo in contagensIniciais
                },
            }
        }
    ])
    contagens = next(resultados, {})
    return {
        campo: contagens.get(campo, valor)
        for campo, valor in contagensIniciais.items()
    }

def obterRegistroTotal():
    registroTotal = registrosTotais.find_one({"_id": "total"})
    if registroTotal is None:
        registrosTotais.update_one(
            {"_id": "total"},
            {"$setOnInsert": obterContagensLegadas()},
            upsert=True,
        )
        registroTotal = registrosTotais.find_one({"_id": "total"})

    contagensAusentes = {
        campo: valor
        for campo, valor in contagensIniciais.items()
        if registroTotal.get(campo) is None
    }
    if contagensAusentes:
        registrosTotais.update_one(
            {"_id": "total"},
            {"$set": contagensAusentes}
        )
        registroTotal.update(contagensAusentes)
    return registroTotal


def obterAvaliacoesUltimaHora(agora=None):
    global ultimaHoraPublicada, avaliadasUltimaHora

    agora = agora or datetime.now()
    horaConcluida = int((agora - inicioBackend).total_seconds() // 3600)
    if horaConcluida <= 0:
        return 0

    with lockContagemHora:
        if horaConcluida > ultimaHoraPublicada:
            inicioPeriodo = inicioBackend + timedelta(hours=horaConcluida - 1)
            fimPeriodo = inicioBackend + timedelta(hours=horaConcluida)
            avaliadasUltimaHora = caixasAvaliadas.count_documents({
                "data": {
                    "$gte": inicioPeriodo,
                    "$lt": fimPeriodo,
                }
            })
            ultimaHoraPublicada = horaConcluida

        return avaliadasUltimaHora


obterRegistroTotal()

# Estado da linha de producao: "stopped" | "playing" | "paused"
processo_lock = Lock()
processo_status = "stopped"
ciclo_em_andamento = False
objeto_pendente: Object | None = None

# Comunicacao serial com a esteira (Arduino)
CONVEYOR_PORT = os.getenv("CONVEYOR_PORT", "COM7")
CONVEYOR_BAUD = int(os.getenv("CONVEYOR_BAUD", "9600"))
__serial_esteira: Serial | None = None
__serial_lock = Lock()
__serial_stop_event = Event()
__serial_thread: Thread | None = None

ultimaClassificacaoQr = {
    "destino": "Aguardando classificação",
    "instante": None,
}


def conectar_esteira() -> Serial | None:
    global __serial_esteira
    with __serial_lock:
        if __serial_esteira is not None and __serial_esteira.is_open:
            return __serial_esteira
        try:
            __serial_esteira = Serial(port=CONVEYOR_PORT, baudrate=CONVEYOR_BAUD, timeout=0.1)
            sleep(2.0)  # Aguarda reset automatico do Arduino ao abrir porta serial
            print(f"[esteira] Conectada na porta {CONVEYOR_PORT}")
            return __serial_esteira
        except SerialException as error:
            print(f"[esteira] Nao foi possivel conectar em {CONVEYOR_PORT}: {error}")
            __serial_esteira = None
            return None


def enviar_comando_esteira(comando: str) -> bool:
    conexao = conectar_esteira()
    if conexao is None:
        return False
    with __serial_lock:
        try:
            conexao.write(f"{comando.strip()}\n".encode("utf-8"))
            conexao.flush()
            print(f"[esteira] Comando enviado: {comando.strip()}")
            return True
        except SerialException as error:
            print(f"[esteira] Erro ao enviar '{comando}': {error}")
            return False


def _executar_garra(obj: Object):
    try:
        concluido = arm.on_object_detected(obj)
        if concluido:
            print(f"[arm] Objeto ({obj.qr_code}) direcionado com sucesso.")
        else:
            print("[arm] Movimento interrompido por Stop.")
    except Exception as error:
        print(f"[arm] Falha durante operacao da garra: {error}")


def _tratar_evento_esteira(linha: str):
    global ciclo_em_andamento, objeto_pendente

    if not linha:
        return
    print(f"[esteira] {linha}")

    if linha == "EVENT:CHEGOU_CAMERA":
        with processo_lock:
            if processo_status == "stopped":
                return
            ciclo_em_andamento = True
            objeto_pendente = None
        on_movement_detected()

    elif linha == "EVENT:CHEGOU_GARRA":
        with processo_lock:
            if processo_status == "stopped":
                return
            obj = objeto_pendente
            objeto_pendente = None
        if obj is not None:
            Thread(target=_executar_garra, args=(obj,), daemon=True).start()
        else:
            print("[esteira] Caixa chegou na garra sem objeto identificado.")

    elif linha == "EVENT:CICLO_CONCLUIDO":
        with processo_lock:
            ciclo_em_andamento = False
            objeto_pendente = None
        on_object_left_detection_area()


def _loop_leitura_esteira():
    while not __serial_stop_event.is_set():
        conexao = conectar_esteira()
        if conexao is None:
            sleep(2.0)
            continue
        try:
            raw = conexao.readline()
            if raw:
                linha = raw.decode("utf-8", errors="ignore").strip()
                _tratar_evento_esteira(linha)
        except SerialException as error:
            print(f"[esteira] Perda de leitura serial: {error}")
            with __serial_lock:
                if __serial_esteira is not None:
                    try:
                        __serial_esteira.close()
                    except Exception:
                        pass
                    __serial_esteira = None
            sleep(1.0)


def iniciar_listener_esteira():
    global __serial_thread
    if __serial_thread is not None and __serial_thread.is_alive():
        return
    __serial_stop_event.clear()
    __serial_thread = Thread(target=_loop_leitura_esteira, daemon=True)
    __serial_thread.start()


def encerrar_recursos():
    __serial_stop_event.set()
    enviar_comando_esteira("STOP")
    stop_camera()
    with __serial_lock:
        if __serial_esteira is not None and __serial_esteira.is_open:
            __serial_esteira.close()


def registrarClassificacao(destino):
    dataHora = datetime.now()
    caixasAvaliadas.insert_one({
        "data": dataHora,
        "destino": destino,
    })
    registrosTotais.update_one(
        {"_id": "total"},
        {"$inc": {destino: 1, "total": 1}}
    )
    registro = registrosTotais.find_one({"_id": "total"})
    return {
        campo: registro[campo]
        for campo in contagensIniciais
    }


def classificarQrCode(textoQr):
    global ultimaClassificacaoQr
     # Os QR codes que usamos contém as palavras "confirmar", "repetir" ou "cancelar", fiz essa mudança para compatibilização
    destinosPorQr = {
        "confirmar": "uso",
        "repetir": "conserto",
        "cancelar": "descarte",
    }
    rotulosDestinos = {
        "uso": "Uso",
        "conserto": "Conserto",
        "descarte": "Descarte",
    }
    destino = destinosPorQr.get(textoQr.strip().lower())
    if destino is None:
        print(f"QR Code ignorado: texto sem classificação configurada ({textoQr!r})")
        return

    instanteLeitura = int(datetime.now().timestamp() * 1000)
    try:
        registrarClassificacao(destino)
        ultimaClassificacaoQr = {
            "destino": rotulosDestinos[destino],
            "instante": instanteLeitura,
        }
        print(f"QR Code {textoQr!r}: classificação registrada como {destino}.")
    except PyMongoError as error:
        print(f"Erro ao registrar classificação do QR Code {textoQr!r}: {error}")


def tratarObjetoIdentificado(obj: Object):
    global objeto_pendente
    with processo_lock:
        if processo_status == "stopped":
            return
        objeto_pendente = obj
    print(f"[visao] Objeto montado: QR ='{obj.qr_code}, pontos = {obj.rotation_points}")
    # Libera a esteira para levar a caixa da camera ate a garra
    enviar_comando_esteira("OK")


on_qr_code_detected.append(classificarQrCode)
on_object_identified.append(tratarObjetoIdentificado)


@app.route('/video')
def video():
    if not start_camera():
        return jsonify({"erro": get_camera_error()}), 503

    # Vincula esta resposta à sessão atual
    session = get_camera_session()
    limite = monotonic() + 3
    frame = get_latest_frame()
    while frame is None and is_camera_session_running(session) and monotonic() < limite:
        sleep(0.05)
        frame = get_latest_frame()

    if frame is None:
        return jsonify({
            "erro": get_camera_error() or "A câmera não enviou imagens."
        }), 503

    def transmitirFrames():
        while is_camera_session_running(session):
            frameAtual = get_latest_frame()
            if frameAtual is None:
                sleep(0.05)
                continue
            # Envia o frame atual para o cliente
            yield (
                b'--frame\r\n' # b = Formato de bytes, frame = separador de frames
                b'Content-Type: image/jpeg\r\n\r\n' # Informa que é uma imagem jpeg
                + frameAtual # Contem os bytes da imagem
                + b'\r\n' # Informa que terminou o frame
            )

    response = Response(
        stream_with_context(transmitirFrames()),
        mimetype='multipart/x-mixed-replace; boundary=frame', # Informa que é uma transmissão de múltiplos frames
    )
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return response

@app.route('/indicadores')
def obterIndicadores():
    registro = obterRegistroTotal()
    agora = datetime.now()
    ultima = ultimaClassificacaoQr
    destinoAtual = ultima["destino"]
    if (
        ultima["instante"] is None
        or agora.timestamp() * 1000 - ultima["instante"] >= 10000
    ):
        destinoAtual = "Aguardando classificação"

    with processo_lock:
        statusAtual = processo_status
        emCiclo = ciclo_em_andamento

    dados = {
        campo: registro[campo]
        for campo in contagensIniciais
    }
    dados.update({
        "destinoAtual": destinoAtual,
        "ultimaLeituraQr": ultima["instante"],
        "avaliadasUltimaHora": obterAvaliacoesUltimaHora(agora),
        "statusProcesso": statusAtual,
        "cicloEmAndamento": emCiclo,
    })
    return jsonify(dados)

# Rota para classificar o destino de uma máquina, methods POST para receber dados JSON
# Possivelmente será removida e/ou alterada no futuro
@app.route('/classificar', methods=['POST'])
def classificar():
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        return jsonify({"erro": "Envie um objeto JSON com o campo 'destino'."}), 400

    destino = dados.get("destino")
    if destino not in ("uso", "conserto", "descarte"):
        return jsonify({
            "erro": "O destino deve ser 'uso', 'conserto' ou 'descarte'."
        }), 400

    return jsonify(registrarClassificacao(destino))


@app.route('/playpause')
def playpause():
    global processo_status, ciclo_em_andamento

    with processo_lock:
        estado_anterior = processo_status

        if estado_anterior == "playing":
            # Pausa apos concluir o ciclo atual
            # Mantem camera ativa
            processo_status = "paused"
            enviar_comando_esteira("PAUSE")
            print("Pausando apos conclusao do ciclo atual")
            return jsonify({
                "status": "paused",
                "cicloEmAndamento": ciclo_em_andamento,
            })

        # Se estava "stopped" ou "paused" inicia/retoma o processo
        arm.prepare_for_cycle()
        processo_status = "playing"
        ciclo_em_andamento = True

    if estado_anterior == "stopped":
        start_camera()

    enviar_comando_esteira("PLAY")
    print("Iniciando / Continuando")
    return jsonify({
        "status": "playing",
        "cicloEmAndamento": True,
    })


@app.route('/stop')
def stop():
    global processo_status, ciclo_em_andamento, objeto_pendente

    with processo_lock:
        processo_status = "stopped"
        ciclo_em_andamento = False
        objeto_pendente = None

    on_object_left_detection_area()
    enviar_comando_esteira("STOP")
    Thread(target=arm.abort_and_go_home, daemon=True).start()

    if not stop_camera():
        # Informa ao cliente que a câmera ainda não confirmou o encerramento.
        return jsonify({"erro": get_camera_error()}), 503

    print("Interrompendo completamente")
    return jsonify({
        "status": "stopped",
        "cicloEmAndamento": False,
    })


iniciar_listener_esteira()
atexit.register(encerrar_recursos)

if __name__ == '__main__':
    app.run(port = 8000, debug = True, use_reloader = False)