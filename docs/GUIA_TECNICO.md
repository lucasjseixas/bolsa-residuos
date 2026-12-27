# Guia técnico

Como gerar os dados, atualizar as fontes e mexer no código. A apresentação do projeto está
no [README](../README.md); as tabelas do banco, em [BANCO.md](BANCO.md).

## Como rodar do zero

Requisitos: Python 3.11 ou mais novo, `curl` e uns 15 GB livres em disco.

```bash
pip install -r requirements.txt

python -m pipeline.p01_baixar_ibama      # confere os CSVs do Ibama (ver aviso abaixo)
python -m pipeline.p02_baixar_receita    # ~6,5 GB, de 20 min a 1 h
python -m pipeline.p03_filtrar_receita   # ~15 min, lê os ZIPs sem extrair
python -m pipeline.p04_montar_banco      # ~1 min, gera o SQLite
python -m pipeline.p05_casamentos        # ~20 s, sugere os casamentos
python -m pipeline.p10_demanda_potencial # ~10 s, indústrias que poderiam usar (CNAE)
python -m pipeline.p11_transporte        # ~5 s, sugere transportadoras por gerador
python -m pipeline.p06_exportar          # planilha Excel de resumo
python -m pipeline.p07_exportar_demo     # (opcional) demo sem servidor
python -m pipeline.p08_banco_leve        # (opcional) cópia leve do banco, ~94 MB zipada
python -m pipeline.p09_prospeccao_regional  # planilha de prospecção da região piloto

python -m app.servidor                   # http://localhost:5000
```

| Endereço | Quem acessa | O que tem |
|---|---|---|
| `/` | qualquer pessoa | Tenho, compro ou transporto resíduo; "Tenho interesse". Sem contatos |
| `/equipe` | com senha | Pedidos recebidos |
| `/listas` | com senha | As quatro listas completas, com contatos e Excel |

A senha é criada na primeira execução, em `dados/app/senha_equipe.txt` (ou defina a
variável `BOLSA_SENHA`). **Antes de publicar na internet:** use um servidor de produção
(ex.: waitress) com HTTPS e `BOLSA_HTTPS=1`, faça backup de `dados/app/` e nunca ligue
`BOLSA_DEBUG`.

**Ibama fora do ar para download direto (desde 12/2026).** O portal antigo
responde 403 e manda para o dados.gov.br, que não tem link fixo sem cadastro.
**Não apague `dados/brutos/ibama/`**: para uma edição nova, baixe os CSVs à mão
e siga as instruções no começo de `pipeline/p01_baixar_ibama.py`.

**Atualizar a Receita:** troque `RECEITA_EDICAO` no `config.py` e rode os
passos 2, 3, 4, 5, 10, 11 e as planilhas. Cada edição fica na sua pasta. Feche o app
antes do passo 4, que troca o banco no final.

Se o download do maior arquivo da Receita (Estabelecimentos0.zip, 2,3 GB)
estiver lento, use `bash pipeline/baixar_em_partes.sh Estabelecimentos0.zip 16`
na raiz do projeto.

Sem a Receita (passos 2 e 3), o banco e o app funcionam, só que sem
telefones, e-mails e CNAE das empresas.

**Recorte atual: Paraná** (ofertas do PR; recuperadores do PR, SP, SC e MS),
com Campos Gerais como região piloto. As regras de LGPD, MEI e empresário
individual estão em [DECISOES.md](../DECISOES.md); leia antes de mudar filtros.
Se mudar o recorte ou as CNAEs no `config.py`, rode de novo a partir do passo 3
com `python -m pipeline.p03_filtrar_receita --refazer`.

## Mudar o visual

As telas usam Tailwind + daisyUI, em claro e escuro. A página pública tem identidade
própria (bloco `.vitrine` do CSS); as da equipe usam os temas padrão do daisyUI.
O CSS pronto está em `app/static/app.css`, então **rodar o app não exige Node**. Só quem muda o visual precisa dele:

```bash
npm install
npm run css          # ou: npm run css:watch
```

Rode de novo sempre que usar uma classe nova no HTML. Para experimentar
outro tema, veja o comentário no topo de `frontend/app.css`.

## Organização

