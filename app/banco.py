"""Conexão com o banco do pipeline: uma por requisição, somente leitura."""
import sqlite3

from flask import g

import config


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(f"file:{config.BANCO}?mode=ro", uri=True)
        g.db.row_factory = sqlite3.Row
        tabelas = {r[0] for r in g.db.execute("SELECT name FROM sqlite_master")}
        g.tem_empresas = "empresas" in tabelas   # contatos e porte só após o passo 3
    return g.db


def fechar(_):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def linhas(sql: str, params=()) -> list[dict]:
    return [dict(r) for r in db().execute(sql, params)]
