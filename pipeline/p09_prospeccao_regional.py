"""
Passo 9: planilha de prospecção da região piloto (config.REGIAO_*).

Uso:  python -m pipeline.p09_prospeccao_regional

Substitui as planilhas "Mercado_Bolsa_Residuos_*.xlsx" feitas fora do
pipeline. Segue as decisões de DECISOES.md:

  Nível A (confirmado)  declarou resíduo ao Ibama desde config.ANO_CORTE
                        (como gerador ou destinador) e está ativo na Receita.
                        O CNAE só descreve; não filtra.
  Nível B (potencial)   não declarou ao Ibama, mas o CNAE indica alguma função
                        (config.funcoes_cnae). Dividido em (D11):
                          B1  classe da CNAE principal com pelo menos
                              config.TAXA_B1 % de declarantes ao Ibama na UF,
                              ou com função de comprador/elo/operador
                          B2  o resto (gera resíduo, mas raramente é obrigado
                              a declarar: confecção, panificação etc.)

  MEI                   fora da lista de prospecção; só aparece nas contagens.
  Empresário individual ENTRA na lista, SEM telefone e e-mail (LGPD).
  (não MEI)
  Pessoa jurídica       contato mantido, sem valores falsos nem de contador.

Funções (D13): gerador -> comprador é o casamento; "elo" (transportador e
armazenador do Ibama, intermediário R12, comércio de sucata) é só etiqueta,
para saber quem pode viabilizar o negócio. Elos não entram no casamento.

Abas: Notas, Resumo (por município), Oportunidades (cada resíduo dos
geradores da região com os 3 compradores sugeridos pelo passo 5),
Prospecção (empresas; geradores do nível A trazem a melhor oportunidade),
Calibração CNAE.
Sem a Receita (passos 2 e 3), sai só o nível A, sem contatos nem CNAE.
"""
import sqlite3
import unicodedata

import pandas as pd

import config

ANO = config.ANO_CORTE


def slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return t.lower().replace(" ", "_")


SAIDA = config.SAIDA / f"prospeccao_{slug(config.REGIAO_NOME)}.xlsx"


def ibama_regiao(con, municipios: list[str]) -> pd.DataFrame:
    """Uma linha por CNPJ declarado ao Ibama na região, com o que declarou."""
    marc = ",".join("?" * len(municipios))
    params = [config.REGIAO_UF, *municipios]
    ger = pd.read_sql(f"""
        SELECT cnpj, MAX(razao_social) AS razao_ibama, MAX(municipio) AS municipio_ibama,
               COUNT(*) AS residuos_gerados,
               ROUND(SUM(CASE WHEN volume_suspeito = 0 THEN qtd_t_ano_ultimo END), 1) AS toneladas_geradas,
               SUM(destino_atual = 'disposicao') AS residuos_para_disposicao,
               SUM(perigoso) AS residuos_perigosos
        FROM ofertas
        WHERE ano_ultimo >= {ANO} AND uf = ? AND municipio IN ({marc})
        GROUP BY cnpj""", con, params=params)
    dest = pd.read_sql(f"""
        SELECT cnpj_destinador AS cnpj, MAX(razao_social) AS razao_ibama,
               MAX(municipio) AS municipio_ibama,
               SUM(recupera = 1 AND intermediario = 0) AS residuos_recuperados,
               SUM(intermediario = 1) AS residuos_intermediados,
               SUM(recupera = 0) AS residuos_so_disposicao,
               ROUND(SUM(CASE WHEN recupera = 1 THEN qtd_t_recente END), 1) AS toneladas_recuperadas
        FROM demandas
        WHERE ano_ultimo >= {ANO} AND uf = ? AND municipio IN ({marc})
        GROUP BY cnpj_destinador""", con, params=params)
    a = ger.merge(dest, on="cnpj", how="outer", suffixes=("", "_d"))
    for c in ["razao_ibama", "municipio_ibama"]:
        a[c] = a[c].fillna(a.pop(f"{c}_d"))
    # Elos declarados ao Ibama: transportadores e armazenadores da região
    for tabela, papel in [("transportadores", "transportador"), ("armazenadores", "armazenador")]:
        t = pd.read_sql(f"""SELECT cnpj, razao_social AS razao_ibama, municipio AS municipio_ibama,
                                   1 AS elo_{papel}
                            FROM {tabela}
                            WHERE ano_ultimo >= {ANO} AND uf = ? AND municipio IN ({marc})""",
                        con, params=params)
        a = a.merge(t, on="cnpj", how="outer", suffixes=("", "_t"))
        for c in ["razao_ibama", "municipio_ibama"]:
            a[c] = a[c].fillna(a.pop(f"{c}_t"))
    num = ["residuos_gerados", "residuos_para_disposicao", "residuos_perigosos",
           "residuos_recuperados", "residuos_intermediados", "residuos_so_disposicao",
           "elo_transportador", "elo_armazenador"]
    a[num] = a[num].fillna(0).astype(int)

    def funcoes(r):
        f = []
        if r.residuos_gerados:
            f.append("gerador")
        if r.residuos_recuperados:
            f.append("comprador (recupera)")
        if r.residuos_so_disposicao and not (r.residuos_recuperados or r.residuos_intermediados):
            f.append("destinador (só disposição)")
        elos = [n for n, v in [("intermediário R12", r.residuos_intermediados),
                               ("transportador", r.elo_transportador),
                               ("armazenador", r.elo_armazenador)] if v]
        if elos:
            f.append("elo: " + ", ".join(elos))
        return ", ".join(f)
    a["funcoes_ibama"] = a.apply(funcoes, axis=1)
    return a[a.cnpj.str.len() == 14]


