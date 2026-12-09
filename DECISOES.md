# Decisões do projeto

Registro das decisões que mudam o que o pipeline faz. Cada uma diz **o que**
foi decidido, **por quê** e **onde está no código**. Ao mudar uma decisão,
edite a entrada (com a nova data) em vez de apagá-la.

---

## D1. Ibama define quem é gerador ou recuperador; o CNAE só estima
**Data:** 11/11/2026

- **Nível A (confirmado):** declarou resíduo ao Ibama desde `ANO_CORTE`, como
  gerador ou destinador, **e** está ativo na Receita. É a lista prioritária e
  a base legal mais forte, porque a própria empresa declarou publicamente que
  gera ou trata aquele resíduo.
- **Nível B (potencial):** não declarou ao Ibama, mas o CNAE (principal ou
  secundário) indica uma função. Serve para medir o mercado e para prospecção
  secundária.

**Por quê:** em Campos Gerais, a classificação só por CNAE marcava 11.157
"vendedores", mas só 314 aparecem no Ibama. Ao mesmo tempo, 318 geradores reais
do Ibama ficavam de fora porque o CNAE deles não estava na lista. Exigir a
interseção Receita × CNAE × Ibama jogaria fora metade da evidência real, por
isso no nível A o CNAE **descreve, não filtra**.

**Código:** `pipeline/p09_prospeccao_regional.py` (níveis) e `config.funcoes_cnae`.

## D2. LGPD: filtrar contatos, manter o cruzamento
**Data:** 11/11/2026

O CNPJ e as declarações continuam em todos os cruzamentos e casamentos. Só
os **contatos** são filtrados, já no passo 4, para que nenhuma saída (app,
planilhas, demo) os exponha:

| Tipo de pessoa | Na prospecção? | Telefone e e-mail |
|---|---|---|
| Pessoa jurídica | Sim | Mantidos, depois da limpeza |
| **Empresário individual (não MEI)** | **Sim** | **Removidos** |
| MEI | Não | Removidos |

Limpeza aplicada a todos:
- valores de preenchimento (cinco ou mais algarismos iguais seguidos, como
  `99999-9999`; e-mails como `xxx@xxx.com.br`);
- telefone ou e-mail repetido em `CONTATO_COMPARTILHADO_MIN` (5) ou mais
  empresas diferentes, que costuma ser de contador ou escritório.

A coluna `contato_omitido` registra o motivo. Os links de WhatsApp foram
abandonados: incentivam disparo em massa.

**Código:** `config.py` (bloco LGPD) e `limpar_contatos` em `pipeline/p04_montar_banco.py`.

## D3. Empresário individual que não é MEI entra na prospecção, sem contato pessoal
**Data:** 11/11/2026. **Decisão do Lucas.**

O empresário individual (natureza jurídica 2135) que **não** optou pelo MEI
**entra** na lista de prospecção, níveis A e B, mas **sem telefone e
e-mail**: os contatos dele são dados da pessoa física. A abordagem deve usar
um canal institucional obtido caso a caso, como site ou telefone publicado
pela própria empresa. A decisão também aparece na aba "Notas" da planilha
do passo 9.

**Código:** `tipo_pessoa` e `prospectar` em `montar_empresas` (`p04`).

## D4. MEI fica fora da prospecção
**Data:** 11/11/2026

É MEI quem tem `opcao_mei = "S"` no arquivo **Simples** da Receita. A
natureza jurídica 2135 sozinha não basta, porque mistura MEI e empresário
individual comum. O MEI continua no banco e no cruzamento com o Ibama, e é
contado no Resumo, mas não entra na lista de prospecção e não tem contato.

**Código:** `Simples.zip` em `config.RECEITA_ARQUIVOS`, `simples.csv` no
`p03` e `tipo_pessoa` no `p04`.

## D5. Recorte inicial: Paraná
**Data:** 11/11/2026

