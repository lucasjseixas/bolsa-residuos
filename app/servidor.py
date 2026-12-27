"""
App da Bolsa de Resíduos Industriais: API JSON + telas.

  /          pública: tenho, compro ou transporto resíduo (app/publico.py). Sem contatos.
  /equipe    com senha: pedidos "Tenho interesse" recebidos (app/equipe.py)
  /listas    com senha: as quatro listas completas, com contatos (este arquivo)

Uso:
    pip install -r requirements.txt
    python -m app.servidor            # abre em http://localhost:5000

TODAS as rotas deste arquivo exigem a senha da equipe (equipe.instalar): elas
devolvem telefone e e-mail. O app só LÊ o banco gerado pelo pipeline (dados/saida/bolsa_residuos.sqlite).
Cada rota abaixo corresponde a uma parte da tela:

  /api/config          recorte (UFs com casamentos) e o que o banco tem
  /api/municipios      municípios de um estado (filtro)
  /api/oportunidades   tabela da tela principal: com um_por_residuo=1, uma linha por
                       oferta com o melhor comprador; senão, oferta x comprador
  /api/oportunidades/outros    todos os compradores de uma oferta (linha aberta)
  /api/oportunidades/transporte  transportadoras sugeridas para a oferta (linha aberta)
  /api/oportunidades/residuos  resíduos com oportunidade nos filtros (menu)
  /api/geradores/<cnpj>/residuos   tudo o que um gerador declara (ficha da empresa)
  /api/recuperadores   um item por recuperador e quantos geradores do PR o abasteceriam
  /api/recuperadores/<cnpj>/geradores   esses geradores (linha aberta)
  /api/recuperadores/residuos           resíduos do menu, por nº de recuperadores
  /api/familias        famílias de materiais (códigos equivalentes)
  /api/potenciais      indústrias que poderiam usar um material, pelo CNAE (hipótese)
  /api/potenciais/<cnpj>/geradores      geradores do material perto dela (linha aberta)
  /api/potenciais/municipios            municípios do menu
  /api/transportadores e .../<cnpj>/clientes   transportadoras e quem já atenderam
  /api/transportadores/residuos         resíduos do menu
  /api/oportunidades.csv
                       as mesmas linhas filtradas, todas, para o Excel

Os filtros de cada rota estão na função que monta o WHERE dela.
cod_residuo aceita um código (200102) ou uma família inteira (fam:vidro).
porte = "pequeno" (Micro e Pequeno, pela Receita) ou "grande" (Demais).
"""
import csv
import io
import json
import os
import re
import sqlite3
import unicodedata
from pathlib import Path

from flask import Flask, Response, g, jsonify, redirect, request, send_from_directory

import config
from app import equipe, publico
from app.banco import db, fechar, linhas
from pipeline import familias

app = Flask(__name__, static_folder=str(Path(__file__).parent / "static"))
app.teardown_appcontext(fechar)
equipe.instalar(app)          # tudo que não for público exige a senha da equipe
app.register_blueprint(publico.bp)
ANO_CORTE = config.ANO_CORTE   # mesmas ofertas "recentes" usadas no casamento
POR_PAGINA = 50
PORTES = {"pequeno": ("Micro", "Pequeno"), "grande": ("Demais",)}


def cond_residuo(coluna: str) -> tuple[str, list] | None:
    """Condição do filtro cod_residuo: um código ou "fam:<família>"."""
    valor = request.args.get("cod_residuo", "")
    if not valor:
        return None
    if valor.startswith("fam:"):
        cods = familias.FAMILIAS.get(valor[4:], ("", []))[1]
        return (f"{coluna} IN ({','.join('?' * len(cods))})", list(cods)) if cods else ("0", [])
    return f"{coluna} = ?", [valor]


# Busca por nome: cada palavra digitada tem de ser o COMEÇO de uma palavra do nome
# (razão social ou fantasia), sem ligar para acento. "pal" acha Palmeira, mas não
# "municipal". Com 8 dígitos ou mais, procura pelo CNPJ. Os nomes de cada lista
# ficam em memória: o banco não muda enquanto o app roda.
_NOMES: dict = {}
_ESCOPOS = {
    "geradores": "SELECT cnpj, MAX(razao_social) FROM ofertas WHERE ano_ultimo >= {corte} AND uf IN ({ufs}) GROUP BY cnpj",
    "recuperadores": "SELECT cnpj_destinador, MAX(razao_social) FROM demandas WHERE recupera = 1 GROUP BY 1",
    "potenciais": "SELECT DISTINCT cnpj, '' FROM potenciais",
    "transportadoras": "SELECT cnpj, razao_social FROM transporte_perfil",
}


