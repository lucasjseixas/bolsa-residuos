"""
Passo 3: filtra a base da Receita para ficar só com o que a bolsa usa.

Uso:  python -m pipeline.p03_filtrar_receita            (reaproveita parciais prontos)
      python -m pipeline.p03_filtrar_receita --refazer   (depois de mudar o config)

A base completa tem ~60 milhões de estabelecimentos. Mantemos apenas:
  (a) estabelecimentos ATIVOS (situação cadastral "02") nas UFs do recorte
      (config.UFS_RECUPERADOR) com alguma função pelo CNAE
      (config.funcoes_cnae: gerador só pela principal; comprador e operador
      pela principal ou secundárias); e
  (b) qualquer estabelecimento cujo CNPJ aparece nas declarações do Ibama,
      de qualquer UF e mesmo que inativo, para não perder quem já declarou.

Também grava simples.csv (só raízes mantidas) para o passo 4 saber quem é MEI,
e contagem_cnae.csv: TODOS os estabelecimentos ativos das UFs do recorte por
UF e classe da CNAE principal, mantidos ou não. É o denominador da aba de
calibração do passo 9 (sem ele, a taxa de quem está fora do filtro sai
inflada, porque só sobrariam os que aparecem no Ibama).
Se mudar a edição (config.RECEITA_EDICAO), os parciais são refeitos sozinhos.
Se mudar o recorte ou as CNAEs no config, rode com --refazer: sem ele, os
parciais estab_<i>.csv já prontos não são refeitos.

Os ZIPs são lidos em fluxo (streaming): nada é descompactado em disco.

Layout dos arquivos da Receita (sem cabeçalho, ";" e latin-1):
  Estabelecimentos: 0 cnpj_basico, 1 ordem, 2 dv, 3 matriz/filial, 4 fantasia,
    5 situação, 10 início atividade, 11 CNAE principal, 12 CNAEs secundárias,
    13-17 endereço, 18 CEP, 19 UF, 20 município (código), 21-24 telefones,
    27 e-mail
  Empresas: 0 cnpj_basico, 1 razão social, 2 natureza jurídica,
    4 capital social, 5 porte
  Simples: 0 cnpj_basico, 1 opção Simples, 4 opção MEI ("S"/"N")
"""
import csv
import io
from collections import Counter
import re
import sys
import zipfile

import config

SAIDA_ESTAB = config.INTERMEDIARIOS / "estabelecimentos.csv"
SAIDA_EMPRESAS = config.INTERMEDIARIOS / "empresas.csv"

# Colunas que gravamos do estabelecimento, na ordem.
COLUNAS_ESTAB = [
    "cnpj", "matriz_filial", "nome_fantasia", "situacao", "inicio_atividade",
    "cnae_principal", "cnaes_secundarias", "tipo_logradouro", "logradouro",
    "numero", "complemento", "bairro", "cep", "uf", "cod_municipio",
    "ddd1", "telefone1", "ddd2", "telefone2", "email",
]


def linhas_zip(caminho):
    """Lê cada linha CSV de todos os arquivos dentro de um ZIP, sem extrair."""
    with zipfile.ZipFile(caminho) as z:
        for nome in z.namelist():
            with z.open(nome) as fh:
                texto = io.TextIOWrapper(fh, encoding="latin-1", newline="")
                yield from csv.reader(texto, delimiter=";")


def cnpjs_do_ibama() -> set:
    """Todos os CNPJs citados nas cinco tabelas do Ibama (14 dígitos)."""
    colunas = {  # índice das colunas que contêm CNPJ em cada arquivo
        "residuoSolidosGerador": [0],
        "residuoSolidosDestinador": [0, 8],
        "residuoSolidosTransportador": [0, 5],
        "residuoSolidosArmazenador": [0, 4, 9],
        "produtosReciclados": [0],
    }
    achados = set()
    for nome, idxs in colunas.items():
        with open(config.BRUTOS_IBAMA / f"{nome}.csv", encoding="utf-8",
                  errors="replace", newline="") as fh:
            leitor = csv.reader(fh, delimiter=";")
            next(leitor)  # cabeçalho
            for linha in leitor:
                for i in idxs:
                    if i < len(linha):
                        digitos = re.sub(r"\D", "", linha[i])
                        if len(digitos) == 14:
                            achados.add(digitos)
    return achados


def relevante(principal: str, secundarias: str) -> bool:
    return config.cnae_relevante(principal, secundarias.split(","))


def tabela_codigos(nome_zip: str, destino: str) -> None:
    """Cnaes e Municipios: só convertem para UTF-8 com cabeçalho."""
    with open(config.INTERMEDIARIOS / destino, "w", newline="", encoding="utf-8") as out:
        w = csv.writer(out, delimiter=";")
        w.writerow(["codigo", "descricao"])
        for linha in linhas_zip(config.BRUTOS_RECEITA / nome_zip):
            w.writerow(linha[:2])


