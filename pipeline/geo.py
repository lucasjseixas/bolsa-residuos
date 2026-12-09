"""
Coordenadas dos municípios e distância em linha reta (km).

As coordenadas vêm do CSV público kelvins/municipios-brasileiros (sede de
cada município, baseado no IBGE), baixado pelo passo 1 em
dados/brutos/municipios_coord.csv. O Ibama grava o município só pelo nome,
então o casamento é por UF + nome normalizado (sem acento, maiúsculo, sem
pontuação), com config.MUNICIPIO_APELIDOS para grafias antigas.

Distância em linha reta subestima a rodoviária (em geral 20% a 40% a mais),
mas ordena os candidatos quase da mesma forma, que é o que importa aqui.
"""
import re
import unicodedata

import numpy as np
import pandas as pd

import config

ARQUIVO = config.DADOS / "brutos" / "municipios_coord.csv"
UF_CODIGO = {11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO",
             21: "MA", 22: "PI", 23: "CE", 24: "RN", 25: "PB", 26: "PE", 27: "AL",
             28: "SE", 29: "BA", 31: "MG", 32: "ES", 33: "RJ", 35: "SP", 41: "PR",
             42: "SC", 43: "RS", 50: "MS", 51: "MT", 52: "GO", 53: "DF"}


def normalizar(nome) -> str:
    s = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9]", " ", s)).strip()
    return config.MUNICIPIO_APELIDOS.get(s, s)


def coordenadas() -> pd.DataFrame | None:
    """uf, chave (nome normalizado), lat, lon. None se o CSV não foi baixado."""
    if not ARQUIVO.exists():
        return None
    m = pd.read_csv(ARQUIVO)
    return pd.DataFrame({"uf": m.codigo_uf.map(UF_CODIGO), "chave": m.nome.map(normalizar),
                         "lat": m.latitude, "lon": m.longitude})


def com_coordenadas(df: pd.DataFrame, uf: str, mun: str, prefixo: str) -> pd.DataFrame:
    """Acrescenta <prefixo>lat e <prefixo>lon pelo par (uf, município)."""
    c = coordenadas()
    if c is None:
        return df.assign(**{f"{prefixo}lat": np.nan, f"{prefixo}lon": np.nan})
    chave = df[mun].map(normalizar)
    c = c.rename(columns={"uf": uf, "lat": f"{prefixo}lat", "lon": f"{prefixo}lon"})
    return df.assign(chave=chave).merge(c, on=[uf, "chave"], how="left").drop(columns="chave")


def km(lat1, lon1, lat2, lon2):
    """Distância em linha reta (haversine), em km. Aceita arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))