- **Ofertas:** só do PR (`UFS_OFERTA`).
- **Recuperadores e Receita:** PR e vizinhos, SP, SC e MS
  (`UFS_RECUPERADOR`). Parte do PR fica mais perto de recuperadores de outro
  estado do que dos do próprio PR.
- **Região piloto da planilha:** Campos Gerais, 22 municípios
  (`REGIAO_MUNICIPIOS`).

Os arquivos do Ibama e da Receita continuam nacionais (é assim que são
publicados). O recorte vale no filtro da Receita (`p03`), nos casamentos
(`p05`) e na planilha (`p09`).

## D6. Funções por CNAE estruturadas no config e a calibrar
**Data:** 11/11/2026

O filtro antigo (`CNAE_INDUSTRIA`, divisões 05 a 33 + 38 e 39) virou três listas
com motivo: `CNAE_GERADOR_DIVISOES`, `CNAE_COMPRADOR` e `CNAE_OPERADOR`. Elas
valem para a CNAE principal **e** para as secundárias.

Mudanças em relação às planilhas antigas: recicladoras e comércio de sucata
deixaram de contar como "vendedor", o que inflava a coluna "2 ou mais
funções".

A primeira calibração (11/11/2026) levou às decisões D10 e D11.

## D7. E-mail de webmail de pessoa jurídica é mantido, por enquanto
**Data:** 11/11/2026. **Decisão do Lucas.**

E-mails de webmail (gmail, hotmail, yahoo, outlook etc.) cadastrados por
**pessoa jurídica** continuam na planilha, desde que passem pela limpeza da
D2. É uma decisão provisória: esse e-mail pode ser de uma pessoa física
(sócio, funcionário), o que o torna dado pessoal. Rever antes de qualquer
uso em escala ou de abrir a base para clientes. Hoje nenhum código trata o
webmail de forma diferente; para removê-lo, basta acrescentar a regra em
`limpar_contatos` (`p04`).

## D8. Casamentos com duas ordens: administrativa e por km
**Data:** 11/11/2026. **Decisão do Lucas:** manter as duas versões.

Os recuperadores candidatos de cada oferta são ordenados de duas formas, e
as duas ficam na tabela `casamentos`:

- **`posicao_admin`** (a original): mesmo município, depois mesmo estado,
  depois outro estado.
- **`posicao_km`**: faixa de distância em linha reta entre as sedes dos
  municípios (até 50, 150, 300 km, acima; `FAIXAS_KM`). Dentro da faixa,
  quem atende mais geradores.

A coluna `posicao`, usada pelo app e pelas planilhas, repete a ordem de
`config.RANKING_PADRAO`, hoje **`"km"`**. Para voltar à original, troque
para `"admin"` e rode o passo 5 de novo.

**Por quê:** com ofertas do PR, a 1ª sugestão da ordem administrativa fica,
na mediana, a 178 km do gerador, e 37% ficam a mais de 300 km. Na ordem por
km, a mediana cai para 57 km e só 15% passam de 300 km. A 1ª sugestão muda
em 54% das ofertas.

**Limites:** é distância em linha reta (a rodoviária costuma ser 20% a 40%
maior) entre as sedes dos municípios, não entre as empresas. As coordenadas
vêm do CSV público kelvins/municipios-brasileiros (`MUNICIPIOS_COORD_URL`);
duas grafias antigas do Ibama são corrigidas em `MUNICIPIO_APELIDOS`.

**Código:** `pipeline/geo.py` e `pipeline/p05_casamentos.py`.

## D9. Quem só faz R12/R13 fica nos casamentos, marcado como intermediário
**Data:** 11/11/2026. **Decisão do Lucas** (recomendação aceita).

O Ibama usa os códigos da Convenção de Basileia. R1 a R11 recuperam o
resíduo de fato. **R12 ("intercâmbio de resíduos")** recebe para repassar a
quem recupera: é um intermediário, quase uma bolsa de resíduos. **R13
("acumulação")** é a armazenagem antes da recuperação; não aparece nos dados.

