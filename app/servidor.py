"""
App da Bolsa de Resíduos Industriais: API JSON + telas do protótipo.

Uso:
    pip install -r requirements.txt
    python -m app.servidor            # abre em http://localhost:5000

O app só LÊ o banco gerado pelo pipeline (dados/saida/bolsa_residuos.sqlite).
Cada rota abaixo corresponde a uma parte da tela:

  /api/config          recorte (UFs com casamentos) e o que o banco tem
  /api/resumo          indicadores do topo
  /api/municipios      municípios de um estado (filtro)
  /api/residuos        tipos de resíduo de um estado, ou busca por nome
  /api/ofertas         ofertas (gerador x resíduo) com filtros e paginação
  /api/oferta/<cnpj>/<cod_residuo>
                       detalhe: compradores sugeridos, contatos e transportadores
  /api/compradores     quem recebe e recupera resíduo, com filtros
  /api/comprador/<cnpj>
                       detalhe: resíduos que recupera e geradores que podem fornecer
  /api/oportunidades   tabela da tela principal: com um_por_residuo=1, uma linha por
                       oferta com o melhor comprador; senão, oferta x comprador
  /api/oportunidades/outros    todos os compradores de uma oferta (linha aberta)
  /api/oportunidades/residuos  resíduos com oportunidade nos filtros (menu)
  /api/recuperadores   um item por recuperador e quantos geradores do PR o abasteceriam
  /api/recuperadores/<cnpj>/geradores   esses geradores (linha aberta)
  /api/recuperadores/residuos           resíduos do menu, por nº de recuperadores
  /api/oportunidades.csv
                       as mesmas linhas filtradas, todas, para o Excel

Filtros comuns na query string: uf, municipio, residuo, porte.
porte = "pequeno" (Micro e Pequeno, pela Receita) ou "grande" (Demais).
"""
import csv
import io
import re
import sqlite3
from pathlib import Path

from flask import Flask, Response, g, jsonify, request, send_from_directory

import config

app = Flask(__name__, static_folder=str(Path(__file__).parent / "static"))
ANO_CORTE = config.ANO_CORTE   # mesmas ofertas "recentes" usadas no casamento
POR_PAGINA = 50
PORTES = {"pequeno": ("Micro", "Pequeno"), "grande": ("Demais",)}


# --------------------------------------------------------------------------
# Conexão: uma por requisição, somente leitura
# --------------------------------------------------------------------------
def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(f"file:{config.BANCO}?mode=ro", uri=True)
        g.db.row_factory = sqlite3.Row
        tabelas = {r[0] for r in g.db.execute("SELECT name FROM sqlite_master")}
        g.tem_empresas = "empresas" in tabelas   # contatos e porte só após o passo 3
    return g.db


@app.teardown_appcontext
def fechar(_):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def linhas(sql: str, params=()) -> list[dict]:
    return [dict(r) for r in db().execute(sql, params)]


def filtros(prefixo: str, col_cnpj: str, com_residuo=True):
    """WHERE de estado, município, resíduo e porte a partir da query string."""
    db()
    cond, params = [], []
    if uf := request.args.get("uf"):
        cond.append(f"{prefixo}.uf = ?"); params.append(uf)
    if mun := request.args.get("municipio"):
        cond.append(f"{prefixo}.municipio = ?"); params.append(mun.upper())
    if com_residuo and (res := request.args.get("residuo")):
        cond.append(f"{prefixo}.cod_residuo = ?"); params.append(res)
    if g.tem_empresas and (portes := PORTES.get(request.args.get("porte", ""))):
        marc = ",".join("?" * len(portes))
        cond.append(f"""EXISTS (SELECT 1 FROM empresas ep WHERE ep.cnpj = {prefixo}.{col_cnpj}
                                     AND ep.porte IN ({marc}))""")
        params += portes
    return cond, params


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


