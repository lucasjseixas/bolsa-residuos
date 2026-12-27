"""
Passo 4: monta o banco SQLite da bolsa a partir dos dados baixados.

Uso:  python -m pipeline.p04_montar_banco

Gera dados/saida/bolsa_residuos.sqlite com estas tabelas (detalhes de cada
coluna na documentação técnica):

  residuos        catálogo de códigos de resíduo (Lista Brasileira de Resíduos)
  declaracoes     todas as declarações de geração do Ibama, normalizadas
  ofertas         1 linha por gerador x resíduo: volume recente e destino atual
  demandas        1 linha por destinador x resíduo: quanto recebe e como trata
  transportadores operadores de transporte declarados ao Ibama
  transportes     1 linha por transportador x cliente atendido (Ibama)
  armazenadores   operadores de armazenagem declarados ao Ibama
  empresas        cadastro da Receita (CNAE, porte, tipo de pessoa e contatos
                  já filtrados pela LGPD) - se baixado

Regras de normalização:
  - CNPJ guardado só com os 14 dígitos.
  - Quantidade "1.234,56" -> 1234.56. Quilos viram toneladas (coluna qtd_t);
    litros e unidades ficam na unidade original (qtd + unidade).
  - UF por extenso vira sigla (config.UF_SIGLA).
  - "Ativa" na situação cadastral do Ibama = cadastro ativo no CTF.
"""
import re
import sqlite3

import pandas as pd

import config

ANOS_RECENTES = 3   # janela usada para medir o volume "atual" de cada oferta


# --------------------------------------------------------------------------
# Funções de limpeza
# --------------------------------------------------------------------------
def so_digitos(serie: pd.Series) -> pd.Series:
    return serie.fillna("").str.replace(r"\D", "", regex=True)


def numero_br(serie: pd.Series) -> pd.Series:
    """'4.800,00' -> 4800.0 (formato brasileiro do Ibama)."""
    s = serie.fillna("").str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    return pd.to_numeric(s, errors="coerce")


def unidade_curta(serie: pd.Series) -> pd.Series:
    """Unifica os nomes de unidade do Ibama em kg, L ou un."""
    s = serie.fillna("").str.lower()
    return s.map(lambda u: "kg" if u.startswith("kilo") else
                 ("L" if u.startswith("litro") else
                  ("un" if u.startswith("unid") else
                   ("t" if u.startswith("ton") else u))))


def toneladas(qtd: pd.Series, unidade: pd.Series) -> pd.Series:
    """Converte para toneladas só o que é massa; o resto fica vazio."""
    return qtd.where(unidade == "t", qtd / 1000).where(unidade.isin(["kg", "t"]))


def ler_ibama(nome: str) -> pd.DataFrame:
    return pd.read_csv(config.BRUTOS_IBAMA / f"{nome}.csv", sep=";", dtype=str,
                       encoding="utf-8", on_bad_lines="skip")


def uf(serie: pd.Series) -> pd.Series:
    return serie.str.upper().map(config.UF_SIGLA).fillna(serie)


# --------------------------------------------------------------------------
# Montagem de cada tabela
# --------------------------------------------------------------------------
def montar_declaracoes() -> pd.DataFrame:
    g = ler_ibama("residuoSolidosGerador")
    d = pd.DataFrame({
        "cnpj": so_digitos(g["CNPJ do gerador"]),
        "razao_social": g["Razão Social do gerador"],
        "uf": uf(g["Estado"]),
        "municipio": g["Município"],
        "categoria": g["Categoria de Atividade"],
        "atividade": g["Detalhe"],
        "ano": pd.to_numeric(g["Ano da geração"], errors="coerce").astype("Int64"),
        "cod_residuo": g["Cód. Resíduo"].str.strip(),
        "residuo": g["Tipo de Resíduo"],
        "qtd": numero_br(g["Quantidade Gerada"]),
        "unidade": unidade_curta(g["Unidade"]),
        "perigoso": (g["Classificação Resíduo"] == "Perigoso").astype(int),
        "ativo_ibama": (g["Situação Cadastral"] == "Ativa").astype(int),
    })
    d["qtd_t"] = toneladas(d["qtd"], d["unidade"])
    return d