O par destinador × resíduo cujas únicas operações R são R12/R13
(`config.OPERACOES_INTERMEDIARIO`) **continua** como recuperador nos
casamentos, mas com `demandas.intermediario = 1`. O app mostra a etiqueta
"intermediário"; as planilhas trazem a coluna "Intermediário (R12)" e, no
passo 9, a função "intermediário (R12)" separada de "recuperador".

**Por quê:** o impacto é pequeno (PR + vizinhos: 63 de 4.277 pares, 1,5%; 5
empresas só fazem R12; 614 ofertas têm um deles como 1ª sugestão), e os
intermediários são parceiros ou concorrentes da bolsa. Vale saber quem são,
não escondê-los.

**Ajuste (12/11/2026, decisão do Lucas): destino final primeiro.** Com a
ordem por km, intermediários próximos subiam: eram a 1ª sugestão de 2.083
ofertas (~5%). Agora, **dentro da mesma faixa de distância** (ou do mesmo
nível de proximidade), quem recupera de fato vem antes do intermediário. Um
intermediário a 20 km continua à frente de um comprador final a 400 km; só
cede para quem está a uma distância parecida. Na lista de compradores do
app, os intermediários vêm depois dos demais.

**Código:** `montar_demandas` (`p04`), ordenação em `ranquear` (`p05`), app, `p06`, `p07` e `p09`.

## D10. Gerador só pela CNAE principal, mais classes que declaram muito
**Data:** 11/11/2026. **Decisão do Lucas** (recomendação aceita).

- **Gerador** conta só pela **CNAE principal**. **Comprador e operador**
  continuam valendo pela principal ou pelas secundárias, porque recicladores
  costumam aparecer como atividade secundária.
- Entram como geradoras, pela principal, classes fora da indústria que
  declaram muito resíduo ao Ibama (`CNAE_GERADOR_CLASSES`): postos de
  combustível, distribuidoras de combustíveis, concessionárias, atacado de
  insumos agropecuários, de defensivos e fertilizantes, de animais vivos e de
  cereais, armazéns gerais e cultivo de eucalipto e pinus.

**Por quê:** na primeira execução, metade do nível B de Campos Gerais
(10.765 empresas) entrava só por uma CNAE **secundária** industrial:
construtoras, lojas, oficinas e restaurantes com uma "fabricação de pães"
secundária, por exemplo.

**Correção de método:** as taxas que justificaram as classes novas estavam
infladas (ex.: postos com 93%), porque o denominador só incluía os
estabelecimentos fora do filtro que aparecem no Ibama. O passo 3 agora conta
**todos** os ativos por classe (`contagem_cnae.csv`). Se alguma dessas
classes ficar abaixo de `TAXA_B1` com a contagem correta, ela cai
automaticamente no B2 (D11) e deve ser revista aqui.

**Revisão com a contagem corrigida (11/11/2026):** taxas reais no PR:
postos 48,5%, atacado de insumos agropecuários 13,2%, distribuidoras 11,5%,
animais vivos 8,9%, cereais 8,4%, defensivos e fertilizantes 4,9%, armazéns
4,2%, concessionárias 3,1%, eucalipto 1,4% (cai para B2). A classe 4511
mistura carros novos e usados, e as lojas de usados viraram o maior grupo do
B1 sem declarar ao Ibama; por isso a regra passou a usar só a subclasse
4511-1/01 (novos).

**Código:** `funcoes_cnae` e `CNAE_GERADOR_CLASSES` (`config.py`); contagem no `p03`.

## D11. Nível B dividido em B1 e B2 pela taxa de declaração ao Ibama
**Data:** 11/11/2026. **Decisão do Lucas** (recomendação aceita).

- **B1:** a classe da CNAE principal tem pelo menos `TAXA_B1` (2%) dos
  estabelecimentos ativos da UF da região declarando resíduo ao Ibama, **ou** a
  empresa tem função de comprador ou operador pelo CNAE.
- **B2:** o resto. Continua na lista, com prioridade menor.