```
config.py                 caminhos, fontes, recorte (UFs, região), funções por CNAE, regras de LGPD
DECISOES.md               decisões de método e de LGPD, com data e motivo
docs/BANCO.md             esquema do banco, diagrama ER e dicionário das tabelas
pipeline/
  p01_baixar_ibama.py     baixa os 5 conjuntos de resíduos do Ibama (RAPP)
  p02_baixar_receita.py   baixa o CNPJ da Receita (3 downloads paralelos, com retomada)
  p03_filtrar_receita.py  mantém indústrias ativas + CNPJs citados pelo Ibama
  p04_montar_banco.py     normaliza e grava o SQLite
  familias.py             códigos de resíduo que são o mesmo material (D17)
  p05_casamentos.py       sugere recuperadores para cada oferta
  p06_exportar.py         planilha de resumo para o comercial
  p07_exportar_demo.py    versão estática do app (JSON por estado)
  p08_banco_leve.py       cópia leve do banco para compartilhar
  p09_prospeccao_regional.py  planilha da região piloto: níveis A/B, contatos pela LGPD
  p10_demanda_potencial.py  indústrias que poderiam usar cada material, pelo CNAE (D18)
  p11_transporte.py       sugere transportadoras para cada gerador (D21)
  demo.html               molde da demo offline do passo 7
  baixar_em_partes.sh     baixa um arquivo grande da Receita em partes paralelas
app/
  publico.py              busca pública e "Tenho interesse"; nunca devolve contato
  equipe.py               senha, pedidos recebidos e a trava das rotas internas
  servidor.py             API das listas completas (só equipe) + entrega das telas
  banco.py                conexão com o banco (somente leitura)
  static/inicio.html      página pública (/)
  static/fontes/          fonte Archivo (OFL)
  static/fotos/           fotos da página pública (docs/FOTOS.md)
  static/icones.svg       ícones Tabler (MIT)
  mapa_pr.json            regiões do mapa (python -m pipeline.mapa_pr)
  static/equipe.html      pedidos recebidos (/equipe)
  static/comum.js         funções usadas pelas três telas
  static/listas.html      listas completas (/listas), com quatro modos ("Ver por"):
                          - Quem tem o resíduo: uma linha por resíduo ofertado
                            ("quem tem" → "quem pode comprar"); clique na linha
                            mostra os outros compradores
                          - Quem recupera (/listas#recuperadores): uma linha por
                            recuperador, com quantos geradores do PR o
                            abasteceriam; filtros de estado, município, como
                            reaproveita, porte, nome/CNPJ; clique mostra os geradores
                          - Quem poderia usar (/listas#potenciais): indústrias do ramo que
                            não declararam ao Ibama; é hipótese a confirmar
                          - Transportadoras (/listas#transportadoras): quem já atendeu
                            geradores do PR, por município e resíduo
                          Clique no nome abre o contato; download para Excel nos
                          quatro modos; usa Tabulator 6.3.1 via cdnjs (precisa de
                          internet no navegador)
  static/app.css          CSS gerado; não edite à mão
frontend/app.css          fonte do estilo (Tailwind + daisyUI)
package.json              só para gerar o CSS
dados/                    gerado pelo pipeline (fora do controle de versão)
```

## Conceitos usados no código

- **Oferta**: um gerador declarando um código de resíduo ao Ibama.
- **Demanda**: um destinador que recebe um código de resíduo. Se a operação é
  do tipo **R** (recuperação, reciclagem, coprocessamento), ele usa o resíduo
  como insumo; se é **D** (aterro, incineração), é só descarte.
- **Casamento**: oferta + recuperador do mesmo código de resíduo, ordenado por
  proximidade (município, estado, país) e pelo volume que o recuperador já recebe.
- **Família / material equivalente**: códigos diferentes do mesmo material
  (vidro = 150107, 191205, 200102...). Quem recebe outro código da família é
  sugerido depois dos compradores do código exato, com etiqueta.
- **Demanda potencial**: indústria cujo CNAE costuma usar o material, sem
  declaração ao Ibama. Nunca entra nos casamentos.
- **Destino atual = disposição**: o gerador hoje paga para descartar. É a
  melhor oportunidade comercial.
- **Nível A / B**: A = declarou ao Ibama e está ativo na Receita (confirmado);
  B = só o CNAE indica a função (potencial).
- **Volume suspeito**: declaração com erro provável de unidade; fica no banco
  mas o volume não é exibido nem usado no ranking.
