"""
Passo 11: sugere transportadoras para cada gerador (DECISOES.md, D21).

Uso:  python -m pipeline.p11_transporte      (depois do passo 5)

É SUGESTÃO, não casamento: o Ibama diz quem cada transportadora atendeu, mas
não qual resíduo levou. Há duas evidências de atendimento (tabela atendimentos):

  declarado = 1  a empresa declarou ao Ibama que transportou para o gerador
  declarado = 0  PROVÁVEL: ela declarou RECEBER resíduo do gerador e tem CNAE de
                 coleta (3811/3812). Muita gestora não preenche o formulário de
                 transporte: a Palmeira Ambiental declarou 1 cliente e recebe de
                 50 geradores do PR (DECISOES.md, D25). Nas que declaram com
                 regularidade, uns 40% do recebido foi levado por elas mesmas;
                 daí o PESO_PROVAVEL na ordenação.

Até MAX_TRANSP por gerador, desde config.ANO_CORTE, nesta ordem:

  nivel 1  já transportou para este gerador (declarado)
  nivel 2  recebe resíduo deste gerador (provável)
  nivel 3  trabalha com outra empresa do município
  nivel 4  trabalha com empresa a até RAIO_KM km

Resíduo perigoso: a ordem muda, por isso há duas listas por gerador (coluna
perigoso). Fora do nível 1, quem tem CNAE de coleta ou transporte de perigosos
(CNAE_PERIGOSOS) vem antes. O CNAE NÃO prova licença ambiental.

Tabelas gravadas:
  transporte_sugestoes  gerador x perigoso x posição
  atendimentos          transportadora x cliente, com declarado e ano_ultimo
  atendimento_residuos  quais resíduos cada coletora declarou receber de cada cliente
  transporte_destinos   para quem cada transportadora já mandou material
  transporte_perfil     uma linha por transportadora: nome, local, declara (preenche o
                        formulário de transporte), cnae_perigoso e recupera (também
                        recupera resíduo: pode concorrer com o comprador)
  transporte_lugares    transportadora x município: quantos clientes tem ali (busca pública)
  municipios            nome com acento e coordenadas de todos os municípios
  transporte_alcance    municípios de recuperadores a até RAIO_KM de um cliente
                        ou da base: base da etiqueta "também atende perto do comprador"
"""
import re
import sqlite3

import numpy as np
import pandas as pd

import config
from pipeline import geo
from pipeline.p05_casamentos import lista_sql

MAX_TRANSP = 3
RAIO_KM = 50
# 3812 coleta de perigosos; 3822 tratamento de perigosos; 4930203 transporte de produtos perigosos
PESO_PROVAVEL = 0.4
CNAE_COLETA = re.compile(r"(?:^|,)\s*381[12]")
CNAE_PERIGOSOS = re.compile(r"(?:^|,)\s*(?:3812|3822|4930203)")


def lugares(df: pd.DataFrame) -> pd.DataFrame:
    """Acrescenta lat, lon e a chave normalizada do município."""
    df = geo.com_coordenadas(df, "uf", "municipio", "")
    return df.assign(lugar=df.uf.fillna("") + "|" + df.municipio.map(geo.normalizar))