def montar_destinacoes() -> pd.DataFrame:
    x = ler_ibama("residuoSolidosDestinador")
    d = pd.DataFrame({
        "cnpj_destinador": so_digitos(x["CNPJ do destinador"]),
        "razao_destinador": x["Razão Social do destinador"],
        "uf": uf(x["Estado"]),
        "municipio": x["Município"],
        "atividade": x["Detalhe"],
        "cnpj_gerador": so_digitos(x["CNPJ do gerador do resíduo"]),
        "cod_residuo": x["Cód. Resíduo"].str.strip(),
        "residuo": x["Desc. Resíduo"],
        "ano": pd.to_numeric(x["Ano - destinação"], errors="coerce").astype("Int64"),
        "qtd": numero_br(x["Quant. destinada"]),
        "unidade": unidade_curta(x["Unidade"]),
        # Código da operação: R* = recuperação/reciclagem, D* = disposição
        "operacao": x["Tipo de destinação"].str.extract(r"^([RD]\d+)")[0],
        "operacao_desc": x["Tipo de destinação"],
        "ativo_ibama": (x["Situação Cadastral"] == "Ativa").astype(int),
    })
    d["qtd_t"] = toneladas(d["qtd"], d["unidade"])
    d["recupera"] = d["operacao"].fillna("").str.startswith("R").astype(int)
    return d


def montar_residuos(decl: pd.DataFrame, dest: pd.DataFrame) -> pd.DataFrame:
    """Catálogo: código, descrição mais frequente, perigoso e contagens."""
    base = pd.concat([decl[["cod_residuo", "residuo"]], dest[["cod_residuo", "residuo"]]])
    desc = (base.dropna().groupby("cod_residuo")["residuo"]
            .agg(lambda s: s.value_counts().index[0]))
    perig = decl.groupby("cod_residuo")["perigoso"].max()
    n_ger = decl.groupby("cod_residuo")["cnpj"].nunique()
    n_dest = dest[dest.recupera == 1].groupby("cod_residuo")["cnpj_destinador"].nunique()
    r = pd.DataFrame({"descricao": desc, "perigoso": perig,
                      "n_geradores": n_ger, "n_recuperadores": n_dest})
    r = r.fillna({"perigoso": 0, "n_geradores": 0, "n_recuperadores": 0})
    r["capitulo"] = r.index.str[:2]   # 2 primeiros dígitos = capítulo da lista
    return r.reset_index().rename(columns={"index": "cod_residuo"})


