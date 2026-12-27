"""
Passo 1: confere (e, se possível, baixa) os cinco conjuntos de resíduos do
Ibama (RAPP) e as coordenadas dos municípios (distância em km do passo 5).

Uso:  python -m pipeline.p01_baixar_ibama

ATENÇÃO (26/12/2026): o Ibama tirou do ar o download direto. O portal
dadosabertos.ibama.gov.br responde 403 com o aviso de que os dados passam a ser
publicados no dados.gov.br, que não oferece um link fixo sem cadastro. Enquanto
for assim, os arquivos novos são baixados À MÃO:
  1. abra config.IBAMA_PORTAL_NOVO no navegador e procure "resíduos sólidos";
  2. baixe o CSV de cada conjunto;
  3. salve em dados/brutos/ibama/<nome>.csv (os nomes estão no config) e rode
     este passo de novo: ele confere se cada arquivo é o certo.
Se um link direto voltar a existir, basta trocar config.IBAMA_URL.

O arquivo que já existe nunca é apagado nem sobrescrito. NÃO apague os CSVs
locais para "forçar" um download: hoje eles não podem ser baixados de novo.
"""
import subprocess
import sys

import config

# Uma coluna que só existe no conjunto certo, para pegar troca de arquivos
COLUNA_CHAVE = {
    "residuoSolidosGerador": "CNPJ do gerador",
    "residuoSolidosDestinador": "CNPJ do destinador",
    "residuoSolidosTransportador": "CNPJ do transportador",
    "residuoSolidosArmazenador": "CNPJ do armazenador",
    "produtosReciclados": "CNPJ",
}


def problema(caminho, nome: str) -> str | None:
    """Por que o arquivo não serve (ou None): vazio, página HTML, conjunto trocado."""
    with open(caminho, encoding="utf-8-sig", errors="replace") as fh:
        cabecalho = fh.readline().strip()
    colunas = [c.strip().strip('"') for c in cabecalho.split(";")]
    if len(colunas) < 3:
        return "não é um CSV separado por ponto e vírgula"
    chave = COLUNA_CHAVE[nome]
    if not (chave in colunas or (nome == "produtosReciclados" and any("CNPJ" in c for c in colunas))):
        return f"não tem a coluna '{chave}': parece ser de outro conjunto"
    return None


def baixar(nome: str) -> bool:
    destino = config.BRUTOS_IBAMA / f"{nome}.csv"
    if destino.exists() and destino.stat().st_size > 0:
        erro = problema(destino, nome)
        print(f"{'já existe' if not erro else 'PROBLEMA'}: {destino.name}" + (f" ({erro})" if erro else ""))
        return erro is None
    # Baixa ao lado: um download interrompido não passa por arquivo pronto.
    parcial = destino.with_suffix(".csv.part")
    # curl é usado porque lida bem com proxies corporativos e retomada (-C -).
    r = subprocess.run(["curl", "-sS", "-f", "-L", "-C", "-", "-m", "3600", "-o", str(parcial),
                        config.IBAMA_URL.format(nome=nome)])
    if r.returncode == 0 and parcial.exists():
        erro = problema(parcial, nome)
        if not erro:
            parcial.replace(destino)
            print(f"baixado: {destino.name} ({destino.stat().st_size // 1_048_576} MB)")
            return True
        print(f"{nome}: o site não devolveu o conjunto ({erro})")
        parcial.unlink()
    print(f"FALTA {destino.name}: baixe à mão em {config.IBAMA_PORTAL_NOVO}\n      e salve em {destino}")
    return False


def baixar_coordenadas() -> None:
    destino = config.DADOS / "brutos" / "municipios_coord.csv"
    if destino.exists() and destino.stat().st_size > 0:
        print(f"já existe: {destino.name}")
        return
    subprocess.run(["curl", "-sS", "-f", "-m", "300", "-o", str(destino),
                    config.MUNICIPIOS_COORD_URL], check=True)
    print(f"baixado: {destino.name}")


if __name__ == "__main__":
    prontos = [baixar(nome) for nome in config.IBAMA_CONJUNTOS.values()]
    baixar_coordenadas()
    if not all(prontos):
        sys.exit("Faltam arquivos do Ibama: veja as linhas acima.")
