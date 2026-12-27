# Briefing: Bolsa de Resíduos Industriais

Documento de contexto para quem vai **escrever textos** sobre o projeto (tela
do aplicativo, apresentação, site, e-mail de abordagem). Traz o que o projeto
faz, de onde vêm os dados, as regras, os números atuais e o vocabulário.
Use só os fatos daqui; não invente números, clientes ou resultados.

Números de 15/11/2026 (após a D16, sem empresas baixadas), recorte Paraná. Mudam a cada atualização dos dados.

---

## 1. O que é, em uma frase

Uma ferramenta que mostra, para cada resíduo que uma indústria do Paraná gera,
**quem já usa esse mesmo resíduo como matéria-prima** e a que distância está,
usando só dados públicos do Ibama e da Receita Federal.

## 2. O problema

- Muitas indústrias **pagam** para mandar resíduo a aterro ou incineração.
- Outras empresas **compram** esse mesmo material para reciclar, reaproveitar
  ou gerar energia.
- As duas pontas raramente se conhecem. A informação para ligá-las já é
  pública, mas está espalhada em bases enormes e difíceis de ler.

## 3. Quem ganha

| Quem | Ganho |
|---|---|
| **Gerador** (indústria que produz o resíduo) | Deixa de pagar pelo descarte: pode vender, ceder de graça ou pagar menos do que pagaria ao aterro |
| **Recuperador** (quem usa o resíduo como insumo) | Matéria-prima mais barata e, muitas vezes, mais perto |
| **Meio ambiente** | Menos resíduo em aterro |

Quem perde volume é o aterro ou incinerador, que não é público-alvo.

## 4. Vocabulário (use estes termos)

- **Gerador:** empresa que declara ao Ibama gerar um resíduo.
- **Resíduo ofertado:** um par gerador + tipo de resíduo. Uma empresa pode ter vários.
- **Recuperador:** empresa que declara ao Ibama **receber** aquele resíduo com
  uma operação de recuperação (códigos **R1 a R11** da Convenção de Basileia:
  reciclagem, reaproveitamento, energia).
- **Intermediário:** quem só faz R12/R13, ou seja, recebe para repassar ou acumula. Aparece
  nas sugestões, mas depois de quem usa o resíduo de fato.
- **Disposição (operações D):** aterro, incineração sem aproveitamento. É
  serviço de descarte: **cobra** do gerador, não compra resíduo. Por isso
  nunca é sugerido como comprador.
- **Comprador possível / sugestão:** recuperador que poderia receber o resíduo.
  **Não significa que já exista negócio.** Evite "tem comprador" sozinho; diga
  "tem comprador possível" ou "tem quem possa comprar".
- **Já negociam:** o Ibama mostra que aquele gerador já manda o resíduo para
  aquele recuperador.
- **Código do resíduo:** código da Lista Brasileira de Resíduos Sólidos
  (ex.: 150101, embalagens de papel e papelão). É o que liga gerador e recuperador.

## 5. De onde vêm os dados

| Fonte | O que traz |
|---|---|
| **Ibama, RAPP** (Relatório Anual de Atividades Potencialmente Poluidoras) | Quem gera cada resíduo e quanto; quem recebe; como trata |
| **Receita Federal, CNPJ** (edição 2026-12) | Se a empresa está ativa, atividade (CNAE), porte, endereço, telefone, e-mail; se é MEI |

As duas se ligam pelo **CNPJ**. 100% dos CNPJs do Ibama no recorte foram
encontrados na Receita.

## 6. Como o cruzamento funciona (5 etapas)

1. **Baixar** os arquivos abertos (cerca de 7 GB).
2. **Filtrar** o que interessa (ver seção 7).
3. **Montar** um banco único, com os contatos já tratados pela LGPD.
4. **Casar**: para cada resíduo ofertado, até 5 compradores possíveis.
5. **Mostrar** numa tela com filtros e download para Excel.

Tudo é automático: quando o Ibama ou a Receita publicam dados novos, a base é refeita.

### As 4 regras do casamento
1. **Mesmo resíduo:** o recuperador declarou ao Ibama receber o mesmo código.
   Não é palpite pela atividade da empresa.
2. **Usa como insumo:** só operações R1 a R11. Aterro e incineração ficam de fora.
3. **Mais perto primeiro:** ordem por faixa de distância (até 50, 150, 300 km
   e acima); dentro da faixa, quem já atende mais geradores.
4. **Até 5 sugestões por resíduo**, com intermediários depois de quem usa de fato
   (a não ser que o intermediário esteja muito mais perto).

## 7. O que foi filtrado, e por quê

| O que saiu | Por quê |
|---|---|
| Geradores fora do Paraná | Primeira fase focada no PR |
| Empresas baixadas, suspensas ou inaptas na Receita (gerador ou recuperador) | Empresa fechada não negocia |
| Declarações anteriores a 2021 | Podem ser de empresa fechada ou situação antiga |
| Aterros e incineradores como comprador | Cobram para receber, não pagam pelo resíduo. **Os geradores que mandam para aterro continuam: são a melhor oportunidade** |
| Recuperadores fora de PR, SC, SP e MS | Frete longo inviabiliza |
| Volume com erro provável de unidade (251 casos) | O resíduo fica, mas o volume não é mostrado nem usado para ordenar |

