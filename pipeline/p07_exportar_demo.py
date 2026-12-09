"""
Passo 7 (opcional): exporta uma demonstração navegável sem servidor.

Uso:  python -m pipeline.p07_exportar_demo

Gera dados/saida/demo/ com:
  index.html     a mesma tela do app, com FONTE = "estatico"
  dados/<UF>.json  as maiores ofertas de cada estado, já com os recuperadores
                   sugeridos, contatos (se a Receita foi carregada) e
                   transportadores

Serve para publicar ou mandar a demonstração para quem não vai rodar Python.
O limite por estado mantém cada arquivo pequeno; a base completa fica no banco.
"""
import json
import shutil
import sqlite3

import pandas as pd

import config

ANO_CORTE = config.ANO_CORTE   # só ofertas e demandas declaradas a partir deste ano
OFERTAS_POR_UF = 2000
SUGESTOES_POR_OFERTA = 3   # na demo; o banco guarda 5
DEMO = config.SAIDA / "demo"


def registros(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> lista de dicts sem NaN (JSON não aceita NaN)."""
    return json.loads(df.to_json(orient="records", force_ascii=False))


def main():
    con = sqlite3.connect(config.BANCO)
    tem_emp = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='empresas'").fetchone())
    (DEMO / "dados").mkdir(parents=True, exist_ok=True)

    # A demo usa a tela de lista + detalhe (a tabela do index.html precisa da API)
    html = (config.RAIZ / "app" / "static" / "lista.html").read_text(encoding="utf-8")
    (DEMO / "index.html").write_text(
        html.replace('const FONTE = "api";', 'const FONTE = "estatico";'), encoding="utf-8")

    # empresas baixadas na Receita ficam fora, como nos casamentos (D16)
    ativas = "AND o.cnpj NOT IN (SELECT cnpj FROM empresas WHERE ativa = 0)" if tem_emp else ""
    for uf in config.UF_SIGLA.values():
        total = con.execute(f"SELECT COUNT(*) FROM ofertas WHERE uf=? AND ano_ultimo >= {ANO_CORTE}",
                            (uf,)).fetchone()[0]
        # Metade = maiores ofertas do estado; metade = maiores que hoje vão
        # para disposição (as oportunidades). Juntas, até OFERTAS_POR_UF.
        base_sql = f"""
            SELECT o.cnpj, o.razao_social, o.municipio, o.atividade, o.cod_residuo,
                   r.descricao AS residuo, o.perigoso, o.ano_ultimo,
                   CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE o.qtd_t_ano_ultimo END AS toneladas,
                   o.qtd_ano_ultimo, o.unidade, o.destino_atual, o.destinador_atual, o.operacao_atual
            FROM ofertas o JOIN residuos r USING (cod_residuo)
            WHERE o.uf = ? AND o.ano_ultimo >= {ANO_CORTE} {ativas} {{extra}}
            ORDER BY (o.volume_suspeito = 0) DESC, o.qtd_t_ano_ultimo DESC
            LIMIT {OFERTAS_POR_UF // 2}"""
        of = pd.concat([
            pd.read_sql(base_sql.format(extra=""), con, params=(uf,)),
            pd.read_sql(base_sql.format(extra="AND o.destino_atual = 'disposicao'"), con, params=(uf,)),
        ]).drop_duplicates(["cnpj", "cod_residuo"])
        of = of.sort_values("toneladas", ascending=False, na_position="last")

        contato = ", e.telefone1, e.email" if tem_emp else ""
        junta = "LEFT JOIN empresas e ON e.cnpj = c.cnpj_destinador" if tem_emp else ""
        sug = pd.read_sql(f"""
            SELECT c.cnpj_gerador AS cnpj, c.cod_residuo, c.posicao, c.proximidade,
                   c.distancia_km, c.ja_atende,
                   c.cnpj_destinador, d.razao_social, d.uf, d.municipio, d.operacoes,
                   d.intermediario,
                   d.qtd_t_recente, d.n_geradores {contato}
            FROM casamentos c
            JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_residuo
            {junta}
            JOIN ofertas o ON o.cnpj = c.cnpj_gerador AND o.cod_residuo = c.cod_residuo
            WHERE o.uf = ? AND o.ano_ultimo >= {ANO_CORTE}
              AND c.posicao <= {SUGESTOES_POR_OFERTA}""", con, params=(uf,))
        chave = set(zip(of.cnpj, of.cod_residuo))
        # máscara como Series: uma lista vazia seria lida como seleção de colunas
        sug = sug[pd.Series([k in chave for k in zip(sug.cnpj, sug.cod_residuo)],
                            index=sug.index, dtype=bool)]
        por_oferta = {k: registros(g.drop(columns=["cnpj", "cod_residuo"]).sort_values("posicao"))
                      for k, g in sug.groupby(["cnpj", "cod_residuo"])}

        geradores = {}
        if tem_emp and len(of):
            marc = ",".join("?" * len(of.cnpj.unique()))
            emp = pd.read_sql(f"SELECT cnpj, telefone1, email FROM empresas WHERE cnpj IN ({marc})",
                              con, params=list(of.cnpj.unique()))
            geradores = {r["cnpj"]: r for r in registros(emp)}

        lista = registros(of)
        for o in lista:
            o["uf"] = uf
            o["sugestoes"] = por_oferta.get((o["cnpj"], o["cod_residuo"]), [])
            o["gerador"] = geradores.get(o["cnpj"])

        transp = pd.read_sql("""SELECT cnpj, razao_social, municipio, n_clientes, ano_ultimo
                                FROM transportadores WHERE uf = ? AND ativo_ibama = 1
                                ORDER BY n_clientes DESC LIMIT 30""", con, params=(uf,))
        n_rec = con.execute(f"""SELECT COUNT(DISTINCT cnpj_destinador) FROM demandas
                                WHERE uf = ? AND recupera = 1 AND ano_ultimo >= {ANO_CORTE}""",
                            (uf,)).fetchone()[0]
        saida = {
            "uf": uf, "total_ofertas_estado": total, "n_recuperadores": n_rec,
            "municipios": sorted(of.municipio.dropna().unique().tolist()),
            "residuos": dict(of.groupby("cod_residuo")["residuo"].first().sort_index()),
            "ofertas": lista, "transportadores": registros(transp),
        }
        (DEMO / "dados" / f"{uf}.json").write_text(
            json.dumps(saida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(uf, len(lista), "ofertas", flush=True)
    print("demo:", DEMO)


if __name__ == "__main__":
    main()