def calibracao(con) -> pd.DataFrame:
    """Por classe da CNAE principal, que fração dos estabelecimentos ATIVOS da
    UF da região declara resíduo ao Ibama. O denominador vem de
    contagem_cnae.csv (passo 3), que conta todos os ativos, mantidos ou não;
    o numerador vem da tabela empresas, que guarda todo CNPJ citado pelo
    Ibama. Base para ajustar o config e para separar B1 de B2 (D11)."""
    cont = pd.read_csv(config.INTERMEDIARIOS / "contagem_cnae.csv", sep=";",
                       dtype={"uf": str, "classe": str})
    cont = cont[cont.uf == config.REGIAO_UF].set_index("classe").ativos
    e = pd.read_sql("SELECT cnpj, cnae_principal FROM empresas WHERE ativa = 1 AND uf = ?",
                    con, params=(config.REGIAO_UF,))
    ger = set(pd.read_sql(f"SELECT DISTINCT cnpj FROM ofertas WHERE ano_ultimo >= {ANO}", con).cnpj)
    rec = set(pd.read_sql(f"""SELECT DISTINCT cnpj_destinador AS cnpj FROM demandas
                              WHERE recupera = 1 AND ano_ultimo >= {ANO}""", con).cnpj)
    e["classe"] = e.cnae_principal.str[:4]
    num = e.assign(gera=e.cnpj.isin(ger), recupera=e.cnpj.isin(rec)).groupby("classe")[["gera", "recupera"]].sum()
    c = pd.DataFrame({"ativos": cont}).join(num).fillna(0)
    cn = pd.read_csv(config.INTERMEDIARIOS / "cnaes.csv", sep=";", dtype=str)
    c["descricao"] = c.index.map(cn.assign(classe=cn.codigo.str[:4]).groupby("classe").descricao.first())
    c["% gerador Ibama"] = (100 * c.gera / c.ativos).round(1)
    c["% recuperador Ibama"] = (100 * c.recupera / c.ativos).round(1)
    c["função no config"] = c.index.map(lambda k: ", ".join(config.funcoes_cnae(k + "000")))
    c = c[c.ativos >= 10].sort_values("ativos", ascending=False).reset_index()
    c[["ativos", "gera", "recupera"]] = c[["ativos", "gera", "recupera"]].astype(int)
    return c[["classe", "descricao", "ativos", "gera", "recupera", "% gerador Ibama",
              "% recuperador Ibama", "função no config"]].rename(columns={
        "classe": "Classe CNAE", "descricao": "Descrição", "ativos": "Estabelecimentos ativos",
        "gera": "Declaram como gerador", "recupera": "Declaram como recuperador"})