Nada é apagado do banco; os filtros decidem o que aparece.

## 8. Privacidade (LGPD) — regra obrigatória para qualquer texto

O CNPJ e as declarações ao Ibama são públicos e entram em todo o cruzamento.
**O que é filtrado é o contato:**

| Tipo de empresa | Aparece na prospecção? | Telefone e e-mail |
|---|---|---|
| Pessoa jurídica (492 mil) | Sim | Mostrados, depois de limpos |
| Empresário individual (121 mil) | Sim | **Não mostrados** (são dados da pessoa física) |
| MEI (607 mil) | Não | **Não mostrados** |

Limpeza: sai contato de contador ou escritório (o mesmo telefone ou e-mail em 5
ou mais empresas) e números de preenchimento como 99999-9999. Cerca de 95 mil
empresas tiveram algum contato removido. **Não há links de WhatsApp**, para não
incentivar disparo em massa.

Quando o contato não é mostrado, a tela diz: "Contato não exibido" e o motivo.
Textos nunca devem prometer contato de pessoa física ou sugerir envio em massa.

## 9. Números atuais (Paraná)

| Número | O que é |
|---|---|
| 2,8 milhões | declarações de geração no Ibama (Brasil, todos os anos) |
| 170 mil | registros de destinação no Ibama |
| 1,2 milhão | empresas da Receita no banco |
| 865 | tipos de resíduo na Lista Brasileira |
| **42.883** | resíduos ofertados no PR desde 2021, por **7.218 empresas** ativas na Receita |
| **41.915 (98%)** | têm pelo menos um comprador possível (de 7.172 empresas) |
| 968 (2%) | sem comprador possível: ninguém em PR/SC/SP/MS declara receber |
| **199.139** | sugestões no total (até 5 por resíduo) |
| 8.068 | dessas, já são negócio hoje (o resto são ligações novas) |
| **499** | recuperadores ativos em PR, SC, SP e MS (operação R, declarando desde 2021) |
| **357** | desses recebem alguma sugestão |
| **59 km** | distância mediana até o 1º comprador possível |
| 49% / 72% | dos 1º compradores estão a até 50 km / até 150 km |
| **2.915** | resíduos que hoje vão para aterro ou incineração **e** têm comprador possível |

Atenção ao usar o 2.915: só **13%** das ofertas informam o destino atual.
O número real tende a ser maior; não diga que é o total.

## 10. A tela (aplicativo)

Endereço local: `http://localhost:5000`. Uma tabela, com o seletor **"Ver por"**:

### Modo "Quem tem o resíduo"
- Cada linha: **quem tem o resíduo → quem pode comprar** (o melhor comprador
  possível que passa nos filtros), com quantidade por ano, destino atual
  ("Hoje vai para") e distância.
- Clique na linha: os outros compradores possíveis (até 5).
- Filtros: resíduo (menu com busca, agrupado por capítulo), município e porte
  do gerador, quantidade mínima por ano.

### Modo "Quem recupera" (`/#recuperadores`)
- Cada linha: um recuperador, como reaproveita, quantos tipos de resíduo recebe,
  **quantos geradores do PR poderiam abastecê-lo** (quantos a até 100 km e
  quantos mandam para aterro), toneladas declaradas por esses geradores e o
  gerador mais próximo.
- Clique na linha: a lista desses geradores (até 300; os que mandam para aterro e os mais perto vêm primeiro).
- Filtros: estado, município e porte do recuperador; como reaproveita (R1 a
  R13); nome ou CNPJ; ocultar intermediários.
- Cuidado: as toneladas **não** são o que iria para aquele recuperador. O mesmo
  gerador aparece para até 5 recuperadores; o número mede o mercado em volta dele.

### Nos dois modos
- "Só o que vai para aterro", "Só novos" (esconde quem já negocia entre si),
  distância máxima.
- Clique no nome da empresa: ficha com CNPJ e contato (quando permitido pela LGPD).
- Download para Excel.

## 11. Limites (diga com transparência)

- **Distância em linha reta** entre os centros das cidades, não entre as
  empresas. Pela estrada costuma ser 20% a 40% maior.
- **Destino atual** informado em só 13% das ofertas.
- **Quantidades declaradas** pelas empresas ao Ibama; não foram conferidas.
- **Sugestão, não negócio:** preço, qualidade do material e frete só se
  resolvem na conversa entre as empresas.
- O RAPP só é obrigatório para atividades potencialmente poluidoras; empresas
  fora dessa obrigação não aparecem como geradoras confirmadas.

## 12. Tom e cuidados para quem escrever

- Linguagem simples, para gestor de indústria, não para técnico de dados.
- Fale em economia e matéria-prima, não em "dados" e "algoritmo".
- Diga "comprador possível", nunca "comprador garantido" ou "já vende".
- Não prometa preço, receita ou economia em reais: a base não tem esses valores.
- Não exponha contato de pessoa física; não sugira disparo em massa.
- Cite as fontes (Ibama e Receita Federal) quando usar números.