def main():
    # Parciais de outra edição não servem: refaz tudo quando a edição muda.
    marca = config.INTERMEDIARIOS / "edicao_receita.txt"
    refazer = ("--refazer" in sys.argv or not marca.exists()
               or marca.read_text().strip() != config.RECEITA_EDICAO)
    if refazer:
        for i in range(10):
            (config.INTERMEDIARIOS / f"estab_{i}.csv").unlink(missing_ok=True)
        marca.write_text(config.RECEITA_EDICAO)
    tabela_codigos("Cnaes.zip", "cnaes.csv")
    tabela_codigos("Municipios.zip", "municipios.csv")

    ibama = cnpjs_do_ibama()
    print(f"CNPJs citados pelo Ibama: {len(ibama):,}")

    basicos = set()  # raízes (8 dígitos) para filtrar a tabela Empresas
    # Cada ZIP vira um CSV parcial (estab_<i>.csv). Se o parcial já existe, o
    # ZIP não é lido de novo: dá para rodar o passo enquanto o download do
    # passo 2 ainda termina, e repetir depois só para os arquivos que faltam.
    faltando = []
    for i in range(10):
        zip_i = config.BRUTOS_RECEITA / f"Estabelecimentos{i}.zip"
        parcial = config.INTERMEDIARIOS / f"estab_{i}.csv"
        cont_i = config.INTERMEDIARIOS / f"contagem_{i}.csv"
        if parcial.exists() and cont_i.exists():
            continue
        if not zip_i.exists():
            faltando.append(zip_i.name)
            continue
        mantidas = 0
        contagem = Counter()   # (uf, classe CNAE principal) dos ativos do recorte
        tmp = parcial.with_suffix(".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as out:
            w = csv.writer(out, delimiter=";")
            for r in linhas_zip(zip_i):
                if len(r) < 28:
                    continue
                cnpj = r[0] + r[1] + r[2]
                if r[5] == "02" and r[19] in config.UFS_RECUPERADOR:
                    contagem[(r[19], r[11][:4])] += 1
                if ((r[5] == "02" and r[19] in config.UFS_RECUPERADOR
                     and relevante(r[11], r[12])) or cnpj in ibama):
                    w.writerow([cnpj, r[3], r[4], r[5], r[10], r[11], r[12], r[13],
                                r[14], r[15], r[16], r[17], r[18], r[19], r[20],
                                r[21], r[22], r[23], r[24], r[27]])
                    mantidas += 1
        with open(cont_i, "w", newline="", encoding="utf-8") as out:
            w = csv.writer(out, delimiter=";")
            w.writerows([uf, classe, n] for (uf, classe), n in contagem.items())
        tmp.replace(parcial)   # só vira parcial "pronto" depois de completo
        print(f"Estabelecimentos{i}: {mantidas:,} mantidos", flush=True)
    if faltando:
        print("Ainda faltam (rode de novo depois do download):", ", ".join(faltando))
        return

    total = Counter()
    for i in range(10):
        with open(config.INTERMEDIARIOS / f"contagem_{i}.csv", encoding="utf-8") as fh:
            for uf, classe, n in csv.reader(fh, delimiter=";"):
                total[(uf, classe)] += int(n)
    with open(config.INTERMEDIARIOS / "contagem_cnae.csv", "w", newline="", encoding="utf-8") as out:
        w = csv.writer(out, delimiter=";")
        w.writerow(["uf", "classe", "ativos"])
        w.writerows([uf, classe, n] for (uf, classe), n in sorted(total.items()))

    # Junta os 10 parciais num único arquivo com cabeçalho
    with open(SAIDA_ESTAB, "w", newline="", encoding="utf-8") as out:
        out.write(";".join(COLUNAS_ESTAB) + "\n")
        for i in range(10):
            with open(config.INTERMEDIARIOS / f"estab_{i}.csv", encoding="utf-8") as fh:
                for linha in fh:
                    out.write(linha)
                    basicos.add(linha[:8])

    with open(SAIDA_EMPRESAS, "w", newline="", encoding="utf-8") as out:
        w = csv.writer(out, delimiter=";")
        w.writerow(["cnpj_basico", "razao_social", "natureza_juridica",
                    "qualificacao", "capital_social", "porte"])
        for i in range(10):
            for r in linhas_zip(config.BRUTOS_RECEITA / f"Empresas{i}.zip"):
                if r and r[0] in basicos:
                    w.writerow(r[:6])
            print(f"Empresas{i}: ok", flush=True)

    with open(config.INTERMEDIARIOS / "simples.csv", "w", newline="", encoding="utf-8") as out:
        w = csv.writer(out, delimiter=";")
        w.writerow(["cnpj_basico", "opcao_simples", "opcao_mei"])
        for r in linhas_zip(config.BRUTOS_RECEITA / "Simples.zip"):
            if len(r) > 4 and r[0] in basicos:
                w.writerow([r[0], r[1], r[4]])
    print("Simples: ok", flush=True)


if __name__ == "__main__":
    main()
