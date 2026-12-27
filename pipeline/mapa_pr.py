"""
Mapa da página inicial: as 6 regiões do Paraná (regiões geográficas intermediárias
do IBGE). Baixa a malha municipal do IBGE, junta os municípios de cada região e grava
app/mapa_pr.json, que fica versionado. O desenho é um mosaico de hexágonos. Só precisa rodar de novo se o IBGE mudar as regiões:

    python -m pipeline.mapa_pr

Por região, e não por cidade: numa cidade com uma só recicladora, o número diria quem é.
"""
import gzip
import json
import math
from collections import Counter, defaultdict
from urllib.request import urlopen

import config
from pipeline import geo

IBGE = "https://servicodados.ibge.gov.br/api"
SAIDA = config.RAIZ / "app" / "mapa_pr.json"
LARGURA = 600
RAIO = 7.4                  # do hexágono da grade; o desenhado é menor, para sobrar o vão
VAO = 0.88


def baixar(rota):
    with urlopen(IBGE + rota, timeout=90) as r:
        corpo = r.read()
    return json.loads(gzip.decompress(corpo) if corpo[:2] == b"\x1f\x8b" else corpo)


def emendar(ids, arcos):
    """Liga os arcos do contorno pelas pontas até fechar cada anel."""
    soltos = [arcos[i] for i in ids]
    aneis = []
    while soltos:
        anel = list(soltos.pop())
        while anel[0] != anel[-1]:
            for n, a in enumerate(soltos):
                if a[0] == anel[-1] or a[-1] == anel[-1]:
                    a = soltos.pop(n)
                    anel += (a if a[0] == anel[-1] else a[::-1])[1:]
                    break
            else:
                raise ValueError("contorno da região não fecha")
        aneis.append(anel)
    return aneis


def dentro(x, y, aneis):
    """Ponto dentro da região (par ou ímpar de cruzamentos)."""
    n = 0
    for anel in aneis:
        for (x1, y1), (x2, y2) in zip(anel, anel[1:]):
            n += (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1
    return n % 2 == 1


def hexagono(x, y):
    r, m = RAIO * VAO, RAIO * VAO * math.sqrt(3) / 2
    return f"M{x:.1f} {y - r:.1f}l{m:.1f} {r / 2:.1f}v{r:.1f}l{-m:.1f} {r / 2:.1f}l{-m:.1f} {-r / 2:.1f}v{-r:.1f}z"


def divisas(regiao_de, passo_x, passo_y):
    """Linhas entre hexágonos vizinhos de regiões diferentes. regiao_de: {(linha, coluna): região}."""
    m, d = passo_x / 2, ""
    for (l, c), r in regiao_de.items():
        x, y, i = (c + l % 2 / 2) * passo_x, l * passo_y, l % 2
        # vizinho da direita, de baixo à direita e de baixo à esquerda: cada par aparece uma vez
        for viz, (x1, y1), (x2, y2) in (((l, c + 1), (m, -RAIO / 2), (m, RAIO / 2)),
                                        ((l + 1, c + i), (m, RAIO / 2), (0, RAIO)),
                                        ((l + 1, c + i - 1), (0, RAIO), (-m, RAIO / 2))):
            if regiao_de.get(viz, r) != r:
                d += f"M{x + x1:.1f} {y + y1:.1f}L{x + x2:.1f} {y + y2:.1f}"
    return d


def main():
    municipios = baixar("/v1/localidades/estados/41/municipios")
    topo = baixar("/v3/malhas/estados/41?formato=application/json&intrarregiao=municipio&qualidade=minima")
    regiao = {str(m["id"]): m["regiao-imediata"]["regiao-intermediaria"]["nome"] for m in municipios}
    nome = {str(m["id"]): m["nome"] for m in municipios}

    (ex, ey), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcos = []
    for a in topo["arcs"]:                      # TopoJSON: cada ponto é a diferença do anterior
        x = y = 0
        pontos = []
        for dx, dy in a:
            x += dx; y += dy
            pontos.append((x, y))
        arcos.append(pontos)

    usos = defaultdict(Counter)
    for g in next(iter(topo["objects"].values()))["geometries"]:
        cod = str(g["properties"]["codarea"])
        poligonos = [g["arcs"]] if g["type"] == "Polygon" else g["arcs"]
        ids = [i if i >= 0 else ~i for p in poligonos for anel in p for i in anel]
        usos[regiao[cod]].update(ids)

    todos = [p for a in arcos for p in a]
    lat_meio = ty + ey * (min(p[1] for p in todos) + max(p[1] for p in todos)) / 2
    graus = lambda p: ((tx + ex * p[0]) * math.cos(math.radians(lat_meio)), -(ty + ey * p[1]))
    xs, ys = zip(*map(graus, todos))
    escala = LARGURA / (max(xs) - min(xs))
    ponto = lambda p: tuple(round((v - m) * escala, 1) for v, m in zip(graus(p), (min(xs), min(ys))))

    altura = (max(ys) - min(ys)) * escala
    # Arco usado uma vez só é a borda da região; usado por dois municípios, é divisa interna
    bordas = {r: [[ponto(p) for p in anel] for anel in emendar([i for i, n in usos[r].items() if n == 1], arcos)]
              for r in sorted(usos)}
    favos, regiao_de, meio = defaultdict(list), {}, defaultdict(list)
    passo_x, passo_y = RAIO * math.sqrt(3), RAIO * 1.5
    for linha in range(int(altura / passo_y) + 2):
        for coluna in range(int(LARGURA / passo_x) + 2):
            x, y = (coluna + linha % 2 / 2) * passo_x, linha * passo_y
            r = next((r for r, aneis in bordas.items() if dentro(x, y, aneis)), None)
            if r:
                favos[r].append(hexagono(x, y)); regiao_de[linha, coluna] = r; meio[r].append((x, y))
    regioes = []
    for r in bordas:
        # O nome fica no hexágono mais perto do meio da região, que assim nunca cai fora dela
        cx, cy = (sum(v) / len(v) for v in zip(*meio[r]))
        x, y = (round(v, 1) for v in min(meio[r], key=lambda p: math.dist(p, (cx, cy))))
        regioes.append({"nome": r, "d": "".join(favos[r]), "x": x, "y": y,
                        "municipios": sorted(geo.normalizar(nome[c]) for c in regiao if regiao[c] == r)})
    SAIDA.write_text(json.dumps({"largura": LARGURA, "altura": math.ceil(altura),
                                 "divisas": divisas(regiao_de, passo_x, passo_y), "regioes": regioes}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{SAIDA.name}: {len(regioes)} regiões, {sum(len(r['municipios']) for r in regioes)} municípios, "
          f"{SAIDA.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
