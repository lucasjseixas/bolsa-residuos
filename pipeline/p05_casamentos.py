"""
Passo 5: sugere casamentos entre ofertas (geradores) e demandas (recuperadores).

Uso:  python -m pipeline.p05_casamentos

Regra, em linguagem simples:
  Para cada gerador que declarou um resíduo recentemente, procuramos empresas
  que JÁ RECEBEM esse mesmo código de resíduo e o recuperam (operação R:
  reciclagem, reaproveitamento, uso como combustível etc.). Isso é evidência
  real de que o resíduo serve de insumo para elas.

Candidatos: todos os recuperadores ativos do mesmo código nas UFs de
config.UFS_RECUPERADOR. Eles são ordenados de DUAS formas, guardadas lado a
lado (DECISOES.md, D8):

  posicao_admin  proximidade administrativa (a regra original):
                   3 = mesmo município   2 = mesmo estado   1 = outro estado
  posicao_km     faixa de distância em linha reta entre as sedes dos
                 municípios (config.FAIXAS_KM: até 50, 150, 300 km, acima);
                 sem coordenada, vai para o fim

Dentro de cada nível ou faixa, quem recupera de fato vem antes do
intermediário que só repassa (R12/R13; DECISOES.md, D9). Depois, quem atende mais geradores
diferentes daquele resíduo (sinal de que opera aquilo de forma regular) e, no
empate, quem recebeu mais toneladas (na versão km, depois a menor distância).
O número de geradores vem antes das toneladas porque parte das declarações
está em litros ou unidades, o que distorce a soma.

Guardamos quem está entre os MAX_SUGESTOES melhores em PELO MENOS uma das
duas ordens. A coluna "posicao" repete a ordem escolhida em
config.RANKING_PADRAO e fica vazia para quem só aparece na outra; é ela que
o app e as planilhas usam.

Material equivalente (DECISOES.md, D17): além do código exato, procuramos quem
recebe OUTRO código da mesma família (pipeline/familias.py). Eles entram com
equivalente = 1, até MAX_EQUIVALENTES por oferta, sempre DEPOIS dos do código
exato na coluna "posicao". cod_comprador é o código que o comprador recebe
(igual a cod_residuo quando equivalente = 0): use-o para juntar com demandas.

Marcamos também ja_atende = 1 quando o destinador já recebe desse gerador,
para o time comercial não "vender" algo que já acontece.

Recorte (config.py): só ofertas das UFs em UFS_OFERTA (hoje o PR).

Empresas baixadas, suspensas ou inaptas na Receita (empresas.ativa = 0) ficam
de fora dos dois lados (DECISOES.md, D16). Quem não está na tabela empresas
(por exemplo, banco montado sem a Receita) continua.

Resultado: tabela casamentos no mesmo banco SQLite.
"""
import sqlite3

import numpy as np
import pandas as pd

import config
from pipeline import familias, geo

ANO_CORTE = config.ANO_CORTE   # só ofertas e demandas declaradas a partir deste ano
MAX_SUGESTOES = 5              # recuperadores sugeridos por oferta, em cada ordem
MAX_EQUIVALENTES = 3           # a mais, com material equivalente (outro código)
CHAVE = ["cnpj", "cod_residuo"]


def lista_sql(valores) -> str:
    return ",".join(f"'{v}'" for v in sorted(valores))   # siglas de UF do config


def posicoes(c: pd.DataFrame, ordem: list[str], crescente: list[bool]) -> pd.Series:
    c = c.sort_values(CHAVE + ordem, ascending=[True, True] + crescente)
    return c.groupby(CHAVE).cumcount().add(1).reindex(c.index)