**Por quê:** classes como confecção (0,1%), panificação (0,0%) e manutenção
de máquinas (0,1%) quase nunca declaram ao Ibama. Isso reflete mais a
**obrigação** de declarar (o RAPP só vale para atividades potencialmente
poluidoras do CTF) do que a geração de resíduo. Por isso elas não saem da
lista, só perdem prioridade.

**Código:** `calibracao` e o bloco do nível B em `pipeline/p09_prospeccao_regional.py`.

## D12. Classes geradoras pequenas com taxa alta; transporte fica de fora
**Data:** 11/11/2026. **Decisão do Lucas** (recomendação aceita).

Entram em `CNAE_GERADOR_CLASSES`, pela CNAE principal: atacado de GLP (4682,
16,3% declaram ao Ibama no PR), sementes certificadas (0141, 11,1%),
tratamento de água (3600, 10,5%, lodo de ETA), esgoto (3701 e 3702, 2% a 3%,
lodo de ETE, que vira adubo) e atacado de resinas (4684, 5,3%).

**Transporte de carga (4930) não entra como gerador:** com a contagem
correta, só 0,3% dos 85.653 estabelecimentos do PR declaram. Os 6,1%
mostrados antes estavam inflados pelo mesmo erro de denominador da D10. O
papel do transporte é de elo (D13), não de gerador.

## D13. Quatro funções; o casamento continua gerador -> comprador
**Data:** 11/11/2026. **Decisão do Lucas**, com a orientação de não
complicar as ligações entre classes.

| Função | Quem é | Fontes |
|---|---|---|
| Gerador | Gera o resíduo | Ibama (ofertas) + CNAE principal |
| Comprador | Usa o resíduo como insumo: o destino final | Ibama (R1 a R11) + `CNAE_COMPRADOR` |
| **Elo** | Liga os dois sem ser o destino: transporta, armazena, compra e revende | Ibama: transportadores, armazenadores, intermediários R12 + `CNAE_ELO` (comércio de sucata, 4687) |
| Operador | Coleta, trata, dá destinação final | `CNAE_OPERADOR` |

Regra de simplicidade: **o casamento continua sendo só gerador ->
comprador**, com a evidência do Ibama (passo 5). O elo é uma **etiqueta**
na planilha, para saber quem pode viabilizar o frete ou a revenda; não cria
ligações novas nem muda o ranking.

Mudanças que acompanham:
- O comércio de sucata (4687) saiu de "comprador" e virou "elo".
- A **reforma de pneus (2212)** entrou como compradora: usa pneu usado como
  insumo. As 16 recapadoras de Campos Gerais estavam só como "geradoras".
- Transportadores e armazenadores declarados ao Ibama na região entram no
  **nível A** como elos.

**Concretude:** a planilha do passo 9 ganhou a aba **Oportunidades**: cada
resíduo dos geradores da região com os 3 compradores sugeridos, a distância
em km e os contatos liberados, começando pelos resíduos que hoje vão para
aterro ou incineração. Na aba Prospecção, cada gerador do nível A traz a
**melhor oportunidade** (resíduo, comprador e km), e cada comprador traz
quantos resíduos da região foram sugeridos a ele.

**Código:** `CNAE_ELO`, `funcoes_cnae` (`config.py`); `oportunidades` e
`ibama_regiao` em `pipeline/p09_prospeccao_regional.py`.

---

## D14. Tela principal: uma linha por resíduo ofertado (2026-11-12)

**O que:** cada linha da tabela é "quem tem o resíduo → quem pode comprar",
com só o melhor comprador. O melhor é o de menor posição entre os que passam
nos filtros do comprador (só novos, distância máxima, nome), para que um 2º
colocado perto não suma porque o 1º está longe. Os demais compradores (até 5)
aparecem ao clicar na linha; o contato, ao clicar no nome da empresa. Resíduo,
município e porte do gerador são menus no topo; o menu de resíduo tem busca,
agrupa pelos capítulos da Lista Brasileira e mostra quantas oportunidades há.
O download para Excel traz todos os compradores sugeridos (até 5 por resíduo).