NOTAS = [
    ("Planilha de prospecção", f"{config.REGIAO_NOME} ({config.REGIAO_UF}). Gerada pelo passo 9 do pipeline."),
    ("Fontes", "Ibama RAPP (declarações desde " + str(ANO) + ") e Receita Federal, CNPJ "
     f"(edição {config.RECEITA_EDICAO}, estabelecimentos ativos)."),
    ("Nível A: confirmado", "Declarou resíduo ao Ibama (gerador ou destinador) e está ativo na Receita. "
     "É a lista prioritária. O CNAE só descreve, não filtra."),
    ("Nível B: potencial", "Não declarou ao Ibama; o CNAE indica alguma função (config.py). "
     "Estimativa: confirmar caso a caso antes de qualquer abordagem. Gerador conta só pela "
     "CNAE principal; comprador e operador, pela principal ou secundárias."),
    ("Nível B1 e B2", f"B1: a classe da CNAE principal tem pelo menos {config.TAXA_B1:g}% dos "
     f"estabelecimentos ativos do {config.REGIAO_UF} declarando ao Ibama (aba Calibração CNAE), "
     "ou a empresa tem função de comprador/operador. B2: o resto, prioridade menor."),
    ("DECISÃO: empresário individual", "Empresário individual que NÃO é MEI entra na prospecção, "
     "mas SEM telefone e e-mail: o contato dele é dado pessoal (LGPD). Abordagem por canal "
     "institucional obtido caso a caso. Decidido em 11/11/2026 (DECISOES.md)."),
    ("DECISÃO: MEI", "MEI (opção MEI no Simples) fica FORA da lista de prospecção e sem contato. "
     "Continua no cruzamento com o Ibama e nas contagens do Resumo."),
    ("Contatos removidos", "Valores de preenchimento (99999-9999, xxx@xxx) e contatos repetidos em "
     f"{config.CONTATO_COMPARTILHADO_MIN} ou mais empresas (contador/escritório). "
     "A coluna 'Contato omitido' diz o motivo."),
    ("LGPD", "Base legal: legítimo interesse. Registrar a origem do contato, oferecer descadastro "
     "e não fazer disparo em massa (WhatsApp ou e-mail)."),
    ("Volumes", "Autodeclarados ao Ibama. Volumes com erro provável de unidade ficam vazios."),
    ("Oportunidades", "Cada resíduo declarado pelos geradores da região, com os 3 compradores "
     "sugeridos (empresas que já recebem e recuperam o MESMO código no Ibama), do mais próximo "
     "em km para o mais distante. Primeiro os resíduos que hoje vão para aterro/incineração."),
    ("Elo", "Quem liga gerador e comprador sem ser o destino final: transportador ou armazenador "
     "declarado ao Ibama, intermediário R12 ou comércio de sucata (CNAE). Só etiqueta: não entra "
     "no casamento."),
]