def ranquear(c: pd.DataFrame, maximo: int) -> pd.DataFrame:
    """Recebe os candidatos de um código de resíduo e devolve os que ficam:
    os `maximo` melhores em pelo menos uma das duas ordens."""
    c = c[c.cnpj != c.cnpj_destinador].copy()                  # sem autocasamento
    c["proximidade"] = 1
    c.loc[c.uf == c.uf_dest, "proximidade"] = 2
    c.loc[(c.uf == c.uf_dest) & (c.municipio == c.mun_dest), "proximidade"] = 3
    c["distancia_km"] = geo.km(c.lat, c.lon, c.lat_d, c.lon_d).round(0)
    faixa = np.searchsorted(config.FAIXAS_KM, c.distancia_km.fillna(np.inf), side="left")
    c["faixa_km"] = faixa
    c.loc[c.distancia_km.isna(), "faixa_km"] = len(config.FAIXAS_KM) + 1
    c["posicao_admin"] = posicoes(c, ["proximidade", "intermediario", "n_geradores", "qtd_t_recente"],
                                  [False, True, False, False])
    c["posicao_km"] = posicoes(c, ["faixa_km", "intermediario", "n_geradores", "qtd_t_recente",
                                   "distancia_km"], [True, True, False, False, True])
    for k in ["posicao_admin", "posicao_km"]:
        c[k] = c[k].where(c[k] <= maximo)
    return c[c.posicao_admin.notna() | c.posicao_km.notna()]


def candidatos_equivalentes(o: pd.DataFrame, cod: str, dem_por_cod: dict) -> pd.DataFrame | None:
    """Ofertas do código `cod` x quem recebe outro código da mesma família.
    Quem já recebe o código exato fica de fora (já é candidato normal), e cada
    empresa entra uma vez, pelo código em que atende mais geradores."""
    fam = familias.FAMILIA_DO_CODIGO.get(cod)
    irmaos = [dem_por_cod[k] for k in familias.FAMILIAS[fam][1]
              if k != cod and k in dem_por_cod] if fam else []
    if not irmaos:
        return None
    d = pd.concat(irmaos)
    if cod in dem_por_cod:
        d = d[~d.cnpj_destinador.isin(dem_por_cod[cod].cnpj_destinador)]
    d = (d.sort_values(["intermediario", "n_geradores", "qtd_t_recente"], ascending=[True, False, False])
         .drop_duplicates("cnpj_destinador"))
    return o.merge(d.drop(columns="cod_residuo"), how="cross") if len(d) else None


def casar(o: pd.DataFrame, cod: str, dem_por_cod: dict) -> list[pd.DataFrame]:
    """Sugestões para as ofertas de um código: exatas e, depois, equivalentes."""
    partes = []
    exatos = None
    if cod in dem_por_cod:
        exatos = ranquear(o.merge(dem_por_cod[cod], on="cod_residuo"), MAX_SUGESTOES)
        partes.append(exatos.assign(equivalente=0))
    eq = candidatos_equivalentes(o, cod, dem_por_cod)
    if eq is not None:
        eq = ranquear(eq, MAX_EQUIVALENTES)
        for k in ["posicao_admin", "posicao_km"]:      # continua a numeração dos exatos
            if exatos is not None:
                eq[k] += eq.cnpj.map(exatos.groupby("cnpj")[k].max()).fillna(0)
        partes.append(eq.assign(equivalente=1))
    return partes