def montar_ofertas(decl: pd.DataFrame, dest: pd.DataFrame) -> pd.DataFrame:
    """
    Uma oferta = um gerador declarando um resíduo. Medimos:
      ano_ultimo        último ano em que declarou o resíduo
      qtd_t_ano_ultimo  toneladas declaradas nesse ano (massa)
      qtd_media_t       média anual nas últimas ANOS_RECENTES declarações
      destino_atual     como esse resíduo do gerador foi tratado na última
                        destinação registrada: "recuperacao", "disposicao"
                        ou vazio (sem registro de destinação)
    Uma oferta que hoje vai para disposição (aterro, incineração) é a melhor
    oportunidade comercial: dá para trocar custo de descarte por receita.
    """
    chaves = ["cnpj", "cod_residuo"]
    ultimo = decl.groupby(chaves)["ano"].max().rename("ano_ultimo")
    d = decl.join(ultimo, on=chaves)
    # min_count=1: resíduo declarado só em litros ou unidades fica com
    # toneladas VAZIAS (e não 0), para não parecer volume zero.
    no_ultimo = d[d.ano == d.ano_ultimo].groupby(chaves).agg(
        qtd_t_ano_ultimo=("qtd_t", "sum"), n_massa=("qtd_t", "count"),
        qtd_ano_ultimo=("qtd", "sum"), unidade=("unidade", "first"))
    no_ultimo["qtd_t_ano_ultimo"] = no_ultimo.qtd_t_ano_ultimo.where(no_ultimo.pop("n_massa") > 0)
    recentes = d[d.ano > d.ano_ultimo - ANOS_RECENTES]
    media = (recentes.groupby(chaves + ["ano"])["qtd_t"].sum()
             .groupby(level=[0, 1]).mean().rename("qtd_media_t"))
    info = (decl.sort_values("ano").groupby(chaves)
            .agg(razao_social=("razao_social", "last"), uf=("uf", "last"),
                 municipio=("municipio", "last"), atividade=("atividade", "last"),
                 perigoso=("perigoso", "max"), ativo_ibama=("ativo_ibama", "last"),
                 anos_declarados=("ano", "nunique")))
    of = info.join([ultimo, no_ultimo, media]).reset_index()

    # Destino atual: última destinação registrada para o par gerador x resíduo
    dd = dest[dest.cnpj_gerador.str.len() == 14].sort_values("ano")
    ult_dest = (dd.groupby(["cnpj_gerador", "cod_residuo"])
                .agg(recupera=("recupera", "last"), operacao_atual=("operacao", "last"),
                     destinador_atual=("razao_destinador", "last"))
                .reset_index().rename(columns={"cnpj_gerador": "cnpj"}))
    of = of.merge(ult_dest, on=chaves, how="left")
    of["destino_atual"] = of["recupera"].map({1: "recuperacao", 0: "disposicao"})

    # Volume suspeito: as declarações são autodeclaradas e há erros de unidade
    # (ex.: quilos lançados como toneladas). Marcamos como suspeita a oferta
    # que passa de 10.000 t no ano E de 100 vezes a mediana daquele resíduo.
    # Ela continua no banco, mas o app e o ranking não usam o volume dela.
    mediana = of.groupby("cod_residuo")["qtd_t_ano_ultimo"].transform("median")
    of["volume_suspeito"] = ((of["qtd_t_ano_ultimo"] > 10_000)
                             & (of["qtd_t_ano_ultimo"] > 100 * mediana)).astype(int)
    return of.drop(columns=["recupera"])


def montar_demandas(dest: pd.DataFrame) -> pd.DataFrame:
    """
    Uma demanda = um destinador que recebe um resíduo. O que interessa à bolsa
    são os que RECUPERAM (operação R): eles usam o resíduo como insumo.
    intermediario = 1 quando as únicas operações R são de intercâmbio ou
    acumulação (config.OPERACOES_INTERMEDIARIO): repassa, não recupera.
    """
    chaves = ["cnpj_destinador", "cod_residuo"]
    ultimo = dest.groupby(chaves)["ano"].max().rename("ano_ultimo")
    d = dest.join(ultimo, on=chaves)
    recentes = d[d.ano > d.ano_ultimo - ANOS_RECENTES]
    agg = recentes.groupby(chaves).agg(
        qtd_t_recente=("qtd_t", "sum"), n_geradores=("cnpj_gerador", "nunique"))
    info = (dest.sort_values("ano").groupby(chaves)
            .agg(razao_social=("razao_destinador", "last"), uf=("uf", "last"),
                 municipio=("municipio", "last"), atividade=("atividade", "last"),
                 recupera=("recupera", "max"), ativo_ibama=("ativo_ibama", "last"),
                 operacoes=("operacao", lambda s: ",".join(sorted(set(s.dropna()))))))
    out = info.join([ultimo, agg]).reset_index()
    ops_r = out["operacoes"].str.split(",").map(lambda l: {o for o in l if o.startswith("R")})
    out["intermediario"] = ops_r.map(
        lambda s: int(bool(s) and s <= config.OPERACOES_INTERMEDIARIO))
    return out