def oportunidades(con, municipios: list[str], tem_emp: bool) -> pd.DataFrame:
    """O cruzamento em si: resíduo do gerador -> comprador sugerido (passo 5)."""
    marc = ",".join("?" * len(municipios))
    contato = """, eg.telefone1 AS tel_gerador, eg.email AS email_gerador,
                 ec.telefone1 AS tel_comprador, ec.email AS email_comprador""" if tem_emp else ""
    junta = """LEFT JOIN empresas eg ON eg.cnpj = o.cnpj
               LEFT JOIN empresas ec ON ec.cnpj = c.cnpj_destinador""" if tem_emp else ""
    return pd.read_sql(f"""
        SELECT o.cnpj AS cnpj_gerador, o.razao_social AS gerador, o.municipio AS mun_gerador,
               o.cod_residuo, o.cod_residuo || ' - ' || r.descricao AS residuo,
               CASE o.perigoso WHEN 1 THEN 'Sim' ELSE 'Não' END AS perigoso,
               CASE WHEN o.volume_suspeito = 1 THEN NULL ELSE ROUND(o.qtd_t_ano_ultimo, 1) END AS toneladas,
               o.ano_ultimo, o.destino_atual, o.destinador_atual,
               c.posicao, d.razao_social AS comprador, c.cnpj_destinador AS cnpj_comprador,
               d.municipio || '/' || d.uf AS local_comprador, c.distancia_km,
               d.n_geradores AS comprador_n_geradores, ROUND(d.qtd_t_recente, 1) AS comprador_t_3anos,
               d.operacoes,
               CASE d.intermediario WHEN 1 THEN 'Sim' ELSE 'Não' END AS comprador_intermediario,
               CASE c.equivalente WHEN 1 THEN c.cod_comprador ELSE '' END AS codigo_equivalente,
               CASE c.ja_atende WHEN 1 THEN 'Sim' ELSE 'Não' END AS ja_atende,
               tr.razao_social AS transportadora,
               CASE ts.nivel WHEN 1 THEN 'já transportou para este gerador' WHEN 2 THEN 'recebe resíduo deste gerador (provável)'
                             WHEN 3 THEN 'trabalha com empresas do município' WHEN 4 THEN 'trabalha com empresas a até 50 km' END AS transp_motivo {contato}
        FROM ofertas o
        JOIN residuos r USING (cod_residuo)
        JOIN casamentos c ON c.cnpj_gerador = o.cnpj AND c.cod_residuo = o.cod_residuo
                         AND c.posicao <= 3
        JOIN demandas d ON d.cnpj_destinador = c.cnpj_destinador AND d.cod_residuo = c.cod_comprador
        LEFT JOIN transporte_sugestoes ts ON ts.cnpj_gerador = o.cnpj AND ts.perigoso = o.perigoso AND ts.posicao = 1
        LEFT JOIN transporte_perfil tr ON tr.cnpj = ts.cnpj_transportador
        {junta}
        WHERE o.ano_ultimo >= {ANO} AND o.uf = ? AND o.municipio IN ({marc})
        ORDER BY (o.destino_atual = 'disposicao') DESC, (o.volume_suspeito = 0) DESC,
                 o.qtd_t_ano_ultimo DESC, o.cnpj, o.cod_residuo, c.posicao""",
        con, params=[config.REGIAO_UF, *municipios])


OPORT_COLUNAS = {
    "gerador": "Gerador", "mun_gerador": "Município", "residuo": "Resíduo",
    "perigoso": "Perigoso", "toneladas": "Toneladas (último ano)",
    "ano_ultimo": "Ano", "destino_atual": "Destino atual", "destinador_atual": "Destinador atual",
    "posicao": "Sugestão nº", "comprador": "Comprador sugerido", "local_comprador": "Local do comprador",
    "distancia_km": "Distância (km)", "comprador_n_geradores": "Comprador atende quantos geradores",
    "comprador_t_3anos": "Comprador recebeu (t, 3 anos)", "operacoes": "Operações do comprador",
    "comprador_intermediario": "Comprador é intermediário (R12)",
    "codigo_equivalente": "Material equivalente: recebe o código",
    "ja_atende": "Já recebe deste gerador", "transportadora": "Transportadora sugerida",
    "transp_motivo": "Por que esta transportadora", "tel_gerador": "Telefone gerador",
    "email_gerador": "E-mail gerador", "tel_comprador": "Telefone comprador",
    "email_comprador": "E-mail comprador", "cnpj_gerador": "CNPJ gerador",
    "cnpj_comprador": "CNPJ comprador",
}