def main():
    con = sqlite3.connect(config.BANCO)
    familias.conferir(dict(con.execute("SELECT cod_residuo, perigoso FROM residuos")))
    pd.DataFrame([(k, nome, c) for k, (nome, cods) in familias.FAMILIAS.items() for c in cods],
                 columns=["familia", "nome", "cod_residuo"]).to_sql(
        "familias", con, index=False, if_exists="replace")
    inativas = "(SELECT cnpj FROM empresas WHERE ativa = 0)"   # D16
    of = pd.read_sql(f"""
        SELECT cnpj, cod_residuo, uf, municipio
        FROM ofertas WHERE ano_ultimo >= {ANO_CORTE}
          AND uf IN ({lista_sql(config.UFS_OFERTA)})
          AND cnpj NOT IN {inativas}""", con)
    dem = pd.read_sql(f"""
        SELECT cnpj_destinador, cod_residuo, uf AS uf_dest, municipio AS mun_dest,
               COALESCE(qtd_t_recente, 0) AS qtd_t_recente,
               COALESCE(n_geradores, 0) AS n_geradores, intermediario
        FROM demandas
        WHERE recupera = 1 AND ativo_ibama = 1 AND ano_ultimo >= {ANO_CORTE}
          AND uf IN ({lista_sql(config.UFS_RECUPERADOR)})
          AND cnpj_destinador NOT IN {inativas}""", con)
    print(f"ofertas recentes de empresas ativas: {len(of):,} | recuperadores ativos: {len(dem):,}")

    of = geo.com_coordenadas(of, "uf", "municipio", "")
    dem = geo.com_coordenadas(dem, "uf_dest", "mun_dest", "")
    dem = dem.rename(columns={"lat": "lat_d", "lon": "lon_d"})
    if of.lat.isna().all():
        print("AVISO: sem coordenadas (rode o passo 1): a ordem por km fica igual para todos.")
    else:
        print(f"sem coordenada: {of.lat.isna().sum():,} ofertas, {dem.lat_d.isna().sum():,} demandas")

    # Um código de resíduo por vez, para não montar o produto cartesiano inteiro
    partes = []
    dem["cod_comprador"] = dem["cod_residuo"]
    dem_por_cod = dict(tuple(dem.groupby("cod_residuo")))
    for cod, o in of.groupby("cod_residuo"):
        partes += casar(o, cod, dem_por_cod)
    c = pd.concat(partes, ignore_index=True)

    # Já existe relação entre os dois? (destinador já recebe desse gerador)
    ja = pd.read_sql("""SELECT DISTINCT cnpj_gerador AS cnpj,
                               cnpj_destinador, 1 AS ja_atende
                        FROM destinacoes WHERE length(cnpj_gerador) = 14""", con)
    c = c.merge(ja, on=["cnpj", "cnpj_destinador"], how="left").fillna({"ja_atende": 0})

    c["posicao"] = c[f"posicao_{config.RANKING_PADRAO}"]
    out = c[["cnpj", "cod_residuo", "posicao", "posicao_admin", "posicao_km",
             "cnpj_destinador", "proximidade", "distancia_km", "qtd_t_recente",
             "ja_atende", "equivalente", "cod_comprador"]].rename(
        columns={"cnpj": "cnpj_gerador", "qtd_t_recente": "dest_qtd_t_recente"})
    for col in ["posicao", "posicao_admin", "posicao_km"]:
        out[col] = out[col].astype("Int64")
    out["ja_atende"] = out["ja_atende"].astype(int)

    con.execute("DROP TABLE IF EXISTS casamentos")
    out.to_sql("casamentos", con, index=False, chunksize=50_000)
    con.execute("CREATE INDEX ix_cas ON casamentos(cnpj_gerador, cod_residuo)")
    con.execute("CREATE INDEX ix_cas_dest ON casamentos(cnpj_destinador)")
    con.execute("ANALYZE")   # estatísticas para o SQLite escolher bem os índices no app
    con.commit()

    padrao = out[out.posicao.notna()]
    print(f"casamentos: {len(out):,} linhas ({len(padrao):,} na ordem padrão "
          f"'{config.RANKING_PADRAO}') para "
          f"{padrao[['cnpj_gerador', 'cod_residuo']].drop_duplicates().shape[0]:,} ofertas")
    n = lambda d: d[["cnpj_gerador", "cod_residuo"]].drop_duplicates().shape[0]
    eq = padrao[padrao.equivalente == 1]
    print(f"material equivalente: {len(eq):,} sugestões para {n(eq):,} ofertas; "
          f"{n(eq[eq.posicao == 1]):,} ofertas não tinham comprador do código exato")
    top = out[out.posicao_admin.eq(1) | out.posicao_km.eq(1)]
    a = top[top.posicao_admin.eq(1)].set_index(["cnpj_gerador", "cod_residuo"]).cnpj_destinador
    k = top[top.posicao_km.eq(1)].set_index(["cnpj_gerador", "cod_residuo"]).cnpj_destinador
    print(f"1ª sugestão diferente entre as duas ordens: {(a != k.reindex(a.index)).mean():.0%} das ofertas")
    d1 = out[out.posicao.eq(1)].distancia_km
    print(f"distância da 1ª sugestão (padrão): mediana {d1.median():.0f} km, "
          f"até 150 km: {(d1 <= 150).mean():.0%}")


if __name__ == "__main__":
    main()