def ler_transportes() -> pd.DataFrame:
    t = ler_ibama("residuoSolidosTransportador")
    t["cnpj"] = so_digitos(t["CNPJ do transportador"])
    t["ano"] = pd.to_numeric(t["Ano"], errors="coerce").astype("Int64")
    return t


def montar_transportes(t: pd.DataFrame) -> pd.DataFrame:
    """Quem cada transportador já atendeu: base da tela de transportadoras.
    O Ibama não informa o resíduo nem a quantidade transportada."""
    t = t.assign(cnpj_cliente=so_digitos(t["CNPJ da origem"]))
    t = t[(t.cnpj_cliente.str.len() == 14) & (t.cnpj_cliente != t.cnpj)]
    return (t.sort_values("ano").groupby(["cnpj", "cnpj_cliente"])
            .agg(cliente=("Razão social da origem", "last"), ano_ultimo=("ano", "max"),
                 anos=("ano", "nunique"))
            .reset_index().rename(columns={"cnpj": "cnpj_transportador"}))


def montar_transportadores(t: pd.DataFrame) -> pd.DataFrame:
    g = t.sort_values("ano").groupby("cnpj").agg(
        razao_social=("Razão Social do transportador", "last"),
        uf=("Estado", "last"), municipio=("Município", "last"),
        n_clientes=("CNPJ da origem", "nunique"), ano_ultimo=("ano", "max"),
        ativo_ibama=("Situação Cadastral", lambda s: int(s.iloc[-1] == "Ativa")))
    g["uf"] = uf(g["uf"])
    return g.reset_index()


def montar_armazenadores() -> pd.DataFrame:
    a = ler_ibama("residuoSolidosArmazenador")
    a["cnpj"] = so_digitos(a["CNPJ do armazenador"])
    a["ano"] = pd.to_numeric(a["Ano da destinação"], errors="coerce")
    g = a.sort_values("ano").groupby("cnpj").agg(
        razao_social=("Razão Social do Armazenador", "last"),
        uf=("Estado", "last"), municipio=("Município", "last"),
        n_residuos=("Cód. Resíduo", "nunique"), ano_ultimo=("ano", "max"))
    g["uf"] = uf(g["uf"])
    return g.reset_index()


def telefone_valido(tel: pd.Series) -> pd.Series:
    """Descarta números de preenchimento, como 99999-9999 ou 99900-0000:
    cinco ou mais algarismos iguais seguidos. (3222-0000 e 3222-3333 passam:
    finais 0000 são comuns em PABX.)"""
    num = tel.str.replace(r"\D", "", regex=True).str[-9:]
    repetido = num.map(lambda n: re.search(r"(\d)\1{4,}", n) is not None)
    return (num.str.len() >= 8) & ~repetido


def email_valido(email: pd.Series) -> pd.Series:
    local = email.str.split("@").str[0].fillna("")
    dominio = email.str.split("@").str[1].fillna("")
    falso = local.str.fullmatch(r"x+|teste|nao|naotem|nt|sem|0+") | dominio.str.startswith("xxx")
    return email.str.contains("@", regex=False) & ~falso