def main():
    con = sqlite3.connect(config.BANCO)
    tem_emp = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='empresas'").fetchone())
    muns = sorted(config.REGIAO_MUNICIPIOS)
    a = ibama_regiao(con, muns)
    a["nivel"] = "A"

    if tem_emp:
        marc = ",".join("?" * len(muns))
        emp = pd.read_sql(f"""SELECT * FROM empresas
                              WHERE cnpj IN (SELECT value FROM json_each(?))
                                 OR (uf = ? AND municipio IN ({marc}) AND ativa = 1)""",
                          con, params=[pd.Series(a.cnpj).to_json(orient="values"),
                                       config.REGIAO_UF, *muns])
        lista = a.merge(emp, on="cnpj", how="left")
        inativas = lista[lista.ativa == 0]
        lista = lista[lista.ativa != 0]                      # A: ativo (ou sem registro)
        lista["razao_social"] = lista.razao_social.fillna(lista.razao_ibama)
        lista["municipio"] = lista.municipio.fillna(lista.municipio_ibama)
        cnae = emp[(emp.ativa == 1) & ~emp.cnpj.isin(a.cnpj)
                   & (emp[["cnae_gerador", "cnae_comprador", "cnae_elo", "cnae_operador"]] != "").any(axis=1)]
        calib = calibracao(con)
        taxa = calib.set_index("Classe CNAE")["% gerador Ibama"]
        b1 = ((cnae.cnae_principal.str[:4].map(taxa).fillna(0) >= config.TAXA_B1)
              | (cnae.cnae_comprador != "") | (cnae.cnae_elo != "") | (cnae.cnae_operador != ""))
        b = cnae.assign(nivel=b1.map({True: "B1", False: "B2"}))
        lista = pd.concat([lista, b], ignore_index=True)
        print(f"nível A: {len(a)} ({len(inativas)} inativas na Receita, fora da lista) | "
              f"nível B1: {(b.nivel == 'B1').sum()} | B2: {(b.nivel == 'B2').sum()} (com MEI)")
    else:
        print("Sem tabela empresas (rode os passos 2 e 3): só nível A, sem contatos.")
        lista = a.rename(columns={"razao_ibama": "razao_social", "municipio_ibama": "municipio"})
        for c in ["tipo_pessoa", "prospectar", "nome_fantasia", "cnae_gerador", "cnae_comprador",
                  "cnae_elo", "cnae_operador", "cnae_principal", "cnae_descricao", "porte", "telefone1",
                  "telefone2", "email", "contato_omitido", "endereco", "cep"]:
            lista[c] = None
        lista["prospectar"] = 1

    lista["prospectar"] = lista.prospectar.fillna(1).astype(int)

    op = oportunidades(con, muns, tem_emp)
    melhor = op.groupby("cnpj_gerador").first()           # já vem na ordem de prioridade
    lista["op_residuo"] = lista.cnpj.map(melhor.residuo)
    lista["op_destino"] = lista.cnpj.map(melhor.destino_atual)
    lista["op_comprador"] = lista.cnpj.map(melhor.comprador)
    lista["op_km"] = lista.cnpj.map(melhor.distancia_km)
    # Compradores da lista: quantos resíduos de geradores da região foram sugeridos a eles
    lista["op_recebe"] = lista.cnpj.map(op.groupby("cnpj_comprador").size()).fillna(0).astype(int)
    for c in ["elo_transportador", "elo_armazenador", "residuos_intermediados"]:
        lista[c] = lista[c].fillna(0)
    lista["elo"] = ((lista.elo_transportador + lista.elo_armazenador + lista.residuos_intermediados > 0)
                    | (lista.cnae_elo.fillna("") != ""))

    # Resumo por município (MEI entra só aqui)
    l = lista.fillna({"telefone1": "", "email": "", "tipo_pessoa": ""})
    pros = l.prospectar == 1
    marcas = pd.DataFrame({
        "Município": l.municipio,
        "Nível A: geradores Ibama": (l.nivel == "A") & (l.residuos_gerados > 0),
        "Nível A: compradores Ibama (recuperam)": (l.nivel == "A") & (l.residuos_recuperados > 0),
        "Elos (Ibama ou CNAE)": l.elo & pros,
        "Nível B1: potenciais (CNAE, classe que declara)": (l.nivel == "B1") & pros,
        "Nível B2: potenciais (CNAE, demais)": (l.nivel == "B2") & pros,
        "Empresário individual (sem contato)": (l.tipo_pessoa == "Empresário individual") & pros,
        "MEI (fora da lista)": ~pros,
        "Com telefone ou e-mail": pros & ((l.telefone1 != "") | (l.email != "")),
        "Resíduos com comprador sugerido": l.cnpj.map(op.groupby("cnpj_gerador").cod_residuo.nunique()).fillna(0),
    })
    resumo = (marcas.groupby("Município").sum().astype(int)
              .sort_values("Nível A: geradores Ibama", ascending=False))
    resumo.loc["TOTAL"] = resumo.sum()
    resumo = resumo.reset_index()

    p = lista[lista.prospectar == 1].copy()
    p = p.sort_values(["nivel", "residuos_para_disposicao", "toneladas_geradas"],
                      ascending=[True, False, False], na_position="last")
    p = p.rename(columns={
        "nivel": "Nível", "razao_social": "Razão social", "nome_fantasia": "Nome fantasia",
        "tipo_pessoa": "Tipo de pessoa", "municipio": "Município",
        "funcoes_ibama": "Funções declaradas (Ibama)", "residuos_gerados": "Resíduos gerados",
        "toneladas_geradas": "Toneladas geradas (último ano)",
        "residuos_para_disposicao": "Resíduos indo para disposição",
        "residuos_perigosos": "Resíduos perigosos", "residuos_recuperados": "Resíduos que recupera",
        "residuos_intermediados": "Resíduos que intermedeia (R12)",
        "toneladas_recuperadas": "Toneladas recuperadas (3 anos)",
        "op_residuo": "Melhor oportunidade: resíduo", "op_destino": "Melhor oportunidade: destino atual",
        "op_comprador": "Melhor oportunidade: comprador", "op_km": "Melhor oportunidade: km",
        "op_recebe": "Como comprador: resíduos da região sugeridos",
        "cnae_gerador": "CNAE: gerador", "cnae_comprador": "CNAE: comprador", "cnae_elo": "CNAE: elo",
        "cnae_operador": "CNAE: operador", "cnae_principal": "CNAE principal",
        "cnae_descricao": "Descrição CNAE", "porte": "Porte", "telefone1": "Telefone 1",
        "telefone2": "Telefone 2", "email": "E-mail", "contato_omitido": "Contato omitido",
        "cnpj": "CNPJ", "endereco": "Endereço", "cep": "CEP"})
    colunas = ["Nível", "Razão social", "Nome fantasia", "Tipo de pessoa", "Município",
               "Funções declaradas (Ibama)", "Resíduos gerados", "Toneladas geradas (último ano)",
               "Resíduos indo para disposição", "Resíduos perigosos",
               "Melhor oportunidade: resíduo", "Melhor oportunidade: destino atual",
               "Melhor oportunidade: comprador", "Melhor oportunidade: km",
               "Resíduos que recupera", "Toneladas recuperadas (3 anos)",
               "Como comprador: resíduos da região sugeridos",
               "CNAE: gerador", "CNAE: comprador", "CNAE: elo", "CNAE: operador", "CNAE principal", "Descrição CNAE", "Porte", "Telefone 1",
               "Telefone 2", "E-mail", "Contato omitido", "CNPJ", "Endereço", "CEP"]
    p = p[colunas]

    with pd.ExcelWriter(SAIDA, engine="openpyxl") as xw:
        pd.DataFrame(NOTAS, columns=["Item", "Descrição"]).to_excel(xw, sheet_name="Notas", index=False)
        resumo.to_excel(xw, sheet_name="Resumo", index=False)
        op[[c for c in OPORT_COLUNAS if c in op]].rename(columns=OPORT_COLUNAS).to_excel(
            xw, sheet_name="Oportunidades", index=False)
        p.to_excel(xw, sheet_name="Prospecção", index=False)
        if tem_emp:
            calib.to_excel(xw, sheet_name="Calibração CNAE", index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                larg = max(len(str(c.value or "")) for c in col[:300])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, larg + 2), 70)
    print(f"oportunidades: {op[['cnpj_gerador', 'cod_residuo']].drop_duplicates().shape[0]} "
          f"resíduos de {op.cnpj_gerador.nunique()} geradores, {len(op)} sugestões")
    print(f"planilha: {SAIDA} ({len(p)} empresas na prospecção)")


if __name__ == "__main__":
    main()
