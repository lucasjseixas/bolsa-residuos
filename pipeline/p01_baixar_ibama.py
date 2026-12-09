"""
Passo 1: baixa os cinco conjuntos de resíduos do Ibama (RAPP) e as
coordenadas dos municípios (usadas na distância em km do passo 5).

Uso:  python -m pipeline.p01_baixar_ibama

Cada arquivo é baixado inteiro (o maior, de geradores, tem ~800 MB) e salvo em
dados/brutos/ibama/<nome>.csv. Se o arquivo já existe, é pulado; apague-o
para forçar um novo download (o Ibama atualiza os dados uma vez por ano).
"""
import subprocess

import config


def baixar(nome_arquivo: str) -> None:
    destino = config.BRUTOS_IBAMA / f"{nome_arquivo}.csv"
    if destino.exists() and destino.stat().st_size > 0:
        print(f"já existe: {destino.name}")
        return
    url = config.IBAMA_URL.format(nome=nome_arquivo)
    # curl é usado porque lida bem com proxies corporativos e retomada (-C -).
    subprocess.run(
        ["curl", "-sS", "-f", "-C", "-", "-m", "3600", "-o", str(destino), url],
        check=True,
    )
    print(f"baixado: {destino.name} ({destino.stat().st_size // 1_048_576} MB)")


def baixar_coordenadas() -> None:
    destino = config.DADOS / "brutos" / "municipios_coord.csv"
    if destino.exists() and destino.stat().st_size > 0:
        print(f"já existe: {destino.name}")
        return
    subprocess.run(["curl", "-sS", "-f", "-m", "300", "-o", str(destino),
                    config.MUNICIPIOS_COORD_URL], check=True)
    print(f"baixado: {destino.name}")


if __name__ == "__main__":
    for nome in config.IBAMA_CONJUNTOS.values():
        baixar(nome)
    baixar_coordenadas()