def limpar_contatos(e: pd.DataFrame) -> pd.DataFrame:
    """
    Regras de LGPD (DECISOES.md). A coluna contato_omitido diz o porquê
    quando o contato foi apagado; vazio = contato liberado.
      - MEI e empresário individual: telefone e e-mail apagados (dado da
        pessoa física). O empresário individual não MEI CONTINUA na
        prospecção; o MEI sai (coluna prospectar).
      - Valor de preenchimento (99999-9999, xxx@xxx): apagado.
      - Contato repetido em CONFIG.CONTATO_COMPARTILHADO_MIN empresas ou mais
        (raízes de CNPJ diferentes): contador ou escritório, apagado.
    """
    e = e.copy()
    e["contato_omitido"] = ""
    pf = e["tipo_pessoa"] != "Pessoa jurídica"
    e.loc[pf, "contato_omitido"] = "pessoa física (" + e.loc[pf, "tipo_pessoa"] + ")"
    e.loc[pf, ["telefone1", "telefone2", "email"]] = ""

    def anotar(mascara, motivo):
        vazio = e["contato_omitido"] == ""
        e.loc[mascara & vazio, "contato_omitido"] = motivo
        e.loc[mascara & ~vazio & ~e["contato_omitido"].str.contains(motivo, regex=False),
              "contato_omitido"] += "; " + motivo

    for col, valido, nome in [("telefone1", telefone_valido, "telefone"),
                              ("telefone2", telefone_valido, "telefone"),
                              ("email", email_valido, "e-mail")]:
        if col == "email":
            e[col] = e[col].str.lower().str.strip()
        # A Receita grava telefone vazio como "0000 00000000": é vazio, não falso
        e.loc[e[col].str.fullmatch(r"[0\s]*"), col] = ""
        falso = (e[col] != "") & ~valido(e[col])
        e.loc[falso, col] = ""
        anotar(falso, f"{nome} de preenchimento")
        n_raizes = e[e[col] != ""].groupby(col)["cnpj"].agg(lambda s: s.str[:8].nunique())
        compartilhado = e[col].map(n_raizes).fillna(0) >= config.CONTATO_COMPARTILHADO_MIN
        e.loc[compartilhado, col] = ""
        anotar(compartilhado, f"{nome} de terceiro (contador/escritório)")
    return e


def montar_empresas() -> pd.DataFrame | None:
    """Junta estabelecimentos + empresas + Simples + nomes de CNAE e município."""
    arq = config.INTERMEDIARIOS / "estabelecimentos.csv"
    if not arq.exists():
        print("Receita ainda não filtrada (passo 3): tabela empresas pulada.")
        return None
    ler = lambda nome, **kw: pd.read_csv(config.INTERMEDIARIOS / nome, sep=";", dtype=str,
                                         keep_default_na=False, **kw)
    e, emp, cn, mu = ler("estabelecimentos.csv"), ler("empresas.csv"), ler("cnaes.csv"), ler("municipios.csv")
    e["cnpj_basico"] = e["cnpj"].str[:8]
    e = e.merge(emp, on="cnpj_basico", how="left")
    simples = config.INTERMEDIARIOS / "simples.csv"
    if simples.exists():
        e = e.merge(ler("simples.csv"), on="cnpj_basico", how="left")
    else:
        print("simples.csv não encontrado: MEI não será identificado (rode o passo 3).")
        e["opcao_mei"] = ""
    e = e.fillna("")
    e = e.merge(cn.rename(columns={"codigo": "cnae_principal", "descricao": "cnae_descricao"}),
                on="cnae_principal", how="left")
    e = e.merge(mu.rename(columns={"codigo": "cod_municipio", "descricao": "municipio"}),
                on="cod_municipio", how="left")
    fone = lambda ddd, tel: (e[ddd].str.strip() + " " + e[tel].str.strip()).str.strip()
    e["telefone1"] = fone("ddd1", "telefone1")
    e["telefone2"] = fone("ddd2", "telefone2")
    e["endereco"] = (e["tipo_logradouro"] + " " + e["logradouro"] + ", " + e["numero"]
                     + " " + e["complemento"] + " - " + e["bairro"]).str.replace(r"\s+", " ", regex=True)
    e["capital_social"] = pd.to_numeric(e["capital_social"].str.replace(",", "."), errors="coerce")
    e["ativa"] = (e["situacao"] == "02").astype(int)
    porte = {"01": "Micro", "03": "Pequeno", "05": "Demais", "00": "Não informado"}
    e["porte"] = e["porte"].map(porte).fillna("")

    # Tipo de pessoa: MEI só se o Simples diz que é (opção MEI = "S").
    ei = e["natureza_juridica"] == config.NATUREZA_EMPRESARIO_INDIVIDUAL
    e["tipo_pessoa"] = "Pessoa jurídica"
    e.loc[ei, "tipo_pessoa"] = "Empresário individual"
    e.loc[e["opcao_mei"] == "S", "tipo_pessoa"] = "MEI"
    e["prospectar"] = (e["tipo_pessoa"] != "MEI").astype(int)

    # Funções estimadas pelo CNAE (camada potencial; o Ibama é que confirma)
    f = [config.funcoes_cnae(p, s.split(","))
         for p, s in zip(e["cnae_principal"], e["cnaes_secundarias"])]
    for func in ["gerador", "comprador", "elo", "operador"]:
        e[f"cnae_{func}"] = ["; ".join(x.get(func, [])) for x in f]

    e = limpar_contatos(e)
    return e[["cnpj", "razao_social", "nome_fantasia", "matriz_filial", "ativa",
              "natureza_juridica", "tipo_pessoa", "prospectar",
              "cnae_gerador", "cnae_comprador", "cnae_elo", "cnae_operador",
              "cnae_principal", "cnae_descricao", "cnaes_secundarias",
              "uf", "municipio", "endereco", "cep", "telefone1", "telefone2", "email",
              "contato_omitido", "porte", "capital_social", "inicio_atividade"]]


