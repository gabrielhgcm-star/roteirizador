from flask import Flask, render_template, request, redirect, jsonify, flash
import sqlite3
import requests

app = Flask(__name__)
app.secret_key = "chave_secreta_tcc"

EMPRESA = {
    "nome": "Empresa",
    "lat": -20.0162,
    "lon": -45.9764
}

# =============================
# BANCO
# =============================

def conectar():
    return sqlite3.connect("banco.db")


def criar_banco():
    with conectar() as conn:
        c = conn.cursor()

        c.execute("""
        CREATE TABLE IF NOT EXISTS entregadores(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT
        )
        """)

        c.execute("""
        CREATE TABLE IF NOT EXISTS entregas(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            endereco TEXT,
            lat REAL,
            lon REAL,
            entregador_id INTEGER
        )
        """)

criar_banco()

# =============================
# OSRM - MATRIZ
# =============================

def matriz_distancias(pontos):
    try:
        coords = ";".join([f"{p['lon']},{p['lat']}" for p in pontos])
        url = f"http://router.project-osrm.org/table/v1/driving/{coords}"

        r = requests.get(url, timeout=10)
        dados = r.json()

        if dados["code"] != "Ok":
            return None

        return dados["distances"]

    except:
        return None

# =============================
# OSRM - GEOMETRIA
# =============================

def geometria_rota(pontos):
    try:
        if len(pontos) < 2:
            return None

        coords = ";".join([f"{p['lon']},{p['lat']}" for p in pontos])
        url = f"http://router.project-osrm.org/route/v1/driving/{coords}?overview=full&geometries=geojson"

        r = requests.get(url, timeout=10)
        dados = r.json()

        if dados["code"] != "Ok":
            return None

        return dados["routes"][0]["geometry"]

    except:
        return None

# =============================
# TSP
# =============================

def tsp(entregas):

    if not entregas:
        return []

    pontos = [{
        "lat": EMPRESA["lat"],
        "lon": EMPRESA["lon"],
        "endereco": "Empresa"
    }] + entregas

    matriz = matriz_distancias(pontos)

    if matriz is None:
        return entregas

    n = len(pontos)
    visitado = [False] * n

    rota_idx = [0]
    visitado[0] = True
    atual = 0

    for _ in range(n - 1):
        proximo = None
        menor = float("inf")

        for j in range(n):
            if not visitado[j] and matriz[atual][j] < menor:
                menor = matriz[atual][j]
                proximo = j

        if proximo is None:
            break

        visitado[proximo] = True
        rota_idx.append(proximo)
        atual = proximo

    rota_idx.append(0)

    return [pontos[i] for i in rota_idx]

# =============================
# ROTAS
# =============================

@app.route("/")
def index():
    with conectar() as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM entregadores")
        entregadores = c.fetchall()

        c.execute("SELECT * FROM entregas")
        entregas = c.fetchall()

    return render_template(
        "index.html",
        entregadores=entregadores,
        entregas=entregas,
        empresa=EMPRESA
    )

# =============================
# API MAPA
# =============================

@app.route("/dados_mapa")
def dados_mapa():

    with conectar() as conn:
        c = conn.cursor()
        c.execute("SELECT id, endereco, lat, lon FROM entregas")
        dados = c.fetchall()

    pontos = [{
        "id": e[0],
        "endereco": e[1],
        "lat": e[2],
        "lon": e[3]
    } for e in dados]

    rota = tsp(pontos)

    if not rota or rota[0]["endereco"] != "Empresa":
        rota.insert(0, {
            "lat": EMPRESA["lat"],
            "lon": EMPRESA["lon"],
            "endereco": "Empresa"
        })

    if rota[-1]["endereco"] != "Empresa":
        rota.append({
            "lat": EMPRESA["lat"],
            "lon": EMPRESA["lon"],
            "endereco": "Empresa"
        })

    geometria = geometria_rota(rota)

    return jsonify({
        "empresa": EMPRESA,
        "entregas": pontos,
        "rota": rota,
        "geometria": geometria
    })

# =============================
# RELATORIO 
# =============================

@app.route("/relatorio")
def relatorio():

    with conectar() as conn:
        c = conn.cursor()
        c.execute("SELECT id, endereco, lat, lon FROM entregas")
        dados = c.fetchall()

    pontos = [{
        "id": e[0],
        "endereco": e[1],
        "lat": e[2],
        "lon": e[3]
    } for e in dados]

    if not pontos:
        return render_template(
            "relatorio.html",
            empresa=EMPRESA,
            rota=[],
            distancia_total=0
        )

    todos_pontos = [{
        "lat": EMPRESA["lat"],
        "lon": EMPRESA["lon"],
        "endereco": "Empresa"
    }] + pontos

    distancia_total = 0
    rota = []

    try:
        coords = ";".join([f"{p['lon']},{p['lat']}" for p in todos_pontos])

        url = f"http://router.project-osrm.org/trip/v1/driving/{coords}?roundtrip=true"

        r = requests.get(url, timeout=10)
        dados_osrm = r.json()

        if dados_osrm.get("code") == "Ok":

            trip = dados_osrm["trips"][0]

            # DISTÂNCIA REAL
            distancia_total = trip["distance"]

            # ORDEM OTIMIZADA REAL
            waypoints = dados_osrm["waypoints"]

            waypoints_ordenados = sorted(
                waypoints,
                key=lambda x: x["trips_index"]
            )

            rota = [
                todos_pontos[w["waypoint_index"]]
                for w in waypoints_ordenados
            ]

            # garantir empresa no início
            if rota[0]["endereco"] != "Empresa":
                rota.insert(0, todos_pontos[0])

            # garantir empresa no final
            if rota[-1]["endereco"] != "Empresa":
                rota.append(todos_pontos[0])

    except Exception as e:
        print("Erro:", e)

    return render_template(
        "relatorio.html",
        empresa=EMPRESA,
        rota=rota,
        distancia_total=round(distancia_total / 1000, 2)
    )# =============================
# ENTREGA
# =============================

@app.route("/add_entrega", methods=["POST"])
def add_entrega():

    endereco = request.form["endereco"]

    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": endereco, "format": "json", "limit": 1}

    r = requests.get(url, params=params, headers={"User-Agent": "tcc"})
    dados = r.json()

    if not dados:
        flash("Endereço não encontrado.")
        return redirect("/")

    lat = float(dados[0]["lat"])
    lon = float(dados[0]["lon"])

    with conectar() as conn:
        c = conn.cursor()
        c.execute(
            "INSERT INTO entregas (endereco, lat, lon) VALUES (?,?,?)",
            (endereco, lat, lon)
        )

    return redirect("/")


@app.route("/remover_entrega/<id>")
def remover_entrega(id):
    with conectar() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM entregas WHERE id=?", (id,))

    return redirect("/")

# =============================
# RUN
# =============================

if __name__ == "__main__":
    app.run(debug=True)