@app.get("/api/resumo")
def resumo():
    cond, params = filtros("o", "cnpj")
    onde = " AND ".join([f"o.ano_ultimo >= {ANO_CORTE}"] + cond)
    of = db().execute(f"""
        SELECT COUNT(*) AS ofertas,
               COUNT(DISTINCT o.cnpj) AS geradores,
               SUM(CASE WHEN o.volume_suspeito = 0 THEN o.qtd_t_ano_ultimo END) AS toneladas,
               SUM(o.destino_atual = 'disposicao') AS vao_para_disposicao,
               SUM(EXISTS (SELECT 1 FROM casamentos c WHERE c.cnpj_gerador = o.cnpj
                           AND c.cod_residuo = o.cod_residuo AND c.posicao IS NOT NULL)) AS com_comprador
        FROM ofertas o WHERE {onde}""", params).fetchone()
    cond_d, params_d = filtros("d", "cnpj_destinador")
    onde_d = " AND ".join(["d.recupera = 1", f"d.ano_ultimo >= {ANO_CORTE}"] + cond_d)
    dem = db().execute(f"""SELECT COUNT(DISTINCT d.cnpj_destinador) AS compradores
                           FROM demandas d WHERE {onde_d}""", params_d).fetchone()
    return jsonify({**dict(of), **dict(dem)})


@app.get("/api/municipios")
def municipios():
    uf = request.args.get("uf", "")
    if request.args.get("tipo") == "comprador":
        sql = f"""SELECT DISTINCT municipio FROM demandas WHERE uf = ? AND recupera = 1
                  AND ano_ultimo >= {ANO_CORTE} ORDER BY 1"""
    else:
        sql = f"SELECT DISTINCT municipio FROM ofertas WHERE uf = ? AND ano_ultimo >= {ANO_CORTE} ORDER BY 1"
    return jsonify([r["municipio"] for r in linhas(sql, (uf,))])


@app.get("/api/residuos")
def residuos():
    """Com ?uf=, os resíduos que aparecem no estado (ofertas, ou compradores
    com ?tipo=comprador); com ?q=, busca por código ou nome no catálogo."""
    if uf := request.args.get("uf"):
        if request.args.get("tipo") == "comprador":
            sql = f"""SELECT r.cod_residuo, r.descricao, COUNT(*) AS n
                      FROM demandas d JOIN residuos r USING (cod_residuo)
                      WHERE d.uf = ? AND d.recupera = 1 AND d.ano_ultimo >= {ANO_CORTE}
                      GROUP BY r.cod_residuo ORDER BY n DESC LIMIT 400"""
        else:
            sql = f"""SELECT r.cod_residuo, r.descricao, COUNT(*) AS n
                      FROM ofertas o JOIN residuos r USING (cod_residuo)
                      WHERE o.uf = ? AND o.ano_ultimo >= {ANO_CORTE}
                      GROUP BY r.cod_residuo ORDER BY n DESC LIMIT 400"""
        return jsonify(linhas(sql, (uf,)))
    q = f"%{request.args.get('q', '').strip()}%"
    return jsonify(linhas("""
        SELECT cod_residuo, descricao, perigoso, n_geradores, n_recuperadores
        FROM residuos WHERE cod_residuo LIKE ? OR descricao LIKE ?
        ORDER BY n_geradores DESC LIMIT 30""", (q, q)))