def main():
    con = sqlite3.connect(config.BANCO)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'empresas'").fetchone():
        raise SystemExit("Sem a tabela empresas (passos 2 a 4) não há sugestão de transporte.")
    corte = config.ANO_CORTE

    # Ativas no Ibama e na Receita, com declaração recente: quem declara transporte...
    tr = pd.read_sql(f"""
        SELECT t.cnpj, t.razao_social, t.uf, t.municipio, t.ano_ultimo, 1 AS declara,
               e.cnae_principal || ',' || COALESCE(e.cnaes_secundarias, '') AS cnaes
        FROM transportadores t JOIN empresas e ON e.cnpj = t.cnpj
        WHERE t.ativo_ibama = 1 AND t.ano_ultimo >= {corte} AND e.ativa = 1""", con)
    # ... e quem recebe resíduo e tem CNAE de coleta
    col = pd.read_sql(f"""
        SELECT d.cnpj_destinador AS cnpj, MAX(d.razao_social) AS razao_social, MAX(d.uf) AS uf,
               MAX(d.municipio) AS municipio, MAX(d.ano_ultimo) AS ano_ultimo, 0 AS declara,
               e.cnae_principal || ',' || COALESCE(e.cnaes_secundarias, '') AS cnaes
        FROM demandas d JOIN empresas e ON e.cnpj = d.cnpj_destinador
        WHERE d.ativo_ibama = 1 AND d.ano_ultimo >= {corte} AND e.ativa = 1 GROUP BY 1""", con)
    col = col[col.cnaes.map(lambda s: bool(CNAE_COLETA.search(s)))]
    coletoras = set(col.cnpj)
    tr = pd.concat([tr, col[~col.cnpj.isin(tr.cnpj)]], ignore_index=True)
    rec = pd.read_sql(f"SELECT DISTINCT cnpj_destinador AS c FROM demandas "
                      f"WHERE recupera = 1 AND ano_ultimo >= {corte}", con).c.str[:8]
    tr["cnae_perigoso"] = tr.cnaes.map(lambda s: int(bool(CNAE_PERIGOSOS.search(s))))
    tr["recupera"] = tr.cnpj.str[:8].isin(rec).astype(int)     # mesma empresa, qualquer filial

    declarado = pd.read_sql(f"""SELECT cnpj_transportador AS cnpj, cnpj_cliente, ano_ultimo, 1 AS declarado
        FROM transportes WHERE ano_ultimo >= {corte}""", con)
    recebido = pd.read_sql(f"""SELECT cnpj_destinador AS cnpj, cnpj_gerador AS cnpj_cliente,
               MAX(ano) AS ano_ultimo, 0 AS declarado
        FROM destinacoes WHERE ano >= {corte} AND length(cnpj_gerador) = 14
          AND substr(cnpj_gerador, 1, 8) <> substr(cnpj_destinador, 1, 8) GROUP BY 1, 2""", con)
    recebido = recebido[recebido.cnpj.isin(coletoras)]
    at = pd.concat([declarado[declarado.cnpj.isin(tr.cnpj)], recebido])
    # O mesmo par pelas duas vias conta uma vez, como declarado (e com o ano do transporte)
    recente = at.groupby("cnpj").ano_ultimo.max()
    at = at.sort_values("declarado", ascending=False).drop_duplicates(["cnpj", "cnpj_cliente"])
    ativos = set(at.cnpj)
    tr = tr[(tr.declara == 1) | tr.cnpj.isin(ativos)].copy()
    ultimo = tr.cnpj.map(recente)      # a declaração mais nova, de qualquer via
    tr["ano_ultimo"] = ultimo.where(ultimo > tr.ano_ultimo, tr.ano_ultimo).astype(int)
    onde = pd.read_sql("SELECT cnpj AS cnpj_cliente, uf, municipio FROM empresas", con)
    cli = lugares(at.merge(onde, on="cnpj_cliente"))
    cli["peso"] = np.where(cli.declarado == 1, 1.0, PESO_PROVAVEL)
    ger = lugares(pd.read_sql(f"""
        SELECT cnpj, uf, MAX(municipio) AS municipio FROM ofertas
        WHERE ano_ultimo >= {corte} AND uf IN ({lista_sql(config.UFS_OFERTA)})
          AND cnpj NOT IN (SELECT cnpj FROM empresas WHERE ativa = 0) GROUP BY cnpj, uf""", con))

    # Clientes de cada transportadora por município e, depois, no raio de cada município gerador
    por_lugar = (cli.dropna(subset=["lat"]).groupby(["cnpj", "lugar"])
                 .agg(n=("cnpj_cliente", "nunique"), peso=("peso", "sum"), lat=("lat", "first"), lon=("lon", "first")).reset_index())
    partes = []
    for lugar, g in ger.dropna(subset=["lat"]).groupby("lugar"):
        p = por_lugar.assign(km=geo.km(g.lat.iloc[0], g.lon.iloc[0], por_lugar.lat, por_lugar.lon))
        p = p[p.km <= RAIO_KM]
        if p.empty:
            continue
        no_mun = p[p.lugar == lugar].set_index("cnpj")
        s = p.groupby("cnpj").agg(n_raio=("n", "sum"), peso_raio=("peso", "sum"), km=("km", "min")).reset_index()
        s["n_municipio"] = s.cnpj.map(no_mun.n).fillna(0).astype(int)
        s["peso_mun"] = s.cnpj.map(no_mun.peso).fillna(0)
        partes.append(s.assign(lugar=lugar))
    perto = pd.concat(partes, ignore_index=True).rename(columns={"cnpj": "cnpj_transportador"})
    c = ger[["cnpj", "lugar"]].rename(columns={"cnpj": "cnpj_gerador"}).merge(perto, on="lugar")
    # Quem já atende entra mesmo se o cadastro do cliente estiver em outro município
    ja = cli[cli.cnpj_cliente.isin(ger.cnpj)].rename(
        columns={"cnpj": "cnpj_transportador", "cnpj_cliente": "cnpj_gerador"})[
        ["cnpj_gerador", "cnpj_transportador", "ano_ultimo", "declarado"]]
    c = c.merge(ja, on=["cnpj_gerador", "cnpj_transportador"], how="outer").drop(columns="lugar")
    c = c[c.cnpj_gerador != c.cnpj_transportador]
    c = c.fillna({"n_raio": 0, "n_municipio": 0, "peso_mun": 0, "peso_raio": 0})
    c["nivel"] = np.select([c.declarado == 1, c.declarado == 0, c.n_municipio > 0], [1, 2, 3], 4)
    # O próprio gerador não conta como "outro cliente" do município ou do raio
    propria = (c.nivel <= 2).astype(int)
    c["n_municipio"] = (c.n_municipio - propria).clip(lower=0).astype(int)
    c["n_raio"] = (c.n_raio - propria).clip(lower=0).astype(int)
    c["km"] = c.km.round(0)
    c = c.merge(tr[["cnpj", "cnae_perigoso"]].rename(columns={"cnpj": "cnpj_transportador"}), on="cnpj_transportador")

    c["sem_cnae"] = np.where(c.nivel == 1, 0, 1 - c.cnae_perigoso)
    saidas = []
    for perigoso in (0, 1):
        ordem = (["primeiro", "sem_cnae"] if perigoso else []) + ["nivel", "menos_ano", "menos_mun", "menos_raio", "km",
                                                                   "cnpj_transportador"]
        s = c.assign(primeiro=(c.nivel != 1).astype(int), menos_ano=-c.ano_ultimo.astype("float").fillna(0),
                     menos_mun=-c.peso_mun, menos_raio=-c.peso_raio).sort_values(["cnpj_gerador"] + ordem)
        s["posicao"] = s.groupby("cnpj_gerador").cumcount() + 1
        saidas.append(s[s.posicao <= MAX_TRANSP].assign(perigoso=perigoso))
    out = pd.concat(saidas)[["cnpj_gerador", "perigoso", "posicao", "cnpj_transportador", "nivel",
                             "ano_ultimo", "n_municipio", "n_raio", "km"]]
    out["ano_ultimo"] = out.ano_ultimo.astype("Int64")

    # Municípios de recuperadores que cada transportadora alcança (cliente ou base)
    dest = lugares(pd.read_sql(f"""SELECT DISTINCT uf, municipio FROM demandas
        WHERE recupera = 1 AND ano_ultimo >= {corte} AND uf IN ({lista_sql(config.UFS_RECUPERADOR)})""", con)
        ).dropna(subset=["lat"])
    base = lugares(tr)[["cnpj", "lat", "lon"]].dropna()
    usadas = set(out.cnpj_transportador)
    pontos = pd.concat([por_lugar[["cnpj", "lat", "lon"]], base]).drop_duplicates()
    pontos = pontos[pontos.cnpj.isin(usadas)]
    km = geo.km(pontos.lat.values[:, None], pontos.lon.values[:, None], dest.lat.values[None, :], dest.lon.values[None, :])
    i, j = np.nonzero(km <= RAIO_KM)
    alcance = pd.DataFrame({"cnpj": pontos.cnpj.values[i], "uf": dest.uf.values[j],
                            "municipio": dest.municipio.values[j]}).drop_duplicates()

    por_lugar.assign(uf=por_lugar.lugar.str[:2], chave=por_lugar.lugar.str[3:])[
        ["cnpj", "uf", "chave", "n", "peso"]].to_sql("transporte_lugares", con, index=False, if_exists="replace")
    m = pd.read_csv(geo.ARQUIVO)
    pd.DataFrame({"uf": m.codigo_uf.map(geo.UF_CODIGO), "chave": m.nome.map(geo.normalizar), "nome": m.nome,
                  "lat": m.latitude, "lon": m.longitude}).to_sql("municipios", con, index=False, if_exists="replace")
    out.to_sql("transporte_sugestoes", con, index=False, if_exists="replace", chunksize=50_000)
    tr[["cnpj", "razao_social", "uf", "municipio", "ano_ultimo", "declara", "cnae_perigoso", "recupera"]].to_sql(
        "transporte_perfil", con, index=False, if_exists="replace")
    at.rename(columns={"cnpj": "cnpj_transportador"}).to_sql(
        "atendimentos", con, index=False, if_exists="replace", chunksize=50_000)
    res = pd.read_sql(f"""SELECT cnpj_destinador AS cnpj_transportador, cnpj_gerador AS cnpj_cliente, cod_residuo,
               MAX(ano) AS ano_ultimo FROM destinacoes
        WHERE ano >= {corte} AND length(cnpj_gerador) = 14 GROUP BY 1, 2, 3""", con)
    res[res.cnpj_transportador.isin(tr.cnpj)].to_sql(
        "atendimento_residuos", con, index=False, if_exists="replace", chunksize=50_000)
    dst = pd.read_sql(f"""SELECT cnpj_gerador AS cnpj_transportador, cnpj_destinador, MAX(razao_destinador) AS destino,
               MAX(uf) AS uf, MAX(municipio) AS municipio, MAX(ano) AS ano_ultimo,
               GROUP_CONCAT(DISTINCT operacao) AS operacoes, COUNT(DISTINCT cod_residuo) AS n_residuos
        FROM destinacoes WHERE ano >= {corte} AND cnpj_gerador <> cnpj_destinador GROUP BY 1, 2""", con)
    dst[dst.cnpj_transportador.isin(tr.cnpj)].to_sql("transporte_destinos", con, index=False, if_exists="replace")
    alcance.to_sql("transporte_alcance", con, index=False, if_exists="replace")
    for sql in ["CREATE INDEX ix_ts ON transporte_sugestoes(cnpj_gerador, perigoso)",
                "CREATE INDEX ix_at ON atendimentos(cnpj_transportador)",
                "CREATE INDEX ix_at_cli ON atendimentos(cnpj_cliente)",
                "CREATE INDEX ix_atres ON atendimento_residuos(cnpj_cliente, cnpj_transportador)",
                "CREATE INDEX ix_tdst ON transporte_destinos(cnpj_transportador)",
                "CREATE UNIQUE INDEX ix_tperf ON transporte_perfil(cnpj)",
                "CREATE INDEX ix_talc ON transporte_alcance(cnpj, uf, municipio)", "ANALYZE"]:
        con.execute(sql)
    con.commit()
    con.close()

    p1 = out[(out.perigoso == 0) & (out.posicao == 1)]
    print(f"geradores com sugestão de transportadora: {len(p1):,} de {len(ger):,}")
    print("1ª sugestão por nível:", p1.nivel.value_counts().sort_index().to_dict(),
          "(1 = já transportou, 2 = recebe dele, 3 = município, 4 = até", RAIO_KM, "km)")
    print(f"atendimentos: {len(at):,} ({(at.declarado == 0).sum():,} prováveis) | transportadoras: {len(tr):,}, "
          f"{(tr.declara == 0).sum():,} que não declaram transporte")
    print(f"transportadoras sugeridas: {len(usadas):,} | com CNAE de perigosos: "
          f"{tr[tr.cnpj.isin(usadas)].cnae_perigoso.sum():,} | também recuperam: {tr[tr.cnpj.isin(usadas)].recupera.sum():,}")


if __name__ == "__main__":
    main()
