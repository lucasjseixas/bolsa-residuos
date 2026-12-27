"""
Parte pública do app: três perguntas (tenho, compro ou transporto resíduo).

O que sai daqui NUNCA inclui telefone, e-mail ou CNPJ de quem aparece na lista. Só a
primeira empresa de cada seção vai com nome; as outras saem mascaradas DAQUI (apresentar),
não no navegador. Cada empresa vai com um código opaco, que muda a cada busca; o pedido "Tenho interesse" devolve esse código, e só a
equipe vê o contato (app/equipe.py). Nome de empresário individual e de MEI é nome
de pessoa física: aparece como "Empresa individual".

Rotas:
  /api/publico/resumo    números, materiais e regiões da página inicial (só totais)
  /api/publico/opcoes    materiais e municípios dos campos
  /api/publico/busca     ?perfil=tenho|compro|transporto &material= &uf= &municipio=
  /api/publico/empresa   POST {cnpj}: os resíduos que a empresa declara
  /api/publico/pedido    POST: "Tenho interesse" ou correção de dados
"""
import hashlib
import hmac
import json
import re
from collections import Counter

import numpy as np
from flask import Blueprint, current_app, jsonify, request

import config
from app import equipe
from app.banco import linhas
from pipeline import familias, geo

bp = Blueprint("publico", __name__, url_prefix="/api/publico")
CORTE = config.ANO_CORTE
RAIO_KM = 100              # "perto", nos totais e no perfil transporto
RAIO_TRANSP_KM = 50        # o mesmo do passo 11
MAXIMO = 50                # nunca devolve a lista inteira
PERFIS = ("tenho", "compro", "transporto")
_CACHE: dict = {}


def cache(nome, calcular):
    chave = (str(config.BANCO), nome)
    if chave not in _CACHE:
        _CACHE[chave] = calcular()
    return _CACHE[chave]


def marcas(valores) -> str:
    return ",".join("?" * len(valores))


# ---------------------------------------------------------------- lugares
def lugares() -> dict:
    return cache("lugares", lambda: {(r["uf"], r["chave"]): r for r in linhas("SELECT * FROM municipios")})


def lugar(uf, municipio):
    return lugares().get((uf, geo.normalizar(municipio or "")))


def medir(itens: list[dict], origem: dict) -> list[dict]:
    """Acrescenta km (linha reta entre sedes) e o nome do município com acento."""
    pontos = [lugar(i["uf"], i["municipio"]) for i in itens]
    if not itens:
        return []
    km = geo.km(origem["lat"], origem["lon"], np.array([p["lat"] if p else np.nan for p in pontos], float),
                np.array([p["lon"] if p else np.nan for p in pontos], float))
    for i, p, k in zip(itens, pontos, km):
        i["km"] = None if np.isnan(k) else int(round(k))
        i["municipio"] = p["nome"] if p else str(i["municipio"]).title()
    return itens


# ------------------------------------------------- código opaco por empresa
# O código muda a cada busca (contexto). Se fosse fixo, bastaria comparar buscas: a
# empresa mascarada numa apareceria com nome em outra, com o mesmo código.
def contexto(perfil, material, uf, municipio) -> str:
    return "|".join([perfil or "", material or "", uf or "", geo.normalizar(municipio or "")])


def codigo(cnpj: str, ctx: str) -> str:
    return hmac.new(current_app.secret_key.encode(), f"{ctx}|{cnpj}".encode(), hashlib.sha256).hexdigest()[:20]


def cnpj_do_codigo(cod: str, ctx: str) -> str | None:
    todos = cache("cnpjs", lambda: [r["c"] for r in linhas(f"""
        SELECT cnpj AS c FROM ofertas WHERE ano_ultimo >= {CORTE} AND uf IN ({marcas(config.UFS_OFERTA)})
        UNION SELECT cnpj_destinador FROM demandas WHERE recupera = 1
        UNION SELECT cnpj FROM potenciais UNION SELECT cnpj FROM transporte_perfil""", tuple(config.UFS_OFERTA))])
    return next((c for c in todos if hmac.compare_digest(codigo(c, ctx), cod)), None) if len(cod) == 20 and cod.isalnum() and cod.isascii() else None