@app.get("/api/ofertas")
def ofertas():
    cond, params = filtros("o", "cnpj")
    cond.insert(0, f"o.ano_ultimo >= {ANO_CORTE}")
    if request.args.get("so_disposicao") == "1":
        cond.append("o.destino_atual = 'disposicao'")     # melhor oportunidade
    # "oportunidade" (padrão): primeiro o que tem comprador sugerido e hoje vai
    # para aterro/incineração; "volume": só pelo volume declarado.
    ordem = ("(o.volume_suspeito = 0) DESC, o.qtd_t_ano_ultimo DESC"
             if request.args.get("ordem") == "volume" else
             "(n_compradores > 0) DESC, (o.destino_atual = 'disposicao') DESC, "
             "(o.volume_suspeito = 0) DESC, o.qtd_t_ano_ultimo DESC")
    porte = "e.porte, e.tipo_pessoa" if g.tem_empresas else "NULL AS porte, NULL AS tipo_pessoa"
    junta = "LEFT JOIN empresas e ON e.cnpj = o.cnpj" if g.tem_empresas else ""
    sql = f"""
        SELECT o.cnpj, o.razao_social, o.uf, o.municipio, o.atividade,
               o.cod_residuo, r.descricao AS residuo, o.perigoso, o.ano_ultimo,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END AS toneladas,
               o.qtd_ano_ultimo, o.unidade, o.destino_atual, o.destinador_atual,
               o.volume_suspeito, {porte},
               (SELECT COUNT(*) FROM casamentos c
                 WHERE c.cnpj_gerador = o.cnpj AND c.cod_residuo = o.cod_residuo
                   AND c.posicao IS NOT NULL) AS n_compradores
        FROM ofertas o JOIN residuos r USING (cod_residuo) {junta}
        WHERE {' AND '.join(cond)}
        ORDER BY {ordem}
        LIMIT {POR_PAGINA} OFFSET {(pagina() - 1) * POR_PAGINA}"""
    return jsonify(linhas(sql, params))


@app.get("/api/oferta/<cnpj>/<cod_residuo>")
def oferta(cnpj, cod_residuo):
    o = linhas("""SELECT o.*, r.descricao AS residuo FROM ofertas o
                  JOIN residuos r USING (cod_residuo)
                  WHERE o.cnpj = ? AND o.cod_residuo = ?""", (cnpj, cod_residuo))
    if not o:
        return jsonify({"erro": "oferta não encontrada"}), 404
    o = o[0]
    contato = "e.telefone1, e.email, e.porte," if g.tem_empresas else ""
    junta = "LEFT JOIN empresas e ON e.cnpj = c.cnpj_destinador" if g.tem_empresas else ""
    sugestoes = linhas(f"""
        SELECT c.posicao, c.proximidade, c.distancia_km, c.ja_atende, c.cnpj_destinador,
               d.razao_social, d.uf, d.municipio, d.operacoes, d.intermediario,
               d.qtd_t_recente, d.n_geradores, {contato} d.atividade
        FROM casamentos c
        JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador
                       AND d.cod_residuo = c.cod_residuo
        {junta}
        WHERE c.cnpj_gerador = ? AND c.cod_residuo = ? AND c.posicao IS NOT NULL
        ORDER BY c.posicao""", (cnpj, cod_residuo))
    gerador = (linhas("SELECT * FROM empresas WHERE cnpj = ?", (cnpj,))
               if g.tem_empresas else [])
    transp = linhas(f"""SELECT cnpj, razao_social, municipio, n_clientes, ano_ultimo
                        FROM transportadores
                        WHERE uf = ? AND ativo_ibama = 1 AND ano_ultimo >= {ANO_CORTE}
                        ORDER BY (municipio = ?) DESC, n_clientes DESC LIMIT 5""",
                    (o["uf"], o["municipio"]))
    return jsonify({"oferta": o, "gerador": gerador[0] if gerador else None,
                    "sugestoes": sugestoes, "transportadores": transp})


@app.get("/api/compradores")
def compradores():
    cond, params = filtros("d", "cnpj_destinador")
    cond += ["d.recupera = 1", f"d.ano_ultimo >= {ANO_CORTE}"]
    extra = "MAX(e.porte) AS porte, MAX(e.telefone1) AS telefone1, MAX(e.email) AS email," \
        if g.tem_empresas else ""
    junta = "LEFT JOIN empresas e ON e.cnpj = d.cnpj_destinador" if g.tem_empresas else ""
    return jsonify(linhas(f"""
        SELECT d.cnpj_destinador AS cnpj, MAX(d.razao_social) AS razao_social,
               MAX(d.uf) AS uf, MAX(d.municipio) AS municipio, {extra}
               COUNT(*) AS n_residuos, SUM(d.n_geradores) AS n_geradores,
               SUM(d.qtd_t_recente) AS toneladas, MIN(d.intermediario) AS intermediario,
               GROUP_CONCAT(DISTINCT d.operacoes) AS operacoes,
               (SELECT COUNT(*) FROM casamentos c WHERE c.cnpj_destinador = d.cnpj_destinador
                  AND c.posicao IS NOT NULL) AS n_sugestoes
        FROM demandas d {junta}
        WHERE {' AND '.join(cond)}
        GROUP BY d.cnpj_destinador
        ORDER BY MIN(d.intermediario), n_sugestoes DESC, n_geradores DESC   -- quem só repassa (R12) por último
        LIMIT {POR_PAGINA} OFFSET {(pagina() - 1) * POR_PAGINA}""", params))


