"""
Passo 8 (opcional): gera uma cópia leve do banco, para compartilhar.

Uso:  python -m pipeline.p08_banco_leve

O banco completo passa de 2 GB por causa das declarações brutas do Ibama e
dos 2,3 milhões de estabelecimentos da Receita. A cópia leve mantém tudo o que
o app usa e corta:
  - declaracoes e destinacoes (dados brutos, reconstruíveis pelo passo 4);
  - empresas que não aparecem em nenhuma oferta, demanda ou operador.
Resultado: dados/saida/bolsa_residuos_leve.sqlite, compactado em .zip.
O app funciona igual apontando para ela (troque config.BANCO).
"""
import sqlite3
import zipfile

import config

LEVE = config.SAIDA / "bolsa_residuos_leve.sqlite"


def main():
    LEVE.unlink(missing_ok=True)
    con = sqlite3.connect(LEVE)
    con.execute(f"ATTACH DATABASE '{config.BANCO}' AS c")
    for t in ["residuos", "ofertas", "demandas", "casamentos", "transportadores", "armazenadores"]:
        con.execute(f"CREATE TABLE {t} AS SELECT * FROM c.{t}")
    con.execute("""
        CREATE TABLE empresas AS SELECT * FROM c.empresas WHERE cnpj IN (
            SELECT cnpj FROM c.ofertas UNION SELECT cnpj_destinador FROM c.demandas
            UNION SELECT cnpj FROM c.transportadores UNION SELECT cnpj FROM c.armazenadores)""")
    # Tabelas vazias com as mesmas colunas, para o app não quebrar se consultar
    for t in ["declaracoes", "destinacoes"]:
        con.execute(f"CREATE TABLE {t} AS SELECT * FROM c.{t} WHERE 0")
    con.commit()
    con.execute("DETACH DATABASE c")
    for sql in [
        "CREATE INDEX ix_of_res ON ofertas(cod_residuo, uf)",
        "CREATE INDEX ix_of_cnpj ON ofertas(cnpj)",
        "CREATE INDEX ix_dem_res ON demandas(cod_residuo, uf)",
        "CREATE INDEX ix_dem_cnpj ON demandas(cnpj_destinador)",
        "CREATE INDEX ix_cas ON casamentos(cnpj_gerador, cod_residuo)",
        "CREATE INDEX ix_tr_uf ON transportadores(uf, municipio)",
        "CREATE UNIQUE INDEX ix_res ON residuos(cod_residuo)",
        "CREATE INDEX ix_emp ON empresas(cnpj)",
    ]:
        con.execute(sql)
    con.commit()
    con.execute("VACUUM")
    con.close()
    with zipfile.ZipFile(LEVE.with_suffix(".zip"), "w", zipfile.ZIP_DEFLATED) as z:
        z.write(LEVE, LEVE.name)
    print(f"{LEVE.name}: {LEVE.stat().st_size // 1_048_576} MB "
          f"(zip: {LEVE.with_suffix('.zip').stat().st_size // 1_048_576} MB)")


if __name__ == "__main__":
    main()