# ------------------------------------------------- o que cada linha pode mostrar
COM_NOME = 1               # por seção: só as primeiras vão com nome; as outras, mascaradas
CAMPOS = ("km", "municipio", "uf", "operacoes", "intermediario", "equivalente", "motivo", "cnae_perigoso")


def faixa(valor, cortes, unidade="") -> str:
    """Número em faixa: o valor exato é público no Ibama e identificaria a empresa."""
    if not valor:
        return ""
    fmt = lambda n: f"{n:,}".replace(",", ".")
    abaixo = [c for c in cortes if valor >= c]
    return f"mais de {fmt(abaixo[-1])}{unidade}" if abaixo else f"menos de {fmt(cortes[0])}{unidade}"


def apresentar(itens: list[dict], limite: int, ctx: str) -> list[dict]:
    """Corta a lista, troca o CNPJ pelo código e mascara. Lista FECHADA de campos: o que
    não está aqui não sai. O nome das mascaradas não é enviado de forma nenhuma: o
    borrão da tela é só um desenho sobre um texto fixo."""
    out = []
    for n, i in enumerate(itens[:limite]):
        r = {c: i[c] for c in CAMPOS if i.get(c) is not None}
        r["id"] = codigo(i["cnpj"], ctx)
        r["aterro"] = int(bool(i.get("n_aterro")))
        r["volume"] = faixa(i.get("toneladas"), (1, 10, 100, 1000, 10000), " t por ano")
        r["clientes"] = faixa(i.get("n_municipio") or i.get("n_perto"), (5, 20, 50), " empresas")
        r["no_municipio"] = int(bool(i.get("n_municipio")))
        r["tipos"] = faixa(i.get("n_residuos"), (5, 10, 20), " tipos de resíduo")
        if n < COM_NOME:
            # O nome antigo de empresário individual traz o CPF: na dúvida, esconde
            pf = (i.get("tipo_pessoa") not in (None, "Pessoa jurídica")
                  or re.search(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", i["nome"] or ""))
            r["nome"] = "Empresa individual" if pf else i["nome"]
        out.append(r)
    return out


# ---------------------------------------------------------------- material
def codigos_do_material(valor: str) -> tuple[list[str], list[str], str | None]:
    """(códigos exatos, códigos equivalentes, família) de "fam:vidro" ou "150107"."""
    if valor.startswith("fam:"):
        return list(familias.FAMILIAS.get(valor[4:], ("", []))[1]), [], valor[4:]
    fam = familias.FAMILIA_DO_CODIGO.get(valor)
    return [valor], [c for c in familias.FAMILIAS[fam][1] if c != valor] if fam else [], fam


# ------------------------------------------------- quem aparece em cada seção
ORDEM_FAIXA = lambda km: next((n for n, f in enumerate(config.FAIXAS_KM) if km is not None and km <= f), 9)
EMPRESA = "MAX(e.tipo_pessoa) AS tipo_pessoa"
# O Ibama guarda o nome antigo: firma de pessoa que virou LTDA sairia com o nome da pessoa
ATIVA = "COALESCE(e.ativa, 1) = 1"


def compradores(origem, material=None):
    exatos, equiv, _ = codigos_do_material(material) if material else ([], [], None)
    cods, params = exatos + equiv, []
    filtro = ""
    if material:
        filtro = f"AND d.cod_residuo IN ({marcas(cods)})"; params = cods
    itens = linhas(f"""
        SELECT d.cnpj_destinador AS cnpj, COALESCE(MAX(e.razao_social), MAX(d.razao_social)) AS nome, MAX(d.uf) AS uf, MAX(d.municipio) AS municipio,
               GROUP_CONCAT(DISTINCT d.operacoes) AS operacoes, MIN(d.intermediario) AS intermediario,
               SUM(d.n_geradores) AS peso, GROUP_CONCAT(DISTINCT d.cod_residuo) AS cods, {EMPRESA}
        FROM demandas d LEFT JOIN empresas e ON e.cnpj = d.cnpj_destinador
        WHERE d.recupera = 1 AND d.ativo_ibama = 1 AND d.ano_ultimo >= {CORTE} AND {ATIVA} {filtro}
          AND d.uf IN ({marcas(config.UFS_RECUPERADOR)})
        GROUP BY d.cnpj_destinador""", (*params, *sorted(config.UFS_RECUPERADOR)))
    for i in medir(itens, origem):
        seus = set(i.pop("cods").split(","))
        i["equivalente"] = int(bool(equiv) and not seus & set(exatos))
        i["n_materiais"] = len(seus)
    # Mesma lógica do passo 5: faixa de distância, quem usa de fato antes de quem repassa
    itens.sort(key=lambda i: (ORDEM_FAIXA(i["km"]), i["equivalente"], i["intermediario"], -(i["peso"] or 0), i["km"] or 9999))
    return itens


def potenciais(origem, familia):
    itens = linhas(f"""
        SELECT p.cnpj, e.razao_social AS nome, p.uf, p.municipio, p.motivo, p.evid_n, p.evid_total, e.tipo_pessoa
        FROM potenciais p JOIN empresas e ON e.cnpj = p.cnpj
        WHERE p.familia = ? AND p.pela_principal = 1""", (familia,)) if familia else []
    itens = [i for i in medir(itens, origem) if i["km"] is not None and i["km"] <= RAIO_KM]
    itens.sort(key=lambda i: (ORDEM_FAIXA(i["km"]), -i["evid_n"] / (i["evid_total"] + 5), i["km"], i["cnpj"]))
    return itens


def geradores(origem, material=None):
    params, filtro = [], ""
    if material:
        exatos, equiv, _ = codigos_do_material(material)
        params = exatos + equiv; filtro = f"AND o.cod_residuo IN ({marcas(params)})"
    itens = linhas(f"""
        SELECT o.cnpj, COALESCE(MAX(e.razao_social), MAX(o.razao_social)) AS nome, MAX(o.uf) AS uf, MAX(o.municipio) AS municipio,
               COUNT(*) AS n_residuos, SUM(o.destino_atual = 'disposicao') AS n_aterro,
               ROUND(SUM(CASE WHEN o.volume_suspeito = 0 THEN o.qtd_t_ano_ultimo END), 1) AS toneladas, {EMPRESA}
        FROM ofertas o LEFT JOIN empresas e ON e.cnpj = o.cnpj
        WHERE o.ano_ultimo >= {CORTE} AND {ATIVA} {filtro} AND o.uf IN ({marcas(config.UFS_OFERTA)})
        GROUP BY o.cnpj""", (*params, *sorted(config.UFS_OFERTA)))
    medir(itens, origem)
    # Dentro da faixa, primeiro quem hoje paga para descartar; depois o volume
    itens.sort(key=lambda i: (ORDEM_FAIXA(i["km"]), i["n_aterro"] == 0, -(i["toneladas"] or 0), i["km"] or 9999))
    return itens


def transportadoras(origem, perigoso: bool):
    """Quem já trabalha no município ou a até RAIO_TRANSP_KM (mesmos sinais do passo 11)."""
    itens = linhas("""SELECT l.cnpj, l.uf, l.chave AS municipio, l.n, l.peso FROM transporte_lugares l""")
    chave = geo.normalizar(origem["nome"])
    soma: dict = {}
    for i in medir(itens, origem):
        if i["km"] is None or i["km"] > RAIO_TRANSP_KM:
            continue
        s = soma.setdefault(i["cnpj"], {"n_municipio": 0, "n_perto": 0, "pm": 0, "pp": 0})
        s["n_perto"] += i["n"]; s["pp"] += i["peso"]
        if i["uf"] == origem["uf"] and geo.normalizar(i["municipio"]) == chave:
            s["n_municipio"] += i["n"]; s["pm"] += i["peso"]
    if not soma:
        return []
    cnpjs = list(soma)
    perfis = linhas(f"""SELECT t.cnpj, COALESCE(e.razao_social, t.razao_social) AS nome, t.uf, t.municipio, t.cnae_perigoso, e.tipo_pessoa
                        FROM transporte_perfil t LEFT JOIN empresas e ON e.cnpj = t.cnpj
                        WHERE t.cnpj IN ({marcas(cnpjs)}) AND {ATIVA}""", cnpjs)
    out = [{**p, **soma[p["cnpj"]]} for p in medir(perfis, origem)]
    out.sort(key=lambda i: (perigoso and not i["cnae_perigoso"], i["n_municipio"] == 0, -i.pop("pm"), -i.pop("pp"), i["cnpj"]))
    return out


# ------------------------------------------------------------------- rotas
@bp.get("/opcoes")
def opcoes():
    def montar():
        nomes = {r["cod_residuo"]: r["descricao"] for r in linhas(f"""
            SELECT DISTINCT r.cod_residuo, r.descricao FROM residuos r WHERE r.cod_residuo IN (
              SELECT cod_residuo FROM ofertas WHERE ano_ultimo >= {CORTE} AND uf IN ({marcas(config.UFS_OFERTA)})
              UNION SELECT cod_residuo FROM demandas WHERE recupera = 1 AND ano_ultimo >= {CORTE})
            ORDER BY 1""", tuple(config.UFS_OFERTA))}
        return {
            "grupos": [{"grupo": g, "itens": [{"valor": "fam:" + k, "nome": familias.NOME[k],
                                               "busca": familias.SINONIMOS.get(k, "") + " " + " ".join(familias.FAMILIAS[k][1])}
                                              for k in ks]} for g, ks in familias.GRUPOS.items()],
            "outros": [{"valor": c, "nome": f"{d} ({c})"} for c, d in nomes.items() if c not in familias.FAMILIA_DO_CODIGO],
            "municipios": [{"uf": r["uf"], "nome": r["nome"]} for r in linhas(
                f"SELECT uf, nome FROM municipios WHERE uf IN ({marcas(config.UFS_RECUPERADOR)}) ORDER BY nome, uf",
                sorted(config.UFS_RECUPERADOR))],
            "ufs_oferta": sorted(config.UFS_OFERTA), "edicao_receita": config.RECEITA_EDICAO}
    return jsonify(cache("opcoes", montar))


# Desenho (icones.svg) e foto (static/fotos/<chave>.webp) de cada grupo do menu
CHAVE_GRUPO = {
    "Metais": "metais", "Papel, plástico e vidro": "papel", "Madeira": "madeira", "Borracha e têxteis": "borracha",
    "Orgânicos": "organicos", "Óleos, tintas e solventes": "oleos", "Eletrônicos e pilhas": "eletronicos",
    "Construção, cinzas e fundição": "construcao"}
FOTOS = config.RAIZ / "app" / "static" / "fotos"


def fotos() -> dict:
    """{"madeira": "/static/fotos/madeira.webp?v=..."}: basta pôr o arquivo na pasta (docs/FOTOS.md)."""
    return {f.stem: f"/static/fotos/{f.name}?v={int(f.stat().st_mtime)}" for f in sorted(FOTOS.glob("*"))
            if f.suffix in (".webp", ".jpg", ".png") and f.stem in ("capa", *CHAVE_GRUPO.values())}


def montar_resumo() -> dict:
    """Só totais, com os mesmos filtros da busca. Nada por cidade nem por empresa."""
    ofertas = linhas(f"""
        SELECT o.cnpj, o.cod_residuo AS cod, o.municipio, o.destino_atual = 'disposicao' AS aterro
        FROM ofertas o LEFT JOIN empresas e ON e.cnpj = o.cnpj
        WHERE o.ano_ultimo >= {CORTE} AND {ATIVA} AND o.uf IN ({marcas(config.UFS_OFERTA)})""", sorted(config.UFS_OFERTA))
    recebem = linhas(f"""
        SELECT DISTINCT d.cnpj_destinador AS cnpj, d.uf, d.municipio
        FROM demandas d LEFT JOIN empresas e ON e.cnpj = d.cnpj_destinador
        WHERE d.recupera = 1 AND d.ativo_ibama = 1 AND d.ano_ultimo >= {CORTE} AND {ATIVA}
          AND d.uf IN ({marcas(config.UFS_RECUPERADOR)})""", sorted(config.UFS_RECUPERADOR))
    mapa = json.loads((config.RAIZ / "app" / "mapa_pr.json").read_text(encoding="utf-8"))
    regiao = {m: r["nome"] for r in mapa["regioes"] for m in r.pop("municipios")}
    grupo = {f: g for g, fs in familias.GRUPOS.items() for f in fs}
    por_grupo = {g: set() for g in grupo.values()}
    gera, aterra = ({r["nome"]: set() for r in mapa["regioes"]} for _ in range(2))
    materiais = {r["nome"]: set() for r in mapa["regioes"]}
    for o in ofertas:
        fam, reg = familias.FAMILIA_DO_CODIGO.get(o["cod"]), regiao.get(geo.normalizar(o["municipio"]))
        if fam:
            por_grupo[grupo[fam]].add(o["cnpj"])
        if reg:
            gera[reg].add(o["cnpj"])
            if o["aterro"]:
                aterra[reg].add(o["cnpj"])
            if fam:
                materiais[reg].add((fam, o["cnpj"]))
    compra = Counter(regiao.get(geo.normalizar(c["municipio"])) for c in recebem if c["uf"] == "PR")
    n_ofertas = len({o["cnpj"] for o in ofertas})
    estado = Counter(f for pares in materiais.values() for f, _ in pares)
    for r in mapa["regioes"]:
        n, total = r["nome"], max(len(gera[r["nome"]]), 1)
        aqui = Counter(f for f, _ in materiais[n])
        # Os mais comuns são iguais em todo o estado; interessa o que pesa mais AQUI do que na média
        tipicos = sorted((f for f in aqui if aqui[f] >= 20), key=lambda f: -(aqui[f] / total) / (estado[f] / n_ofertas))
        r.update(geradores=len(gera[n]), aterro=round(100 * len(aterra[n]) / total),
                 compradores=compra[n] if compra[n] >= 5 else None,      # um ou dois diria quem é
                 materiais=[familias.NOME[f] for f in tipicos[:3]])
    return {
        "numeros": {"geradores": n_ofertas, "compradores": len({c["cnpj"] for c in recebem}),
                    "residuos": len({o["cod"] for o in ofertas}),
                    "municipios": len({geo.normalizar(o["municipio"]) for o in ofertas})},
        "grupos": [{"nome": g, "chave": CHAVE_GRUPO[g], "geradores": len(por_grupo[g]),
                    "itens": [{"valor": "fam:" + f, "nome": familias.NOME[f]} for f in fs]}
                   for g, fs in familias.GRUPOS.items()],
        "mapa": mapa, "desde": CORTE}


@bp.get("/resumo")
def resumo():
    return jsonify({**cache("resumo", montar_resumo), "fotos": fotos()})


@bp.get("/busca")
def busca():
    perfil, material = request.args.get("perfil"), request.args.get("material", "")
    origem = lugar(request.args.get("uf", ""), request.args.get("municipio", ""))
    if perfil not in PERFIS or not origem:
        return jsonify({"erro": "Escolha o que você precisa e o município."}), 400
    if material and not re.fullmatch(r"fam:\w+|\d{6}", material) or (perfil != "transporto" and not material):
        return jsonify({"erro": "Escolha o material."}), 400
    try:
        limite = min(max(int(request.args.get("limite", 5)), 1), MAXIMO)
    except ValueError:
        limite = 5
    exatos, _, fam = codigos_do_material(material) if material else ([], [], None)
    perigoso = bool(exatos and linhas(f"SELECT MAX(perigoso) AS p FROM residuos WHERE cod_residuo IN ({marcas(exatos)})",
                                      exatos)[0]["p"])
    secoes = {}
    if perfil == "tenho":
        secoes["compradores"] = compradores(origem, material)
        secoes["potenciais"] = potenciais(origem, fam)
    elif perfil == "compro":
        secoes["geradores"] = geradores(origem, material)
    else:
        perto = lambda l: [i for i in l if i["km"] is not None and i["km"] <= RAIO_KM]
        secoes["geradores"] = perto(geradores(origem, material))
        secoes["compradores"] = perto(compradores(origem, material))
    if perfil != "transporto":
        secoes["transportadoras"] = transportadoras(origem, perigoso)
    if equipe.excedeu("busca", 120, 600):
        return jsonify({"erro": "Muitas buscas seguidas. Espere alguns minutos."}), 429
    ctx = contexto(perfil, material, origem["uf"], origem["nome"])
    return jsonify({"perigoso": perigoso, "municipio": origem["nome"], "uf": origem["uf"], "secoes": {
        nome: {"total": len(l), "perto": sum(i["km"] is not None and i["km"] <= RAIO_KM for i in l),
               "itens": apresentar(l, limite, ctx)} for nome, l in secoes.items()}})


@bp.post("/empresa")
def empresa():
    """A empresa digita o próprio CNPJ e vê o que declarou. POST: o CNPJ não fica no endereço."""
    if excedeu_consulta():
        return jsonify({"erro": "Muitas consultas seguidas. Tente de novo daqui a pouco."}), 429
    cnpj = re.sub(r"\D", "", str((request.get_json(silent=True) or {}).get("cnpj", "")))
    if len(cnpj) != 14:
        return jsonify({"erro": "Digite os 14 números do CNPJ."}), 400
    residuos = linhas(f"""
        SELECT o.cod_residuo, r.descricao, o.municipio, o.uf, o.perigoso, o.ano_ultimo AS ano,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE ROUND(o.qtd_t_ano_ultimo, 2) END AS toneladas,
               COALESCE(o.destino_atual, 'nao_informado') AS destino
        FROM ofertas o JOIN residuos r USING (cod_residuo)
        WHERE o.cnpj = ? AND o.ano_ultimo >= {CORTE} AND o.uf IN ({marcas(config.UFS_OFERTA)})
        ORDER BY (o.destino_atual = 'disposicao') DESC, toneladas DESC NULLS LAST""", (cnpj, *sorted(config.UFS_OFERTA)))
    if not residuos:
        return jsonify({"erro": "Não achamos resíduos declarados ao Ibama por esse CNPJ no Paraná desde "
                                f"{CORTE}. Busque pelo material."}), 404
    onde = lugar(residuos[0]["uf"], residuos[0]["municipio"])
    return jsonify({"uf": residuos[0]["uf"], "municipio": onde["nome"] if onde else residuos[0]["municipio"],
                    "residuos": residuos})


def excedeu_consulta() -> bool:
    return equipe.excedeu("empresa", 30, 600)


@bp.post("/pedido")
def pedido():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        return jsonify({"erro": "pedido inválido"}), 400
    campo = lambda k, n: str(d.get(k) or "").strip()[:n]
    correcao = d.get("perfil") == "correcao"
    alvo = None if correcao else cnpj_do_codigo(
        campo("id", 20), contexto(d.get("perfil"), campo("material_id", 40), campo("uf", 2), campo("municipio", 80)))
    if d.get("perfil") not in (*PERFIS, "correcao") or not (alvo or correcao):
        return jsonify({"erro": "pedido inválido"}), 400
    nome, telefone, email = campo("nome", 120), campo("telefone", 40), campo("email", 160)
    if not nome:
        return jsonify({"erro": "Informe seu nome.", "campo": "nome"}), 400
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"erro": "Confira o e-mail.", "campo": "email"}), 400
    if telefone and len(re.sub(r"\D", "", telefone)) < 10:
        return jsonify({"erro": "Confira o telefone, com DDD.", "campo": "telefone"}), 400
    if not (email or telefone):
        return jsonify({"erro": "Informe um telefone ou um e-mail.", "campo": "telefone"}), 400
    if correcao and not campo("mensagem", 1000):
        return jsonify({"erro": "Diga o que precisa ser corrigido.", "campo": "mensagem"}), 400
    if d.get("aceite") is not True:
        return jsonify({"erro": "Precisamos do seu aceite para guardar o contato.", "campo": "aceite"}), 400
    if equipe.excedeu("pedido", 20, 3600):
        return jsonify({"erro": "Muitos pedidos seguidos. Tente de novo mais tarde."}), 429
    con = equipe.pedidos()
    with con:
        con.execute("""INSERT INTO pedidos (perfil, material, local, alvo_cnpj, alvo_papel, nome, empresa, telefone, email, mensagem)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (d["perfil"], campo("material", 200), campo("local", 120), alvo, campo("papel", 40), nome,
                     campo("empresa", 160), telefone, email, campo("mensagem", 1000)))
    con.close()
    return jsonify({"ok": True})