@app.get("/api/comprador/<cnpj>")
def comprador(cnpj):
    db()
    residuos_rec = linhas(f"""
        SELECT d.cod_residuo, r.descricao AS residuo, d.operacoes, d.intermediario,
               d.qtd_t_recente, d.n_geradores, d.uf, d.municipio, d.razao_social
        FROM demandas d JOIN residuos r USING (cod_residuo)
        WHERE d.cnpj_destinador = ? AND d.recupera = 1 AND d.ano_ultimo >= {ANO_CORTE}
        ORDER BY d.n_geradores DESC""", (cnpj,))
    if not residuos_rec:
        return jsonify({"erro": "comprador não encontrado"}), 404
    contato = "eg.porte, eg.telefone1, eg.email," if g.tem_empresas else ""
    junta = "LEFT JOIN empresas eg ON eg.cnpj = o.cnpj" if g.tem_empresas else ""
    # Geradores do recorte (UFS_OFERTA) a quem este comprador foi sugerido
    fornecedores = linhas(f"""
        SELECT o.cnpj, o.razao_social, o.municipio, o.uf, r.descricao AS residuo,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END AS toneladas,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_ano_ultimo END AS qtd_ano_ultimo,
               o.unidade, o.destino_atual, c.distancia_km, c.ja_atende, c.posicao, {contato} o.cod_residuo
        FROM casamentos c
        JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo
        JOIN residuos r ON r.cod_residuo = c.cod_residuo
        {junta}
        WHERE c.cnpj_destinador = ? AND c.posicao IS NOT NULL
        ORDER BY c.ja_atende, (o.destino_atual = 'disposicao') DESC, c.distancia_km
        LIMIT 30""", (cnpj,))
    empresa = (linhas("SELECT * FROM empresas WHERE cnpj = ?", (cnpj,)) if g.tem_empresas else [])
    return jsonify({"empresa": empresa[0] if empresa else None, "residuos": residuos_rec,
                    "fornecedores": fornecedores})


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
    JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_residuo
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
      max_pos=1..5      sem um_por_residuo: até quantos compradores por resíduo
      uf, municipio, cod_residuo, porte (do gerador: pequeno|grande), busca
      (parte do nome do gerador ou do comprador), toneladas_min, km_max,
      so_disposicao=1, esconder_ja_atende=1
    """
    db()
    if not g.tem_empresas:
        raise RuntimeError("tabela empresas ausente: rode os passos 2 e 3")
    try:
        max_pos = min(max(int(request.args.get("max_pos", 5)), 1), 5)
    except ValueError:
        max_pos = 5
    esconder = request.args.get("esconder_ja_atende") == "1"
    cond = ["c.posicao IS NOT NULL", f"o.ano_ultimo >= {ANO_CORTE}"]
    params: list = []
    um_por_residuo = request.args.get("um_por_residuo") == "1"
    if not um_por_residuo:
        cond.append("c.posicao <= ?"); params.append(max_pos)
    if uf := request.args.get("uf"):
        cond.append("o.uf = ?"); params.append(uf)
    if mun := request.args.get("municipio"):
        cond.append("o.municipio = ?"); params.append(mun.upper())
    if not ignorar_residuo and (res := request.args.get("cod_residuo")):
        cond.append("o.cod_residuo = ?"); params.append(res)
    if portes := PORTES.get(request.args.get("porte", "")):
        cond.append(f"""EXISTS (SELECT 1 FROM empresas ep WHERE ep.cnpj = o.cnpj
                                 AND ep.porte IN ({",".join("?" * len(portes))}))""")
        params += portes
    if busca := request.args.get("busca", "").strip():
        cond.append("(o.razao_social LIKE ? OR c.cnpj_destinador IN "
                    "(SELECT cnpj_destinador FROM demandas WHERE razao_social LIKE ?))")
        params += [f"%{busca}%"] * 2
    if (t := _numero("toneladas_min")) is not None:
        cond.append("o.volume_suspeito = 0 AND o.qtd_t_ano_ultimo >= ?"); params.append(t)
    if (k := _numero("km_max")) is not None:
        cond.append("c.distancia_km <= ?"); params.append(k)
    if request.args.get("so_disposicao") == "1":
        cond.append("o.destino_atual = 'disposicao'")
    if esconder:
        cond.append("c.ja_atende = 0")
    if um_por_residuo:
        # O "melhor" é o de menor posição ENTRE os que passam nos filtros do
        # comprador (novo, distância, nome); senão um 2º colocado a 30 km
        # sumiria só porque o 1º está a 200 km.
        sub, sub_p = ["c2.posicao IS NOT NULL"], []
        if esconder:
            sub.append("c2.ja_atende = 0")
        if k is not None:
            sub.append("c2.distancia_km <= ?"); sub_p.append(k)
        if busca:
            sub.append("(o.razao_social LIKE ? OR c2.cnpj_destinador IN "
                       "(SELECT cnpj_destinador FROM demandas WHERE razao_social LIKE ?))")
            sub_p += [f"%{busca}%"] * 2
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
    ("d.", "JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_residuo"),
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
    n_comp = f"""(SELECT COUNT(*) FROM casamentos c3 WHERE c3.cnpj_gerador = c.cnpj_gerador
                  AND c3.cod_residuo = c.cod_residuo AND c3.posicao IS NOT NULL {so_novos}) AS n_compradores"""
    dados_ = linhas(f"SELECT {_op_select()}, {n_comp} {OP_FROM} WHERE c.rowid IN ({marc}) ORDER BY {ordem}", ids)
    return jsonify({"last_page": ult, "last_row": total, "data": dados_})


@app.get("/api/oportunidades/outros")
def oportunidades_outros():
    """Todos os compradores sugeridos para um resíduo de um gerador (linha expandida)."""
    db()
    so_novos = "AND c.ja_atende = 0" if request.args.get("esconder_ja_atende") == "1" else ""
    return jsonify(linhas(f"""SELECT {_op_select()} {OP_FROM}
        WHERE c.cnpj_gerador = ? AND c.cod_residuo = ? AND c.posicao IS NOT NULL {so_novos}
        ORDER BY c.posicao""", (request.args.get("cnpj", ""), request.args.get("cod_residuo", ""))))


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
    if busca := request.args.get("busca", "").strip():
        digitos = re.sub(r"\D", "", busca)
        if len(digitos) >= 8:
            cond.append("c.cnpj_destinador LIKE ?"); params.append(f"{digitos}%")
        else:
            cond.append("d.razao_social LIKE ?"); params.append(f"%{busca}%")
    if request.args.get("sem_intermediario") == "1":
        cond.append("d.intermediario = 0")
    if not ignorar_residuo and (res := request.args.get("cod_residuo")):
        cond.append("c.cod_residuo = ?"); params.append(res)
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
    CROSS JOIN casamentos c ON c.cnpj_destinador = d.cnpj_destinador AND c.cod_residuo = d.cod_residuo
    CROSS JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo"""
    return """FROM casamentos c
    JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo
    JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_residuo"""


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
                         COUNT(DISTINCT c.cod_residuo) AS n_residuos,
                         GROUP_CONCAT(DISTINCT c.cod_residuo) AS residuos,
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
               c.distancia_km AS km, c.posicao, c.ja_atende,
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
# Telas: um único index.html que consome a API acima
# --------------------------------------------------------------------------
@app.get("/")
def inicio():
    return send_from_directory(app.static_folder, "index.html")      # tabela tipo planilha


@app.get("/lista")
def lista():
    return send_from_directory(app.static_folder, "lista.html")      # lista + detalhe (versão anterior)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
