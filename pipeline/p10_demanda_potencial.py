"""
Passo 10: demanda potencial, pelo CNAE (DECISOES.md, D18).

Uso:  python -m pipeline.p10_demanda_potencial      (depois do passo 5)

Lista indústrias que PODERIAM usar um material pelo ramo de atividade
(config.CNAE_FAMILIAS), mas que não declararam ao Ibama que o recebem. É uma
hipótese para prospectar, não uma demanda confirmada: por isso fica em tabela
própria e NUNCA entra em casamentos.

Quem entra: empresa ativa das UFs do recorte, que não é MEI (D4), com CNAE
comprador (principal ou secundário), que ainda não recupera esse material
segundo o Ibama e que tem pelo menos um gerador do recorte com o material a até
config.POTENCIAL_KM km (linha reta entre sedes de municípios).

Tabelas gravadas:
  potenciais   1 linha por empresa x família de material
    pela_principal     1 = o CNAE comprador é a atividade principal
    evid_n, evid_total dos evid_total recuperadores do Ibama (Brasil) com esse
                       CNAE, evid_n já recebem esse material: a força da hipótese
    n_geradores        geradores com o material no raio; n_aterro = os que hoje
                       mandam para aterro ou incineração
  distancias   pares de municípios no raio (empresa -> gerador), para o app
               listar os geradores de cada indústria sem recalcular nada
"""
import sqlite3

import numpy as np
import pandas as pd

import config
from pipeline import familias, geo
from pipeline.p05_casamentos import lista_sql

COM_CNAE = list(config.CNAE_FAMILIAS)


def classes(principal: pd.Series, secundarias: pd.Series) -> pd.DataFrame:
    """Uma linha por empresa (índice) x classe compradora, com pela_principal."""
    p = principal.fillna("").str[:4]
    s = secundarias.fillna("").str.split(",").explode().str.strip().str[:4]
    d = pd.concat([pd.DataFrame({"i": p.index, "classe": p.values, "pela_principal": 1}),
                   pd.DataFrame({"i": s.index, "classe": s.values, "pela_principal": 0})])
    d = d[d.classe.isin(COM_CNAE)]
    return d.sort_values("pela_principal", ascending=False).drop_duplicates(["i", "classe"])


def evidencia(con) -> pd.DataFrame:
    """Dos recuperadores do Ibama com cada classe, quantos recebem cada família."""
    d = pd.read_sql(f"""SELECT d.cnpj_destinador AS cnpj, d.cod_residuo, e.cnae_principal, e.cnaes_secundarias
                        FROM demandas d JOIN empresas e ON e.cnpj = d.cnpj_destinador
                        WHERE d.recupera = 1 AND d.intermediario = 0
                          AND d.ano_ultimo >= {config.ANO_CORTE}""", con)
    emp = d.drop_duplicates("cnpj").set_index("cnpj")
    cl = classes(emp.cnae_principal, emp.cnaes_secundarias).rename(columns={"i": "cnpj"})
    total = cl.groupby("classe").cnpj.nunique().rename("evid_total")
    d["familia"] = d.cod_residuo.map(familias.FAMILIA_DO_CODIGO)
    n = (d.dropna(subset=["familia"])[["cnpj", "familia"]].drop_duplicates()
         .merge(cl, on="cnpj").groupby(["classe", "familia"]).cnpj.nunique().rename("evid_n"))
    pares = pd.DataFrame([(c, f) for c, fs in config.CNAE_FAMILIAS.items() for f in fs],
                         columns=["classe", "familia"])
    return (pares.join(total, on="classe").join(n, on=["classe", "familia"])
            .fillna(0).astype({"evid_total": int, "evid_n": int}))