**Por quê:** a versão anterior (filtros no cabeçalho das colunas, grupos
coloridos "gerador" e "comprador", gerador repetido em várias linhas) foi
avaliada por Lucas como confusa. Decisão de Lucas.

**Código:** `_oportunidades_where` (`um_por_residuo`), `/api/oportunidades/outros`
e `/api/oportunidades/residuos` em `app/servidor.py`; `app/static/index.html`.

---

## D15. Busca por recuperadores: o casamento lido pelo lado de quem recebe (2026-11-12)

**O que:** a tela principal ganhou o modo "Quem recupera". Cada linha é um
recuperador (de PR, SC, SP ou MS) com: como reaproveita, quantos tipos de
resíduo recebe, quantos geradores do PR poderiam abastecê-lo (e quantos estão
a até 100 km ou mandam para aterro), as toneladas declaradas por esses
geradores e o gerador mais próximo. Filtros: resíduo, estado e município do
recuperador, operação R (como reaproveita), porte, nome ou CNPJ, ocultar
intermediários, só geradores que mandam para aterro, só geradores novos,
distância máxima. Clicar na linha lista os geradores (até 300, aterro e mais
perto primeiro).

**Regra:** um gerador conta para o recuperador quando o recuperador está entre
os 5 compradores sugeridos para aquele resíduo (tabela `casamentos`). Não é
uma nova regra de casamento, só a mesma tabela agrupada pelo outro lado.
As toneladas são o total que esses geradores declaram, não o que iria para
aquele recuperador (o mesmo gerador conta para até 5 recuperadores).

**Por quê:** é a conversa com o lado que tende a pagar: "há N geradores no PR
com o material que você usa, X perto e mandando para aterro". Pedido de Lucas.
Com isso, a tela `/lista` só tem de exclusivo os transportadores e a demo
offline do passo 7.

**Código:** `_rec_where`, `/api/recuperadores`, `/api/recuperadores/<cnpj>/geradores`
e `/api/recuperadores/residuos` em `app/servidor.py` (resultado em cache por
combinação de filtros); modo `r` em `app/static/index.html`.

---

## D16. Empresas baixadas na Receita ficam fora dos casamentos (2026-11-15)

**O que:** o passo 5 deixa de fora, dos dois lados, toda empresa com
`empresas.ativa = 0` (baixada, suspensa, inapta ou nula na Receita). Empresas
que não estão na tabela `empresas` (banco montado sem a Receita) continuam.
A demo do passo 7 também passou a ignorar ofertas dessas empresas.

**Por quê:** a contagem do funil para a apresentação mostrou 1.400 resíduos
ofertados no PR de empresas baixadas, 1.370 deles com comprador sugerido na
tela, e 5 recuperadores baixados. Só a planilha do passo 9 já os tirava.
Pedido de Lucas.

**Efeito:** resíduos ofertados com comprador possível: 43.285 → 41.915 (de
42.883 ofertas de empresas ativas, 98%); sugestões 205.621 → 199.139;
recuperadores com sugestão 359 → 357; mediana da 1ª sugestão 57 → 59 km;
resíduos indo para aterro com comprador possível 3.056 → 2.915.

**Junto:** corrigido no passo 7 um erro antigo que travava a demo em estados
sem sugestões (filtro com lista vazia virava seleção de colunas).

**Código:** `inativas` em `pipeline/p05_casamentos.py`; `ativas` em
`pipeline/p07_exportar_demo.py`.

---

## Em aberto
- **Planilhas antigas** `Mercado_Bolsa_Residuos_*.xlsx`: feitas fora do
  pipeline, com links de WhatsApp e contatos pessoais. Substituídas pelo
  passo 9. O OneDrive deste PC está offline, então os arquivos não estão
  sincronizados, mas continuam numa pasta do OneDrive e subiriam se ele
  voltar a sincronizar. Remover ou arquivar fora do projeto.
