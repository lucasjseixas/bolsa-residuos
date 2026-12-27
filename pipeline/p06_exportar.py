"""
Passo 6: gera a planilha Excel de resumo para o time comercial.

Uso:  python -m pipeline.p06_exportar

Abas:
  Resumo          números gerais e por estado (sempre preenchida)
  Resíduos        os tipos de resíduo com mais geradores e recuperadores
  Oportunidades   ofertas que hoje vão para aterro/incineração e têm
                  recuperador sugerido: a melhor lista para prospecção
  Recuperadores   quem mais recebe resíduo para reaproveitar
  Operadores      transportadores e armazenadores declarados ao Ibama
"""
import sqlite3

import pandas as pd

import config

ANO_CORTE = config.ANO_CORTE   # só ofertas e demandas declaradas a partir deste ano


def main():
    con = sqlite3.connect(config.BANCO)
    tem_emp = con.execute("SELECT 1 FROM sqlite_master WHERE name='empresas'").fetchone()
    q = lambda sql: pd.read_sql(sql, con)

    por_uf = q(f"""
        SELECT o.uf AS UF, COUNT(*) AS Ofertas, COUNT(DISTINCT o.cnpj) AS Geradores,
               ROUND(SUM(CASE WHEN o.volume_suspeito = 0 THEN o.qtd_t_ano_ultimo END)) AS Toneladas,
               SUM(o.destino_atual = 'disposicao') AS "Vão para disposição",
               SUM(o.destino_atual = 'recuperacao') AS "Já recuperadas"
        FROM ofertas o WHERE o.ano_ultimo >= {ANO_CORTE} GROUP BY o.uf""")
    rec = q(f"""SELECT uf AS UF, COUNT(DISTINCT cnpj_destinador) AS Recuperadores
                FROM demandas WHERE recupera = 1 AND ano_ultimo >= {ANO_CORTE} GROUP BY uf""")
    por_uf = por_uf.merge(rec, on="UF", how="left").fillna({"Recuperadores": 0})
    por_uf = por_uf.sort_values("Ofertas", ascending=False)

    tot = lambda col: int(por_uf[col].sum())
    gerais = pd.DataFrame([
        ("Ofertas de resíduo (gerador x resíduo, declaradas desde 2021)", tot("Ofertas")),
        ("Empresas geradoras", int(q(f"SELECT COUNT(DISTINCT cnpj) n FROM ofertas WHERE ano_ultimo >= {ANO_CORTE}").n[0])),
        ("Toneladas no último ano declarado (sem volumes suspeitos)", tot("Toneladas")),
        ("Ofertas que hoje vão para aterro ou incineração", tot("Vão para disposição")),
        ("Ofertas que já são recuperadas", tot("Já recuperadas")),
        ("Empresas recuperadoras ativas", int(q(f"SELECT COUNT(DISTINCT cnpj_destinador) n FROM demandas WHERE recupera = 1 AND ano_ultimo >= {ANO_CORTE}").n[0])),
        ("Sugestões de casamento", int(q("SELECT COUNT(*) n FROM casamentos").n[0])),
        ("Ofertas com pelo menos uma sugestão", int(q("SELECT COUNT(*) n FROM (SELECT DISTINCT cnpj_gerador, cod_residuo FROM casamentos)").n[0])),
        ("Tipos de resíduo no catálogo", int(q("SELECT COUNT(*) n FROM residuos").n[0])),
        ("Transportadores declarados", int(q("SELECT COUNT(*) n FROM transportadores").n[0])),
    ], columns=["Indicador", "Valor"])

    residuos = q("""SELECT cod_residuo || ' - ' || descricao AS Resíduo,
                           CASE perigoso WHEN 1 THEN 'Sim' ELSE 'Não' END AS Perigoso,
                           n_geradores AS Geradores, n_recuperadores AS Recuperadores
                    FROM residuos ORDER BY n_geradores DESC""")

    contato = ", e.telefone1 AS Telefone, e.email AS \"E-mail\"" if tem_emp else ""
    junta = "LEFT JOIN empresas e ON e.cnpj = o.cnpj" if tem_emp else ""
    oportunidades = q(f"""
        SELECT o.uf AS UF, o.municipio AS Município, o.razao_social AS Gerador,
               o.cnpj AS CNPJ, o.cod_residuo || ' - ' || r.descricao AS Resíduo,
               ROUND(o.qtd_t_ano_ultimo, 1) AS "Toneladas/ano", o.ano_ultimo AS Ano,
               o.destinador_atual AS "Destino atual",
               d.razao_social AS "Recuperador sugerido", d.municipio AS "Município do recuperador",
               CASE d.intermediario WHEN 1 THEN 'Sim' ELSE 'Não' END AS "Intermediário (R12)",
               CASE c.equivalente WHEN 1 THEN c.cod_comprador ELSE '' END AS "Material equivalente: recebe o código",
               c.proximidade AS Proximidade, c.distancia_km AS "Distância (km)" {contato}
        FROM ofertas o
        JOIN residuos r USING (cod_residuo)
        JOIN casamentos c ON c.cnpj_gerador = o.cnpj AND c.cod_residuo = o.cod_residuo AND c.posicao = 1
        JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_comprador
        {junta}
        WHERE o.destino_atual = 'disposicao' AND o.volume_suspeito = 0
          AND o.ano_ultimo >= {ANO_CORTE}
        ORDER BY o.qtd_t_ano_ultimo DESC LIMIT 20000""")
    oportunidades["Proximidade"] = oportunidades["Proximidade"].map(
        {3: "mesmo município", 2: "mesmo estado", 1: "outro estado"})

    recuperadores = q(f"""
        SELECT d.uf AS UF, d.municipio AS Município, d.razao_social AS Recuperador,
               d.cnpj_destinador AS CNPJ, COUNT(*) AS "Tipos de resíduo",
               ROUND(SUM(d.qtd_t_recente)) AS "Toneladas recebidas (3 anos)",
               SUM(d.n_geradores) AS "Geradores atendidos"
        FROM demandas d WHERE d.recupera = 1 AND d.ano_ultimo >= {ANO_CORTE}
        GROUP BY d.cnpj_destinador ORDER BY 6 DESC""")

    operadores = pd.concat([
        q("""SELECT 'Transportador' AS Tipo, uf AS UF, municipio AS Município,
                    razao_social AS Empresa, cnpj AS CNPJ, n_clientes AS Clientes,
                    ano_ultimo AS "Último ano" FROM transportadores"""),
        q("""SELECT 'Armazenador' AS Tipo, uf AS UF, municipio AS Município,
                    razao_social AS Empresa, cnpj AS CNPJ, n_residuos AS Clientes,
                    ano_ultimo AS "Último ano" FROM armazenadores"""),
    ]).sort_values(["UF", "Município", "Clientes"], ascending=[True, True, False])

    with pd.ExcelWriter(config.PLANILHA, engine="openpyxl") as xw:
        gerais.to_excel(xw, sheet_name="Resumo", index=False, startrow=0)
        por_uf.to_excel(xw, sheet_name="Resumo", index=False, startrow=len(gerais) + 3)
        residuos.to_excel(xw, sheet_name="Resíduos", index=False)
        oportunidades.to_excel(xw, sheet_name="Oportunidades", index=False)
        recuperadores.to_excel(xw, sheet_name="Recuperadores", index=False)
        operadores.to_excel(xw, sheet_name="Operadores", index=False)
        # Larguras de coluna legíveis e cabeçalho congelado
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2" if ws.title != "Resumo" else None
            for col in ws.columns:
                largura = max(len(str(c.value or "")) for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, largura + 2), 60)
        xw.book["Resumo"].cell(row=len(gerais) + 3, column=1, value="Por estado")
    print("planilha:", config.PLANILHA)


if __name__ == "__main__":
    main()