def main():
    for c, fs in config.CNAE_FAMILIAS.items():
        if c not in config.CNAE_COMPRADOR or any(f not in familias.FAMILIAS for f in fs):
            raise ValueError(f"config.CNAE_FAMILIAS: classe ou família desconhecida em {c}: {fs}")
    con = sqlite3.connect(config.BANCO)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'empresas'").fetchone():
        raise SystemExit("Sem a tabela empresas (passos 2 a 4) não há demanda potencial.")

    emp = pd.read_sql(f"""SELECT cnpj, uf, municipio, cnae_principal, cnaes_secundarias
                          FROM empresas WHERE ativa = 1 AND prospectar = 1 AND cnae_comprador <> ''
                            AND uf IN ({lista_sql(config.UFS_RECUPERADOR)})""", con)
    cl = classes(emp.cnae_principal, emp.cnaes_secundarias).merge(evidencia(con), on="classe")
    cl = cl.merge(emp[["cnpj", "uf", "municipio"]], left_on="i", right_index=True)
    # Mesma família por duas classes: fica a principal e, depois, a de maior evidência
    cl["taxa"] = cl.evid_n / cl.evid_total.clip(lower=1)
    cl = (cl.sort_values(["pela_principal", "taxa", "classe"], ascending=[False, False, True])
          .drop_duplicates(["cnpj", "familia"]))

    # Quem já recupera a família segundo o Ibama não é "potencial": é confirmado
    ja = pd.read_sql(f"""SELECT DISTINCT d.cnpj_destinador AS cnpj, f.familia
                         FROM demandas d JOIN familias f USING (cod_residuo)
                         WHERE d.recupera = 1 AND d.ano_ultimo >= {config.ANO_CORTE}""", con)
    cl = cl.merge(ja, on=["cnpj", "familia"], how="left", indicator=True)
    cl = cl[cl.pop("_merge") == "left_only"]

    # Geradores por município e família
    of = pd.read_sql(f"""SELECT o.uf, o.municipio, f.familia, COUNT(DISTINCT o.cnpj) AS n_geradores,
                                COUNT(DISTINCT CASE WHEN o.destino_atual = 'disposicao' THEN o.cnpj END) AS n_aterro
                         FROM ofertas o JOIN familias f USING (cod_residuo)
                         WHERE o.ano_ultimo >= {config.ANO_CORTE} AND o.uf IN ({lista_sql(config.UFS_OFERTA)})
                           AND o.cnpj NOT IN (SELECT cnpj FROM empresas WHERE ativa = 0)
                         GROUP BY 1, 2, 3""", con)
    lugar = lambda df: geo.com_coordenadas(df[["uf", "municipio"]].drop_duplicates(),
                                           "uf", "municipio", "").dropna(subset=["lat", "lon"])
    a, b = lugar(cl), lugar(of)
    if a.empty or b.empty:
        raise SystemExit("Sem coordenadas dos municípios (rode o passo 1).")
    km = geo.km(a.lat.values[:, None], a.lon.values[:, None], b.lat.values[None, :], b.lon.values[None, :])
    i, j = np.nonzero(km <= config.POTENCIAL_KM)
    dist = pd.DataFrame({"uf": a.uf.values[i], "municipio": a.municipio.values[i],
                         "uf_gerador": b.uf.values[j], "municipio_gerador": b.municipio.values[j],
                         "km": km[i, j].round(0)})
    perto = (dist.merge(of.rename(columns={"uf": "uf_gerador", "municipio": "municipio_gerador"}),
                        on=["uf_gerador", "municipio_gerador"])
             .groupby(["uf", "municipio", "familia"])
             .agg(n_geradores=("n_geradores", "sum"), n_aterro=("n_aterro", "sum"), km_min=("km", "min"))
             .reset_index())
    pot = cl.merge(perto, on=["uf", "municipio", "familia"])
    pot["motivo"] = pot.classe.map(config.CNAE_COMPRADOR)
    pot = pot[["cnpj", "familia", "uf", "municipio", "classe", "motivo", "pela_principal",
               "evid_n", "evid_total", "n_geradores", "n_aterro", "km_min"]]

    pot.to_sql("potenciais", con, index=False, if_exists="replace", chunksize=50_000)
    dist.to_sql("distancias", con, index=False, if_exists="replace", chunksize=50_000)
    for sql in ["CREATE INDEX ix_pot ON potenciais(familia, uf, municipio)",
                "CREATE INDEX ix_pot_cnpj ON potenciais(cnpj)",
                "CREATE INDEX ix_dist ON distancias(uf, municipio)", "ANALYZE"]:
        con.execute(sql)
    con.commit()
    con.close()
    print(f"demanda potencial: {len(pot):,} empresa x material, {pot.cnpj.nunique():,} empresas "
          f"({pot[pot.pela_principal == 1].cnpj.nunique():,} pela atividade principal)")
    r = (pot.groupby("familia").agg(empresas=("cnpj", "nunique"), principal=("pela_principal", "sum")))
    print(r.sort_values("empresas", ascending=False).to_string())
    print(evidencia_txt(pot))


def evidencia_txt(pot: pd.DataFrame) -> str:
    e = pot.drop_duplicates(["classe", "familia"]).sort_values(["classe", "familia"])
    return "evidência no Ibama (CNAE, material, quantos já recebem):\n" + "\n".join(
        f"  {r.classe} {r.motivo[:45]:45} {r.familia:15} {r.evid_n}/{r.evid_total}" for r in e.itertuples())


if __name__ == "__main__":
    main()
