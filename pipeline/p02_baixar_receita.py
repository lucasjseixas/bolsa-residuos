"""
Passo 2: baixa os arquivos do CNPJ da Receita Federal (edição em config.py).

Uso:  python -m pipeline.p02_baixar_receita

São ~6,5 GB. Baixa 3 arquivos ao mesmo tempo, cada um com retomada: se a
conexão cair, continua de onde parou (o arquivo fica como .part até
terminar). O servidor da Receita às vezes "congela" uma transferência sem
derrubá-la; por isso uma transferência abaixo de 10 KB/s por 60 s é
abortada e retomada (--speed-limit/--speed-time). Com 6 conexões ao mesmo
tempo, em 11/11/2026, todas congelaram depois de ~12 MB.

Só baixamos o que o sistema usa: Estabelecimentos (endereço, CNAE, contato),
Empresas (razão social, porte), Cnaes e Municipios (tabelas de códigos) e
Simples (só para saber quem é MEI). Sócios não são usados.
"""
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import config

PARALELO = 3
TENTATIVAS = 30


def baixar(nome: str) -> str:
    final = config.BRUTOS_RECEITA / nome
    parcial = final.with_suffix(final.suffix + ".part")
    if final.exists():
        return f"já existe: {nome}"
    for tentativa in range(1, TENTATIVAS + 1):
        r = subprocess.run([
            "curl", "-sS", "-f", "-C", "-", "-m", "7200",
            "--speed-limit", "10240", "--speed-time", "60",
            "-u", f"{config.RECEITA_TOKEN}:",       # WebDAV público do Nextcloud
            "-o", str(parcial), config.RECEITA_URL + nome,
        ])
        if r.returncode == 0:
            parcial.rename(final)
            return f"ok: {nome}"
        print(f"{nome}: tentativa {tentativa} falhou, retomando", flush=True)
        time.sleep(15)  # espera curta antes de tentar de novo
    return f"FALHOU: {nome} (rode o passo de novo para retomar)"


if __name__ == "__main__":
    with ThreadPoolExecutor(PARALELO) as pool:
        for msg in pool.map(baixar, config.RECEITA_ARQUIVOS):
            print(msg, flush=True)
