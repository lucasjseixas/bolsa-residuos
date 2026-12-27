"""
Área da equipe: senha, pedidos "Tenho interesse" e a trava das rotas internas.

Regra: o que não está em PUBLICO exige login. Rota nova nasce fechada.

Os pedidos ficam em dados/app/pedidos.sqlite, FORA do banco do pipeline, que é
refeito do zero. Têm dados pessoais de quem pediu contato (LGPD): só a equipe lê,
e podem ser apagados na própria tela.

A senha vem da variável BOLSA_SENHA ou, sem ela, de dados/app/senha_equipe.txt,
criado com uma senha aleatória na primeira vez que o app roda.
"""
import hmac
import os
import secrets
import sqlite3
import time
from collections import defaultdict, deque

from flask import Blueprint, jsonify, redirect, request, send_from_directory, session

import config
from app.banco import linhas

bp = Blueprint("equipe", __name__)
PEDIDOS = config.APP_DADOS / "pedidos.sqlite"
ARQ_SENHA = config.APP_DADOS / "senha_equipe.txt"
ONDE_SENHA = "BOLSA_SENHA" if os.environ.get("BOLSA_SENHA") else str(ARQ_SENHA)
PUBLICO = ("/static/", "/api/publico/")
PUBLICO_EXATO = {"/", "/equipe", "/api/entrar"}
SITUACOES = ("novo", "em contato", "concluído")


def segredo(arquivo, tamanho=12) -> str:
    """Lê o arquivo; se não existe, cria com um valor aleatório."""
    if not arquivo.exists():
        arquivo.write_text(secrets.token_urlsafe(tamanho), encoding="utf-8")
    return arquivo.read_text(encoding="utf-8").strip()


def senha() -> str:
    return os.environ.get("BOLSA_SENHA") or segredo(ARQ_SENHA)


def pedidos() -> sqlite3.Connection:
    con = sqlite3.connect(PEDIDOS)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS pedidos (
        id INTEGER PRIMARY KEY, criado_em TEXT DEFAULT (datetime('now', 'localtime')),
        situacao TEXT DEFAULT 'novo', perfil TEXT, material TEXT, local TEXT,
        alvo_cnpj TEXT, alvo_papel TEXT, nome TEXT, empresa TEXT, telefone TEXT, email TEXT, mensagem TEXT)""")
    return con


# Limite de tentativas por endereço, em memória: basta para um servidor só
_USOS: dict = defaultdict(deque)


def excedeu(nome: str, maximo: int, segundos: int) -> bool:
    fila, agora = _USOS[(nome, request.remote_addr)], time.time()
    while fila and fila[0] < agora - segundos:
        fila.popleft()
    if len(fila) >= maximo:
        return True
    fila.append(agora)
    return False


def instalar(app) -> None:
    app.secret_key = segredo(config.APP_DADOS / "chave_sessao.txt", 32)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=64 * 1024,
                      SESSION_COOKIE_SECURE=os.environ.get("BOLSA_HTTPS") == "1")
    senha()                          # cria o arquivo já na partida
    app.register_blueprint(bp)

    @app.before_request
    def trava():
        if request.path in PUBLICO_EXATO or request.path.startswith(PUBLICO) or session.get("equipe"):
            return None
        if request.path.startswith("/api/"):
            return jsonify({"erro": "área da equipe: faça login"}), 401
        return redirect("/equipe?ir=" + ("/listas" if request.path in ("/listas", "/lista") else "/equipe"))


@bp.get("/equipe")
def tela():
    return send_from_directory(config.RAIZ / "app" / "static", "equipe.html")


@bp.post("/api/entrar")
def entrar():
    if excedeu("senha", 10, 900):
        return jsonify({"erro": "Muitas tentativas. Espere 15 minutos."}), 429
    dada = str((request.get_json(silent=True) or {}).get("senha", ""))
    if not hmac.compare_digest(dada.encode(), senha().encode()):
        return jsonify({"erro": "Senha incorreta."}), 403
    session["equipe"] = True
    return jsonify({"ok": True})


@bp.post("/api/sair")
def sair():
    session.clear()
    return jsonify({"ok": True})


@bp.get("/api/equipe/pedidos")
def lista():
    con = pedidos()
    itens = [dict(r) for r in con.execute("SELECT * FROM pedidos ORDER BY (situacao = 'concluído'), id DESC LIMIT 500")]
    con.close()
    for p in itens:                  # contato da empresa procurada, para a equipe intermediar
        alvo = linhas("""SELECT razao_social, municipio, uf, telefone1, email, contato_omitido
                         FROM empresas WHERE cnpj = ?""", (p["alvo_cnpj"],)) if p["alvo_cnpj"] else []
        p["alvo"] = alvo[0] if alvo else None
    return jsonify(itens)


@bp.post("/api/equipe/pedidos/<int:pid>")
def mudar(pid):
    situacao = (request.get_json(silent=True) or {}).get("situacao")
    if situacao not in SITUACOES:
        return jsonify({"erro": "situação inválida"}), 400
    con = pedidos()
    with con:
        n = con.execute("UPDATE pedidos SET situacao = ? WHERE id = ?", (situacao, pid)).rowcount
    con.close()
    return jsonify({"ok": bool(n)}), 200 if n else 404


@bp.delete("/api/equipe/pedidos/<int:pid>")
def apagar(pid):
    con = pedidos()
    with con:
        n = con.execute("DELETE FROM pedidos WHERE id = ?", (pid,)).rowcount
    con.close()
    return jsonify({"ok": bool(n)}), 200 if n else 404
