import atexit
from time import monotonic, sleep
from flask import Flask, jsonify, request
from flask import Response, stream_with_context
from flask_cors import CORS
from datetime import datetime, timedelta
from threading import Lock
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from computer_vision import (
    get_camera_error,
    get_camera_session,
    get_latest_frame,
    is_camera_session_running,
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

#Temporário para teste, depois será substituído e/ou removido
buttonPlayPause = False
ultimaClassificacaoQr = {
    "destino": "Aguardando classificação",
    "instante": None,
}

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

# Obtem a lista de callbacks para QR codes detectados e adiciona a função de classificação
on_qr_code_detected.append(classificarQrCode)


@app.route('/video')
def video():
    if not start_camera():
        return jsonify({"erro": get_camera_error()}), 503
    # Vincula esta resposta à sessão atual
    session = get_camera_session()
    # Aguarda até que a câmera envie o primeiro frame ou até que a sessão seja encerrada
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
    # cria uma resposta HTTP
    response = Response(
        stream_with_context(transmitirFrames()),
        mimetype='multipart/x-mixed-replace; boundary=frame', # Informa que é uma transmissão de múltiplos frames
    )
    # Impede o navegador de utilizar uma transmissão antiga em cache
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

    dados = {
        campo: registro[campo]
        for campo in contagensIniciais
    }
    dados.update({
        "destinoAtual": destinoAtual,
        "ultimaLeituraQr": ultima["instante"],
        "avaliadasUltimaHora": obterAvaliacoesUltimaHora(agora),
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
    global buttonPlayPause
    if buttonPlayPause:
        buttonPlayPause = False
        print("Pausado")
        return jsonify({"status": "paused"})
    else:
        buttonPlayPause = True
        print("Continuando")
        return jsonify({"status": "playing"})

@app.route('/stop')
def stop():
    global buttonPlayPause
    buttonPlayPause = False
    if not stop_camera():
        # Informa ao cliente que a câmera ainda não confirmou o encerramento.
        return jsonify({"erro": get_camera_error()}), 503
    print("Interrompendo")
    return jsonify({"status": "stopped"})

# Registra a função de encerramento da câmera para ser chamada quando o programa terminar
atexit.register(stop_camera)

if __name__ == '__main__':
    app.run(port = 8000, debug = True, use_reloader = False)
