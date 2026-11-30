from flask import Flask, jsonify, request
from flask_cors import CORS
from datetime import datetime
from pymongo import MongoClient

app = Flask(__name__)
CORS(app, origins = ["http://localhost:5173"])

servidor = MongoClient("localhost", 27017)
databank = servidor["DailyLog"]
registrosDiarios = databank["Daily Log"]
#caixasAvaliadas = databank.create_collection("Caixas Avaliadas")
registrosDiarios.create_index("data", unique=True)
caixasAvaliadas = databank["Caixas Avaliadas"]

contagensIniciais = {
    "descarte": 0,
    "conserto": 0,
    "uso": 0,
    "total": 0,
}

def obterRegistroDiario(data=None):
    # Extrai somente a data atual e converte para o formato YYYY-MM-DD
    dataHoje = data or datetime.now().date().isoformat()
    registrosDiarios.update_one(
        {"data": dataHoje}, # Tenta encontrar o registro do dia atual
        {"$setOnInsert": {"data": dataHoje, **contagensIniciais}}, # Dados iniciais se não existir
        upsert=True # Cria um novo registro se não existir
    )
    registroDiario = registrosDiarios.find_one({"data": dataHoje})
    
    # Failsafe para adicionar campos ausentes no registro diário
    contagensAusentes = {
        campo: valor
        for campo, valor in contagensIniciais.items()
        if registroDiario.get(campo) is None
    }
    if contagensAusentes:
        registrosDiarios.update_one(
            {"_id": registroDiario["_id"]},
            {"$set": contagensAusentes}
        )
        registroDiario.update(contagensAusentes)
    return registroDiario


obterRegistroDiario()

#Temporário para teste, depois será substituído e/ou removido
buttonPlayPause = False

# Pré estabelecimento da rota, pode ser alterada ou removida no futuro
@app.route('/video')
def video():
    print("Requisição de vídeo para exibição recebida")
    return jsonify({"status": "ok"})

@app.route('/indicadores')
def obterIndicadores():
    registro = obterRegistroDiario()
    return jsonify({
        campo: registro[campo]
        for campo in contagensIniciais
    })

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

    dataHoje = datetime.now().date().isoformat()
    dataHojePrecisa = datetime.now()
    obterRegistroDiario(dataHoje)

    caixasAvaliadas.insert_one(
        {"data": dataHojePrecisa,
        "destino": destino}
    )

    registrosDiarios.update_one(
        {"data": dataHoje},
        {"$inc": {destino: 1, "total": 1}}
    )
    registro = registrosDiarios.find_one({"data": dataHoje})
    return jsonify({
        campo: registro[campo]
        for campo in contagensIniciais
    })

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
    print("Interrompendo")
    return jsonify({"status": "stopped"})

if __name__ == '__main__':
    app.run(port = 8000, debug = True)