# --------------------------------------------------------------------------
def main():
    # Monta num arquivo ao lado e só troca no fim: se algo falhar no meio, o
    # banco anterior continua inteiro. (No Windows, feche o app antes.)
    novo = config.BANCO.with_suffix(".novo")
    novo.unlink(missing_ok=True)
    con = sqlite3.connect(novo)

    print("declarações de geração...", flush=True)
    decl = montar_declaracoes()
    print("destinações...", flush=True)
    dest = montar_destinacoes()

    transp = ler_transportes()
    tabelas = {
        "residuos": montar_residuos(decl, dest),
        "ofertas": montar_ofertas(decl, dest),
        "demandas": montar_demandas(dest),
        "transportadores": montar_transportadores(transp),
        "transportes": montar_transportes(transp),
        "armazenadores": montar_armazenadores(),
        "declaracoes": decl,
        "destinacoes": dest,
    }
    emp = montar_empresas()
    if emp is not None:
        tabelas["empresas"] = emp

    for nome, df in tabelas.items():
        df.to_sql(nome, con, index=False, chunksize=50_000)
        print(f"{nome}: {len(df):,} linhas", flush=True)

    # Índices para as consultas do app e do passo de casamento
    for sql in [
        "CREATE INDEX ix_of_res ON ofertas(cod_residuo, uf)",
        "CREATE INDEX ix_of_cnpj ON ofertas(cnpj, cod_residuo)",
        "CREATE INDEX ix_dem_res ON demandas(cod_residuo, uf)",
        "CREATE INDEX ix_dem_cnpj ON demandas(cnpj_destinador)",
        "CREATE INDEX ix_decl ON declaracoes(cnpj, cod_residuo)",
        "CREATE INDEX ix_dest_ger ON destinacoes(cnpj_gerador)",
        "CREATE INDEX ix_tr_uf ON transportadores(uf, municipio)",
        "CREATE INDEX ix_tp_transp ON transportes(cnpj_transportador)",
        "CREATE INDEX ix_tp_cliente ON transportes(cnpj_cliente)",
        "CREATE UNIQUE INDEX ix_res ON residuos(cod_residuo)",
    ] + (["CREATE INDEX ix_emp ON empresas(cnpj)",
          "CREATE INDEX ix_emp_uf ON empresas(uf, cnae_principal)"] if emp is not None else []):
        con.execute(sql)
    con.commit()
    con.close()
    novo.replace(config.BANCO)
    print("banco pronto:", config.BANCO)


if __name__ == "__main__":
    main()