def _palavras(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return " " + " ".join(re.findall(r"[a-z0-9]+", t))


def cond_nome(coluna: str, escopo: str) -> tuple[str, list] | None:
    """Condição "coluna está entre os CNPJs cujo nome bate com ?busca="."""
    busca = request.args.get("busca", "").strip()
    if not busca:
        return None
    chave = (str(config.BANCO), escopo)
    if chave not in _NOMES:
        base = _ESCOPOS[escopo].format(corte=ANO_CORTE, ufs=",".join(f"'{u}'" for u in sorted(config.UFS_OFERTA)))
        _NOMES[chave] = [(r[0], _palavras(f"{r[1]} {r[2] or ''} {r[3] or ''}")) for r in db().execute(
            f"SELECT b.*, e.razao_social, e.nome_fantasia FROM ({base}) b LEFT JOIN empresas e ON e.cnpj = b.cnpj"
            if escopo != "recuperadores" else
            f"SELECT b.*, e.razao_social, e.nome_fantasia FROM ({base}) b LEFT JOIN empresas e ON e.cnpj = b.cnpj_destinador")]
    digitos = re.sub(r"[\s./-]", "", busca)
    if digitos.isdigit() and len(digitos) >= 8:
        achados = [c for c, _ in _NOMES[chave] if c.startswith(digitos)]
    else:
        termos = _palavras(busca).split()
        achados = [c for c, nome in _NOMES[chave] if termos and all(f" {t}" in nome for t in termos)]
    return f"{coluna} IN (SELECT value FROM json_each(?))", [json.dumps(achados)]


def pagina() -> int:
    try:
        return max(int(request.args.get("page") or request.args.get("pagina") or 1), 1)
    except ValueError:
        return 1


# --------------------------------------------------------------------------
# Rotas da API
# --------------------------------------------------------------------------
@app.get("/api/config")
def configuracao():
    db()
    return jsonify({"ufs": sorted(config.UFS_OFERTA), "ufs_comprador": sorted(config.UFS_RECUPERADOR),
                    "ranking": config.RANKING_PADRAO, "tem_empresas": g.tem_empresas,
                    "edicao_receita": config.RECEITA_EDICAO, "ano_corte": ANO_CORTE})


@app.get("/api/municipios")
def municipios():
    uf = request.args.get("uf", "")
    if request.args.get("tipo") == "comprador":
        sql = f"""SELECT DISTINCT municipio FROM demandas WHERE uf = ? AND recupera = 1
                  AND ano_ultimo >= {ANO_CORTE} ORDER BY 1"""
    else:
        sql = f"SELECT DISTINCT municipio FROM ofertas WHERE uf = ? AND ano_ultimo >= {ANO_CORTE} ORDER BY 1"
    return jsonify([r["municipio"] for r in linhas(sql, (uf,))])


# --------------------------------------------------------------------------
# Oportunidades em formato de planilha: uma linha por oferta x comprador sugerido
# --------------------------------------------------------------------------
# Colunas que a tabela pode mostrar, filtrar e ordenar. A lista é FECHADA: o
# navegador só escolhe nomes daqui, nunca manda SQL.
OP_COLUNAS = {
    "municipio": ("o.municipio", "texto", "Município"),
    "gerador": ("o.razao_social", "texto", "Gerador"),
    "porte_gerador": ("eg.porte", "porte", "Porte do gerador"),
    "residuo": ("o.cod_residuo || ' - ' || r.descricao", "texto", "Resíduo"),
    "perigoso": ("o.perigoso", "igual", "Perigoso"),
    "toneladas": ("CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END", "minimo", "Toneladas/ano"),
    "qtd": ("CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_ano_ultimo END", None, "Quantidade"),
    "unidade": ("o.unidade", None, "Unidade"),
    "ano": ("o.ano_ultimo", "minimo", "Ano"),
    "destino": ("COALESCE(o.destino_atual, 'nao_informado')", "igual", "Destino atual"),
    "destinador_atual": ("o.destinador_atual", "texto", "Destinador atual"),
    "posicao": ("c.posicao", "maximo", "Sugestão nº"),
    "comprador": ("d.razao_social", "texto", "Comprador sugerido"),
    "local_comprador": ("d.municipio || '/' || d.uf", "texto", "Local do comprador"),
    "km": ("c.distancia_km", "maximo", "Distância (km)"),
    "porte_comprador": ("ec.porte", "porte", "Porte do comprador"),
    "operacoes": ("d.operacoes", "texto", "Operações do comprador"),
    "n_geradores": ("d.n_geradores", "minimo", "Comprador atende (geradores)"),
    "intermediario": ("d.intermediario", "igual", "Comprador é intermediário"),
    "ja_atende": ("c.ja_atende", "igual", "Já recebe deste gerador"),
    "equivalente": ("c.equivalente", "igual", "Material equivalente (outro código)"),
    "residuo_comprador": ("rc.cod_residuo || ' - ' || rc.descricao", None, "Resíduo que o comprador recebe"),
    "tel_gerador": ("eg.telefone1", "texto", "Telefone gerador"),
    "email_gerador": ("eg.email", "texto", "E-mail gerador"),
    "tel_comprador": ("ec.telefone1", "texto", "Telefone comprador"),
    "email_comprador": ("ec.email", "texto", "E-mail comprador"),
    "cnpj_gerador": ("o.cnpj", "texto", "CNPJ gerador"),
    "cnpj_comprador": ("c.cnpj_destinador", "texto", "CNPJ comprador"),
}
OP_FROM = """
    FROM casamentos c
    JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo
    JOIN residuos r ON r.cod_residuo = c.cod_residuo
    JOIN residuos rc ON rc.cod_residuo = c.cod_comprador
    JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_comprador
    LEFT JOIN empresas eg ON eg.cnpj = o.cnpj
    LEFT JOIN empresas ec ON ec.cnpj = c.cnpj_destinador"""
# Ordem padrão = a de oportunidade: o que vai para aterro, ainda sem relação,
# com mais volume; dentro da oferta, a ordem do casamento.
OP_ORDEM_PADRAO = ("(o.destino_atual = 'disposicao') DESC, c.ja_atende, (o.volume_suspeito = 0) DESC, "
                   "o.qtd_t_ano_ultimo DESC, o.cnpj, o.cod_residuo, c.posicao")


def _tabulator(prefixo: str) -> list[dict]:
    """Lê parâmetros no formato do Tabulator: filter[0][field]=..., sort[0][dir]=..."""
    itens = {}
    for chave, valor in request.args.items():
        m = re.fullmatch(rf"{prefixo}\[(\d+)\]\[(\w+)\]", chave)
        if m:
            itens.setdefault(int(m.group(1)), {})[m.group(2)] = valor
    return [itens[i] for i in sorted(itens)]


def _numero(nome: str):
    try:
        return float(request.args.get(nome, "").replace(",", "."))
    except ValueError:
        return None


def _oportunidades_where(ignorar_residuo=False):
    """WHERE, parâmetros e ORDER BY da tabela de oportunidades.

    Parâmetros da barra de filtros (todos opcionais):
      um_por_residuo=1  uma linha por resíduo ofertado: só o melhor comprador
                        (o de menor posição que passa nos filtros); os demais
                        são buscados em /api/oportunidades/outros
      max_pos=1..8      sem um_por_residuo: até quantos compradores por resíduo
                        (até 5 do código exato + até 3 de material equivalente)
      so_mesmo_codigo=1 esconde os compradores de material equivalente
      uf, municipio, cod_residuo, porte (do gerador: pequeno|grande), busca
      (parte do nome do gerador ou do comprador), toneladas_min, km_max,
      so_disposicao=1, esconder_ja_atende=1
    """
    db()
    if not g.tem_empresas:
        raise RuntimeError("tabela empresas ausente: rode os passos 2 e 3")
    try:
        max_pos = min(max(int(request.args.get("max_pos", 8)), 1), 8)
    except ValueError:
        max_pos = 8
    esconder = request.args.get("esconder_ja_atende") == "1"
    mesmo = request.args.get("so_mesmo_codigo") == "1"
    cond = ["c.posicao IS NOT NULL", f"o.ano_ultimo >= {ANO_CORTE}"]
    params: list = []
    um_por_residuo = request.args.get("um_por_residuo") == "1"
    if not um_por_residuo:
        cond.append("c.posicao <= ?"); params.append(max_pos)
    if uf := request.args.get("uf"):
        cond.append("o.uf = ?"); params.append(uf)
    if mun := request.args.get("municipio"):
        cond.append("o.municipio = ?"); params.append(mun.upper())
    if not ignorar_residuo and (res := cond_residuo("o.cod_residuo")):
        cond.append(res[0]); params += res[1]
    if portes := PORTES.get(request.args.get("porte", "")):
        cond.append(f"""EXISTS (SELECT 1 FROM empresas ep WHERE ep.cnpj = o.cnpj
                                 AND ep.porte IN ({",".join("?" * len(portes))}))""")
        params += portes
    busca = cond_nome("o.cnpj", "geradores")
    if busca:
        comprador = cond_nome("{c}.cnpj_destinador", "recuperadores")
        cond.append(f"({busca[0]} OR {comprador[0].format(c='c')})"); params += busca[1] + comprador[1]
    if (t := _numero("toneladas_min")) is not None:
        cond.append("o.volume_suspeito = 0 AND o.qtd_t_ano_ultimo >= ?"); params.append(t)
    if (k := _numero("km_max")) is not None:
        cond.append("c.distancia_km <= ?"); params.append(k)
    if request.args.get("so_disposicao") == "1":
        cond.append("o.destino_atual = 'disposicao'")
    if esconder:
        cond.append("c.ja_atende = 0")
    if mesmo:
        cond.append("c.equivalente = 0")
    if um_por_residuo:
        # O "melhor" é o de menor posição ENTRE os que passam nos filtros do
        # comprador (novo, distância, nome); senão um 2º colocado a 30 km
        # sumiria só porque o 1º está a 200 km.
        sub, sub_p = ["c2.posicao IS NOT NULL"], []
        if esconder:
            sub.append("c2.ja_atende = 0")
        if mesmo:
            sub.append("c2.equivalente = 0")
        if k is not None:
            sub.append("c2.distancia_km <= ?"); sub_p.append(k)
        if busca:
            sub.append(f"({busca[0]} OR {comprador[0].format(c='c2')})"); sub_p += busca[1] + comprador[1]
        cond.append(f"""c.posicao = (SELECT MIN(c2.posicao) FROM casamentos c2
                         WHERE c2.cnpj_gerador = c.cnpj_gerador AND c2.cod_residuo = c.cod_residuo
                           AND {" AND ".join(sub)})""")
        params += sub_p
    for f in _tabulator("filter"):
        campo, valor = f.get("field"), str(f.get("value", "")).strip()
        if campo not in OP_COLUNAS or valor == "" or OP_COLUNAS[campo][1] is None:
            continue
        expr, tipo, _ = OP_COLUNAS[campo]
        if tipo == "texto":
            cond.append(f"{expr} LIKE ?"); params.append(f"%{valor}%")
        elif tipo == "porte" and valor == "pequeno":
            cond.append(f"{expr} IN ('Micro', 'Pequeno')")
        elif tipo in ("igual", "porte"):
            cond.append(f"{expr} = ?"); params.append(valor)
        elif tipo in ("minimo", "maximo"):
            try:
                params.append(float(valor.replace(",", ".")))
            except ValueError:
                continue
            cond.append(f"{expr} {'>=' if tipo == 'minimo' else '<='} ?")
    ordem = []
    for s in _tabulator("sort"):
        if s.get("field") in OP_COLUNAS:
            ordem.append(f"{OP_COLUNAS[s['field']][0]} {'DESC' if s.get('dir') == 'desc' else 'ASC'} NULLS LAST")
    return " AND ".join(cond), params, ", ".join(ordem + [OP_ORDEM_PADRAO])


def _op_select():
    return ", ".join(f"{expr} AS {nome}" for nome, (expr, _, _) in OP_COLUNAS.items())


# Junções de apoio, usadas na etapa de filtro/ordem só quando um filtro ou uma
# ordenação cita o alias. Sem elas, a contagem e a ordem padrão percorrem só
# casamentos + ofertas, o que é várias vezes mais rápido.
_JUNCOES = [
    ("r.", "JOIN residuos r ON r.cod_residuo = c.cod_residuo"),
    ("rc.", "JOIN residuos rc ON rc.cod_residuo = c.cod_comprador"),
    ("d.", "JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_comprador"),
    ("eg.", "LEFT JOIN empresas eg ON eg.cnpj = o.cnpj"),
    ("ec.", "LEFT JOIN empresas ec ON ec.cnpj = c.cnpj_destinador"),
]


def _from_minimo(*trechos: str) -> str:
    texto = " ".join(trechos)
    extras = [j for alias, j in _JUNCOES if re.search(rf"(?<![\w.]){re.escape(alias)}", texto)]
    return ("FROM casamentos c JOIN ofertas o ON o.cnpj = c.cnpj_gerador "
            "AND o.cod_residuo = c.cod_residuo " + " ".join(extras))


@app.get("/api/oportunidades")
def oportunidades():
    """Uma página da tabela (paginação, filtros e ordem feitos no banco).
    Em duas etapas: escolhe as linhas da página só com as junções necessárias,
    depois busca todas as colunas apenas para essas linhas."""
    onde, params, ordem = _oportunidades_where()
    try:
        tam = min(max(int(request.args.get("size", 50)), 10), 200)
    except ValueError:
        tam = 50
    total = db().execute(f"SELECT COUNT(*) {_from_minimo(onde)} WHERE {onde}", params).fetchone()[0]
    ult = max((total + tam - 1) // tam, 1)
    pag = min(pagina(), ult)
    ids = [r[0] for r in db().execute(
        f"SELECT c.rowid {_from_minimo(onde, ordem)} WHERE {onde} ORDER BY {ordem} "
        f"LIMIT {tam} OFFSET {(pag - 1) * tam}", params)]
    if not ids:
        return jsonify({"last_page": ult, "last_row": total, "data": []})
    marc = ",".join("?" * len(ids))
    # Quantos compradores a oferta tem no total (para o "+N outros")
    so_novos = "AND c3.ja_atende = 0" if request.args.get("esconder_ja_atende") == "1" else ""
    if request.args.get("so_mesmo_codigo") == "1":
        so_novos += " AND c3.equivalente = 0"
    da_oferta = f"""FROM casamentos c3 WHERE c3.cnpj_gerador = c.cnpj_gerador
                    AND c3.cod_residuo = c.cod_residuo AND c3.posicao IS NOT NULL {so_novos}"""
    n_comp = f"""(SELECT COUNT(*) {da_oferta}) AS n_compradores,
                 (SELECT COUNT(*) {da_oferta} AND c3.equivalente = 1) AS n_equivalentes,
                 (SELECT MIN(c3.distancia_km) {da_oferta} AND c3.equivalente = 1) AS km_equivalente"""
    dados_ = linhas(f"SELECT {_op_select()}, {n_comp} {OP_FROM} WHERE c.rowid IN ({marc}) ORDER BY {ordem}", ids)
    return jsonify({"last_page": ult, "last_row": total, "data": dados_})


@app.get("/api/oportunidades/outros")
def oportunidades_outros():
    """Todos os compradores sugeridos para um resíduo de um gerador (linha expandida)."""
    db()
    so_novos = "AND c.ja_atende = 0" if request.args.get("esconder_ja_atende") == "1" else ""
    if request.args.get("so_mesmo_codigo") == "1":
        so_novos += " AND c.equivalente = 0"
    return jsonify(linhas(f"""SELECT {_op_select()} {OP_FROM}
        WHERE c.cnpj_gerador = ? AND c.cod_residuo = ? AND c.posicao IS NOT NULL {so_novos}
        ORDER BY c.posicao""", (request.args.get("cnpj", ""), request.args.get("cod_residuo", ""))))


@app.get("/api/geradores/<cnpj>/residuos")
def gerador_residuos(cnpj):
    """Resíduos que um gerador declara, com o destino atual e quantos compradores
    há. ?transportadora=<cnpj>: ano_recebido = quando ela declarou receber cada um."""
    return jsonify(linhas(f"""
        SELECT o.cod_residuo, r.descricao, o.perigoso, o.ano_ultimo AS ano,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END AS toneladas,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_ano_ultimo END AS qtd, o.unidade,
               COALESCE(o.destino_atual, 'nao_informado') AS destino,
               (SELECT COUNT(*) FROM casamentos c WHERE c.cnpj_gerador = o.cnpj
                  AND c.cod_residuo = o.cod_residuo AND c.posicao IS NOT NULL) AS n_compradores,
               (SELECT MAX(a.ano_ultimo) FROM atendimento_residuos a WHERE a.cnpj_cliente = o.cnpj
                  AND a.cnpj_transportador = ? AND a.cod_residuo = o.cod_residuo) AS ano_recebido
        FROM ofertas o JOIN residuos r USING (cod_residuo)
        WHERE o.cnpj = ? AND o.ano_ultimo >= {ANO_CORTE}
        ORDER BY ano_recebido IS NULL, (o.destino_atual = 'disposicao') DESC, toneladas DESC NULLS LAST""",
                          (request.args.get("transportadora", ""), cnpj)))


@app.get("/api/oportunidades/transporte")
def oportunidades_transporte():
    """Transportadoras sugeridas (passo 11) para o resíduo de um gerador.
    ?comprador=<cnpj>: marca quem também atende perto dele (rota completa)."""
    cnpj, cod = request.args.get("cnpj", ""), request.args.get("cod_residuo", "")
    perigoso = db().execute("SELECT COALESCE(MAX(perigoso), 0) FROM ofertas WHERE cnpj = ? AND cod_residuo = ?",
                            (cnpj, cod)).fetchone()[0]
    lista = linhas("""
        SELECT s.posicao, s.nivel, s.ano_ultimo, s.n_municipio, s.n_raio, s.km, t.cnpj, t.razao_social AS nome,
               t.uf, t.municipio, t.ano_ultimo AS ultima, p.cnae_perigoso, p.recupera, e.porte, e.telefone1 AS telefone, e.email,
               EXISTS (SELECT 1 FROM transporte_alcance a JOIN demandas d
                         ON d.uf = a.uf AND d.municipio = a.municipio
                       WHERE a.cnpj = t.cnpj AND d.cnpj_destinador = ?) AS perto_do_comprador
        FROM transporte_sugestoes s JOIN transporte_perfil t ON t.cnpj = s.cnpj_transportador
        JOIN transporte_perfil p ON p.cnpj = t.cnpj LEFT JOIN empresas e ON e.cnpj = t.cnpj
        WHERE s.cnpj_gerador = ? AND s.perigoso = ? ORDER BY s.posicao""",
                   (request.args.get("comprador", ""), cnpj, perigoso))
    return jsonify({"perigoso": perigoso, "sugestoes": lista})


@app.get("/api/oportunidades/residuos")
def oportunidades_residuos():
    """Resíduos com oportunidade nos filtros atuais (menu "Resíduo"), com a contagem."""
    onde, params, _ = _oportunidades_where(ignorar_residuo=True)
    return jsonify(linhas(f"""
        SELECT o.cod_residuo, MIN(r.descricao) AS descricao, COUNT(*) AS n
        {_from_minimo(onde)} JOIN residuos r ON r.cod_residuo = o.cod_residuo
        WHERE {onde} GROUP BY o.cod_residuo ORDER BY o.cod_residuo""", params))


@app.get("/api/oportunidades.csv")
def oportunidades_csv():
    """As linhas filtradas, todas (até 100 mil), para abrir no Excel."""
    onde, params, ordem = _oportunidades_where()
    # Lido inteiro aqui: a conexão fecha ao fim da requisição, antes do envio terminar
    linhas_csv = db().execute(f"SELECT {_op_select()} {OP_FROM} WHERE {onde} ORDER BY {ordem} "
                              "LIMIT 100000", params).fetchall()

    def gerar():
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow([rotulo for _, _, rotulo in OP_COLUNAS.values()])
        yield "﻿" + buf.getvalue()              # BOM: o Excel abre os acentos certos
        for linha in linhas_csv:
            buf.seek(0); buf.truncate()
            w.writerow(["" if v is None else str(v).replace(".", ",") if isinstance(v, float) else v
                        for v in linha])
            yield buf.getvalue()
    return Response(gerar(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=oportunidades.csv"})


# --------------------------------------------------------------------------
# Recuperadores: a mesma base de casamentos, agrupada por quem recebe
# --------------------------------------------------------------------------
# São poucas centenas de recuperadores com algum gerador do PR, então a rota
# devolve a lista inteira (a tela pagina e ordena no navegador). O agrupamento
# custa ~2 s sem filtros; o resultado fica em cache por combinação de filtros
# (o banco é somente leitura enquanto o app roda).
_CACHE_REC: dict = {}
OPERACOES_R = {f"R{i}" for i in range(1, 14)}


def _rec_where(ignorar_residuo=False):
    """Filtros do modo recuperadores. Do recuperador: uf_comprador,
    municipio_comprador, operacao (R1..R13), porte_comprador, busca (nome ou
    CNPJ), sem_intermediario=1. Dos geradores que o abasteceriam: cod_residuo,
    so_disposicao=1, esconder_ja_atende=1, km_max."""
    db()
    cond = ["c.posicao IS NOT NULL", f"o.ano_ultimo >= {ANO_CORTE}", "o.uf = ?"]
    params: list = [request.args.get("uf", "PR")]
    if uf := request.args.get("uf_comprador"):
        cond.append("d.uf = ?"); params.append(uf)
    if mun := request.args.get("municipio_comprador"):
        cond.append("d.municipio = ?"); params.append(mun.upper())
    if (op := request.args.get("operacao", "")) in OPERACOES_R:
        cond.append("(',' || d.operacoes || ',') LIKE ?"); params.append(f"%,{op},%")
    if portes := PORTES.get(request.args.get("porte_comprador", "")):
        cond.append(f"""EXISTS (SELECT 1 FROM empresas ep WHERE ep.cnpj = c.cnpj_destinador
                                 AND ep.porte IN ({",".join("?" * len(portes))}))""")
        params += portes
    if busca := cond_nome("d.cnpj_destinador", "recuperadores"):
        cond.append(busca[0]); params += busca[1]
    if request.args.get("sem_intermediario") == "1":
        cond.append("d.intermediario = 0")
    if not ignorar_residuo and (res := cond_residuo("c.cod_residuo")):
        cond.append(res[0]); params += res[1]
    if request.args.get("so_mesmo_codigo") == "1":
        cond.append("c.equivalente = 0")
    if request.args.get("so_disposicao") == "1":
        cond.append("o.destino_atual = 'disposicao'")
    if request.args.get("esconder_ja_atende") == "1":
        cond.append("c.ja_atende = 0")
    if (k := _numero("km_max")) is not None:
        cond.append("c.distancia_km <= ?"); params.append(k)
    return " AND ".join(cond), params


def _rec_from(onde: str) -> str:
    """Com filtro sobre o recuperador (d.), a consulta começa pelos
    recuperadores (CROSS JOIN fixa a ordem no SQLite); sem ele, o SQLite
    escolheria começar pelas ofertas, várias vezes mais lento nesse caso."""
    if re.search(r"(?<![\w.])d\.", onde):
        return """FROM demandas d
    CROSS JOIN casamentos c ON c.cnpj_destinador = d.cnpj_destinador AND c.cod_comprador = d.cod_residuo
    CROSS JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo"""
    return """FROM casamentos c
    JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo
    JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_comprador"""


def _em_cache(nome, calcular):
    chave = (nome, tuple(sorted(request.args.items())))
    if chave not in _CACHE_REC:
        if len(_CACHE_REC) > 200:
            _CACHE_REC.clear()
        _CACHE_REC[chave] = calcular()
    return _CACHE_REC[chave]


@app.get("/api/recuperadores")
def recuperadores():
    """Um item por recuperador: o que ele reaproveita e quantos geradores do
    PR (com os filtros) poderiam abastecê-lo."""
    def calcular():
        onde, params = _rec_where()
        return linhas(f"""
            SELECT a.*, e.porte, e.telefone1 AS telefone, e.email
            FROM (SELECT c.cnpj_destinador AS cnpj, MAX(d.razao_social) AS nome,
                         MAX(d.uf) AS uf, MAX(d.municipio) AS municipio,
                         GROUP_CONCAT(DISTINCT d.operacoes) AS operacoes,
                         MIN(d.intermediario) AS intermediario,
                         COUNT(DISTINCT c.cod_comprador) AS n_residuos,
                         GROUP_CONCAT(DISTINCT c.cod_comprador) AS residuos,
                         COUNT(DISTINCT c.cnpj_gerador) AS n_geradores,
                         COUNT(DISTINCT CASE WHEN c.distancia_km <= 100 THEN c.cnpj_gerador END) AS n_ate_100km,
                         COUNT(DISTINCT CASE WHEN o.destino_atual = 'disposicao' THEN c.cnpj_gerador END) AS n_aterro,
                         SUM(CASE WHEN o.volume_suspeito = 0 THEN o.qtd_t_ano_ultimo END) AS toneladas,
                         MIN(c.distancia_km) AS km_min
                  {_rec_from(onde)} WHERE {onde}
                  GROUP BY c.cnpj_destinador) a
            LEFT JOIN empresas e ON e.cnpj = a.cnpj
            ORDER BY a.intermediario, a.n_geradores DESC""", params)
    return jsonify(_em_cache("lista", calcular))


@app.get("/api/recuperadores/<cnpj>/geradores")
def recuperador_geradores(cnpj):
    """Geradores (resíduos ofertados) que poderiam abastecer um recuperador."""
    onde, params = _rec_where()
    return jsonify(linhas(f"""
        SELECT o.cnpj AS cnpj_gerador, o.razao_social AS gerador, o.municipio, eg.porte AS porte_gerador,
               o.cod_residuo || ' - ' || r.descricao AS residuo,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END AS toneladas,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_ano_ultimo END AS qtd, o.unidade,
               COALESCE(o.destino_atual, 'nao_informado') AS destino,
               c.distancia_km AS km, c.posicao, c.ja_atende, c.equivalente,
               eg.telefone1 AS tel_gerador, eg.email AS email_gerador
        {_rec_from(onde)}
        JOIN residuos r ON r.cod_residuo = c.cod_residuo
        LEFT JOIN empresas eg ON eg.cnpj = o.cnpj
        WHERE {onde} AND c.cnpj_destinador = ?
        ORDER BY (o.destino_atual = 'disposicao') DESC, c.distancia_km, o.qtd_t_ano_ultimo DESC
        LIMIT 300""", params + [cnpj]))


@app.get("/api/recuperadores/residuos")
def recuperadores_residuos():
    """Resíduos do menu no modo recuperadores: quantos recuperadores recebem cada um."""
    def calcular():
        onde, params = _rec_where(ignorar_residuo=True)
        return linhas(f"""
            SELECT c.cod_residuo, MIN(r.descricao) AS descricao, COUNT(DISTINCT c.cnpj_destinador) AS n
            {_rec_from(onde)} JOIN residuos r ON r.cod_residuo = c.cod_residuo
            WHERE {onde} GROUP BY c.cod_residuo ORDER BY c.cod_residuo""", params)
    return jsonify(_em_cache("residuos", calcular))


# --------------------------------------------------------------------------
# Demanda potencial: indústrias que poderiam usar o material, pelo CNAE (D18)
# --------------------------------------------------------------------------
@app.get("/api/familias")
def lista_familias():
    com_ramo = {f for fs in config.CNAE_FAMILIAS.values() for f in fs}
    return jsonify([{"familia": k, "nome": familias.NOME[k], "grupo": grupo,
                     "codigos": familias.FAMILIAS[k][1], "busca": familias.SINONIMOS.get(k, ""),
                     "potencial": k in com_ramo}
                    for grupo, fams in familias.GRUPOS.items() for k in fams])


# Ordem fechada, como em OP_COLUNAS: o navegador só escolhe nomes daqui
# evidência com +5 no total: "1 de 1" não passa na frente de "38 de 49"
POT_ORDEM = {"nome": "e.razao_social", "material": "p.familia", "n_geradores": "p.n_geradores",
             "evidencia": "1.0 * p.evid_n / (p.evid_total + 5)", "km_min": "p.km_min"}


def _pot_where(ignorar_municipio=False, ignorar_material=False):
    """Filtros: cod_residuo (fam:<família> ou um código, que vale pela família
    dele), uf_comprador, municipio_comprador, porte_comprador, busca (nome ou
    CNPJ), so_principal=1, so_disposicao=1 (algum gerador perto manda para aterro)."""
    cond, params = ["1"], []
    if not ignorar_material and (res := request.args.get("cod_residuo")):
        cond.append("p.familia = ?")
        params.append(res[4:] if res.startswith("fam:") else familias.FAMILIA_DO_CODIGO.get(res, ""))
    if uf := request.args.get("uf_comprador"):
        cond.append("p.uf = ?"); params.append(uf)
    if not ignorar_municipio and (mun := request.args.get("municipio_comprador")):
        cond.append("p.municipio = ?"); params.append(mun.upper())
    if portes := PORTES.get(request.args.get("porte_comprador", "")):
        cond.append(f"e.porte IN ({','.join('?' * len(portes))})"); params += portes
    if busca := cond_nome("p.cnpj", "potenciais"):
        cond.append(busca[0]); params += busca[1]
    if request.args.get("so_principal") == "1":
        cond.append("p.pela_principal = 1")
    if request.args.get("so_disposicao") == "1":
        cond.append("p.n_aterro > 0")
    return " AND ".join(cond), params


POT_SELECT = """SELECT p.cnpj, e.razao_social AS nome, e.nome_fantasia, p.uf, p.municipio, e.porte,
       p.familia, p.motivo, p.classe, p.pela_principal, p.evid_n, p.evid_total,
       p.n_geradores, p.n_aterro, p.km_min, e.telefone1 AS telefone, e.email
    FROM potenciais p JOIN empresas e ON e.cnpj = p.cnpj"""


def _pot_ordem():
    ordem = [f"{POT_ORDEM[s['field']]} {'DESC' if s.get('dir') == 'desc' else 'ASC'}"
             for s in _tabulator("sort") if s.get("field") in POT_ORDEM]
    # Padrão: atividade principal, ramo com mais evidência no Ibama, mais geradores perto
    return ", ".join(ordem + ["p.pela_principal DESC", POT_ORDEM["evidencia"] + " DESC",
                              "p.n_geradores DESC", "p.cnpj", "p.familia"])


def _com_nome_familia(lista):
    for r in lista:
        r["material"] = familias.NOME.get(r["familia"], r["familia"])
    return lista


@app.get("/api/potenciais")
def potenciais():
    onde, params = _pot_where()
    try:
        tam = min(max(int(request.args.get("size", 50)), 10), 200)
    except ValueError:
        tam = 50
    total, empresas = db().execute(
        f"""SELECT COUNT(*), COUNT(DISTINCT p.cnpj) FROM potenciais p
            JOIN empresas e ON e.cnpj = p.cnpj WHERE {onde}""", params).fetchone()
    ult = max((total + tam - 1) // tam, 1)
    dados_ = linhas(f"{POT_SELECT} WHERE {onde} ORDER BY {_pot_ordem()} "
                    f"LIMIT {tam} OFFSET {(min(pagina(), ult) - 1) * tam}", params)
    return jsonify({"last_page": ult, "last_row": total, "empresas": empresas,
                    "data": _com_nome_familia(dados_)})


@app.get("/api/potenciais/materiais")
def potenciais_materiais():
    """Menu "Material": famílias com indústria potencial nos filtros atuais."""
    onde, params = _pot_where(ignorar_material=True)
    lista = _com_nome_familia(linhas(
        f"SELECT p.familia, COUNT(*) AS n FROM potenciais p JOIN empresas e ON e.cnpj = p.cnpj "
        f"WHERE {onde} GROUP BY 1", params))
    return jsonify(sorted(lista, key=lambda r: r["material"]))


@app.get("/api/potenciais/municipios")
def potenciais_municipios():
    onde, params = _pot_where(ignorar_municipio=True)
    return jsonify([r["municipio"] for r in linhas(
        f"SELECT DISTINCT p.municipio FROM potenciais p JOIN empresas e ON e.cnpj = p.cnpj "
        f"WHERE {onde} ORDER BY 1", params)])


@app.get("/api/potenciais/<cnpj>/geradores")
def potencial_geradores(cnpj):
    """Geradores do material (?familia=) no raio da indústria, aterro e mais perto primeiro."""
    cond = " AND o.destino_atual = 'disposicao'" if request.args.get("so_disposicao") == "1" else ""
    return jsonify(linhas(f"""
        SELECT o.cnpj AS cnpj_gerador, o.razao_social AS gerador, o.municipio, eg.porte AS porte_gerador,
               o.cod_residuo || ' - ' || r.descricao AS residuo,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END AS toneladas,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_ano_ultimo END AS qtd, o.unidade,
               COALESCE(o.destino_atual, 'nao_informado') AS destino, x.km,
               eg.telefone1 AS tel_gerador, eg.email AS email_gerador
        FROM potenciais p
        JOIN distancias x ON x.uf = p.uf AND x.municipio = p.municipio
        JOIN familias f ON f.familia = p.familia
        JOIN ofertas o ON o.cod_residuo = f.cod_residuo AND o.uf = x.uf_gerador
                      AND o.municipio = x.municipio_gerador
        JOIN residuos r ON r.cod_residuo = o.cod_residuo
        LEFT JOIN empresas eg ON eg.cnpj = o.cnpj
        WHERE p.cnpj = ? AND p.familia = ? AND o.ano_ultimo >= {ANO_CORTE}
          AND COALESCE(eg.ativa, 1) = 1 {cond}
        ORDER BY (o.destino_atual = 'disposicao') DESC, x.km, o.qtd_t_ano_ultimo DESC
        LIMIT 300""", (cnpj, request.args.get("familia", ""))))


@app.get("/api/potenciais.csv")
def potenciais_csv():
    onde, params = _pot_where()
    lista = _com_nome_familia(linhas(f"{POT_SELECT} WHERE {onde} ORDER BY {_pot_ordem()} LIMIT 100000", params))
    colunas = [("nome", "Empresa"), ("cnpj", "CNPJ"), ("municipio", "Município"), ("uf", "UF"),
               ("porte", "Porte"), ("material", "Material que poderia usar"), ("motivo", "Ramo (CNAE)"),
               ("pela_principal", "Atividade principal (1 = sim)"),
               ("evid_n", "Recuperadores do ramo que já recebem o material"),
               ("evid_total", "Recuperadores do ramo no Ibama"),
               ("n_geradores", f"Geradores no PR até {config.POTENCIAL_KM} km"),
               ("n_aterro", "Mandam para aterro"), ("km_min", "Mais perto (km)"),
               ("telefone", "Telefone"), ("email", "E-mail")]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([rotulo for _, rotulo in colunas])
    w.writerows([["" if r[c] is None else str(r[c]).replace(".", ",") if isinstance(r[c], float) else r[c]
                  for c, _ in colunas] for r in lista])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=demanda_potencial.csv"})


# --------------------------------------------------------------------------
# Transportadoras (Ibama): quem são e quem já atenderam no PR (D19)
# --------------------------------------------------------------------------
# Clientes: tabela atendimentos (passo 11), com declarado = 1 (transporte declarado)
# ou 0 (provável: recebe o resíduo do gerador e tem CNAE de coleta). O Ibama não diz
# qual resíduo foi levado: com filtro de resíduo, são os clientes que GERAM
# aquele resíduo, e a tela explica isso.
def _transp_clientes(ignorar_residuo=False):
    """Condição sobre os clientes (geradores do recorte) e parâmetros."""
    cond, params = ["o.uf = ?", f"o.ano_ultimo >= {ANO_CORTE}", f"t.ano_ultimo >= {ANO_CORTE}"], \
        [request.args.get("uf", "PR")]
    if mun := request.args.get("municipio"):
        cond.append("o.municipio = ?"); params.append(mun.upper())
    if not ignorar_residuo and (res := cond_residuo("o.cod_residuo")):
        cond.append(res[0]); params += res[1]
    return " AND ".join(cond), params


@app.get("/api/transportadores")
def transportadores():
    """Ativas no Ibama e na Receita, com declaração recente (passo 11). Sem filtro de
    cliente: quem tem base no estado ou já atendeu gerador de lá. Filtros:
    uf_transp (base), municipio e cod_residuo (dos clientes), busca,
    cnae_perigoso=1 (CNAE de coleta ou transporte de perigosos)."""
    def calcular():
        onde, params = _transp_clientes()
        cond = []
        extra = []
        if request.args.get("municipio") or request.args.get("cod_residuo"):
            cond.append("a.n_clientes_pr > 0")
        else:
            cond.append("(a.n_clientes_pr > 0 OR tr.uf = ?)"); extra.append(request.args.get("uf", "PR"))
        if uf := request.args.get("uf_transp"):
            cond.append("tr.uf = ?"); extra.append(uf)
        if request.args.get("cnae_perigoso") == "1":
            cond.append("tr.cnae_perigoso = 1")
        if busca := cond_nome("tr.cnpj", "transportadoras"):
            cond.append(busca[0]); extra += busca[1]
        return linhas(f"""
            WITH a AS (SELECT t.cnpj_transportador AS cnpj, COUNT(DISTINCT o.cnpj) AS n_clientes_pr,
                              COUNT(DISTINCT CASE WHEN t.declarado = 1 THEN o.cnpj END) AS n_declarados,
                              COUNT(DISTINCT o.municipio) AS n_municipios_pr
                       FROM atendimentos t JOIN ofertas o ON o.cnpj = t.cnpj_cliente
                       WHERE {onde} GROUP BY 1)
            SELECT tr.cnpj, tr.razao_social AS nome, tr.uf, tr.municipio, tr.ano_ultimo, tr.declara,
                   (SELECT COUNT(*) FROM transporte_destinos x WHERE x.cnpj_transportador = tr.cnpj) AS n_destinos,
                   COALESCE(a.n_declarados, 0) AS n_declarados, COALESCE(a.n_clientes_pr, 0) AS n_clientes_pr,
                   COALESCE(a.n_municipios_pr, 0) AS n_municipios_pr,
                   e.porte, e.telefone1 AS telefone, e.email, tr.cnae_perigoso, tr.recupera
            FROM transporte_perfil tr LEFT JOIN a ON a.cnpj = tr.cnpj
            LEFT JOIN empresas e ON e.cnpj = tr.cnpj
            WHERE {' AND '.join(cond)}
            ORDER BY n_clientes_pr DESC, n_declarados DESC, nome""", params + extra)
    return jsonify(_em_cache("transp", calcular))


@app.get("/api/transportadores/residuos")
def transportadores_residuos():
    """Menu de resíduos: quantas transportadoras têm cliente que gera cada um."""
    def calcular():
        onde, params = _transp_clientes(ignorar_residuo=True)
        return linhas(f"""
            SELECT o.cod_residuo, MIN(r.descricao) AS descricao, COUNT(DISTINCT t.cnpj_transportador) AS n
            FROM atendimentos t
            JOIN ofertas o ON o.cnpj = t.cnpj_cliente JOIN residuos r ON r.cod_residuo = o.cod_residuo
            WHERE {onde} GROUP BY 1 ORDER BY 1""", params)
    return jsonify(_em_cache("transp_residuos", calcular))


@app.get("/api/transportadores/<cnpj>/clientes")
def transportador_clientes(cnpj):
    """Linha aberta: geradores do recorte com quem trabalha e para quem manda material."""
    onde, params = _transp_clientes()
    destinos = linhas("""SELECT x.cnpj_destinador AS cnpj, x.destino AS nome, x.uf, x.municipio, x.ano_ultimo, x.operacoes,
                                e.porte, e.telefone1 AS telefone, e.email
                         FROM transporte_destinos x LEFT JOIN empresas e ON e.cnpj = x.cnpj_destinador
                         WHERE x.cnpj_transportador = ? ORDER BY x.ano_ultimo DESC, x.n_residuos DESC LIMIT 100""", (cnpj,))
    clientes = linhas(f"""
        SELECT o.cnpj AS cnpj_gerador, MAX(o.razao_social) AS gerador, MAX(o.municipio) AS municipio,
               MAX(t.ano_ultimo) AS ano, MAX(t.declarado) AS declarado, -- todos os resíduos do gerador, mesmo com um material no filtro
               (SELECT COUNT(*) FROM ofertas o2 WHERE o2.cnpj = o.cnpj AND o2.ano_ultimo >= {ANO_CORTE}) AS n_residuos,
               (SELECT COUNT(*) FROM ofertas o2 WHERE o2.cnpj = o.cnpj AND o2.ano_ultimo >= {ANO_CORTE}
                  AND o2.destino_atual = 'disposicao') AS n_aterro,
               MAX(eg.porte) AS porte_gerador, MAX(eg.telefone1) AS tel_gerador, MAX(eg.email) AS email_gerador,
               COALESCE(MAX(eg.ativa), 1) AS ativa
        FROM atendimentos t JOIN ofertas o ON o.cnpj = t.cnpj_cliente
        LEFT JOIN empresas eg ON eg.cnpj = o.cnpj
        WHERE t.cnpj_transportador = ? AND {onde}
        GROUP BY o.cnpj ORDER BY ativa DESC, declarado DESC, ano DESC, gerador LIMIT 300""", [cnpj] + params)
    return jsonify({"clientes": clientes, "destinos": destinos})


# --------------------------------------------------------------------------
# Telas: um único index.html que consome a API acima
# --------------------------------------------------------------------------
@app.get("/")
def inicio():
    return send_from_directory(app.static_folder, "inicio.html")      # pública


@app.get("/listas")
def listas():
    return send_from_directory(app.static_folder, "listas.html")      # as quatro listas, com contatos: só equipe


@app.get("/lista")
def lista():
    return redirect("/listas")      # tela antiga, aposentada (D23): links salvos continuam funcionando


if __name__ == "__main__":
    print(f"Área da equipe: http://localhost:5000/equipe  (senha em {equipe.ONDE_SENHA})")
    # O modo debug executa código de quem acessa: só ligue na sua máquina.
    app.run(debug=os.environ.get("BOLSA_DEBUG") == "1", port=5000)
