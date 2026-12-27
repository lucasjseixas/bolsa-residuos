#!/bin/bash
# Baixa um arquivo grande da Receita em N partes paralelas (requisições Range)
# e junta no final. Útil para Estabelecimentos0.zip (~2,3 GB), que num único
# download leva mais de meia hora.
# Uso (na raiz do projeto): bash pipeline/baixar_em_partes.sh Estabelecimentos0.zip 16
# A edição e a pasta de destino vêm do config.py.
set -u
ARQ=$1; N=${2:-16}
URL="$(python -c 'import config; print(config.RECEITA_URL, end="")')$ARQ"
cd "$(python -c 'import config; print(config.BRUTOS_RECEITA.as_posix(), end="")')" || exit 1
AUTH='gn672Ad4CF8N6TK:'
T=$(curl -sS -I -u "$AUTH" "$URL" | tr -d '\r' | awk 'tolower($1)=="content-length:"{print $2}')
C=$(( (T + N - 1) / N ))
for i in $(seq 0 $((N-1))); do
  a=$((i*C)); b=$((a+C-1)); [ $b -ge $T ] && b=$((T-1))
  ( for t in 1 2 3 4 5 6; do
      curl -sS -f -m 3600 -u "$AUTH" -r $a-$b -o "$ARQ.p$i" "$URL" \
        && [ "$(stat -c %s "$ARQ.p$i")" -eq $((b-a+1)) ] && exit 0
      sleep 5
    done; echo "falhou parte $i" ) &
done
wait
for i in $(seq 0 $((N-1))); do cat "$ARQ.p$i"; done > "$ARQ.tmp" && rm -f "$ARQ".p*
[ "$(stat -c %s "$ARQ.tmp")" -eq "$T" ] && mv "$ARQ.tmp" "$ARQ" && echo "ok $ARQ $T bytes"
