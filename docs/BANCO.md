# Banco de dados: esquema e relacionamentos

Banco SQLite gerado pelo pipeline em `dados/saida/bolsa_residuos.sqlite`.
O app (`app/servidor.py`) só **lê** este banco; quem escreve são os passos
4 (recria tudo), 5 (`casamentos` e `familias`), 10 (`potenciais` e `distancias`) e 11 (`transporte_*`).

Números de 26/12/2026: Ibama RAPP desde 2012, Receita edição 2026-12,
recorte PR (ofertas) + PR, SP, SC e MS (compradores). As regras de negócio
por trás de cada coluna estão em [DECISOES.md](../DECISOES.md).

---

## 1. Visão em camadas

```mermaid
flowchart LR
  subgraph Fontes públicas
    I[Ibama RAPP<br/>5 CSVs]
    R[Receita CNPJ<br/>ZIPs mensais]
    G[Coordenadas IBGE<br/>municipios_coord.csv]
  end
  subgraph "Camada bruta (passo 4)"
    DE[declaracoes]
    DS[destinacoes]
    TR[transportadores<br/>transportes]
    AR[armazenadores]
    EM[empresas]
  end
  subgraph "Camada derivada (passos 4, 5 e 10)"
    RE[residuos]
    OF[ofertas]
    DM[demandas]
    CA[casamentos]
    PO[potenciais<br/>distancias]
  end
  I --> DE & DS & TR & AR
  R -->|passo 3 filtra| EM
  DE --> OF
  DS --> OF
  DS --> DM
  DE & DS --> RE
  OF & DM --> CA
  FA[familias.py] --> CA & PO
  EM & OF --> PO
  PO --> APP
  G -->|distância km| CA
  CA --> APP[App e planilhas<br/>passos 6, 7, 9]
  EM --> APP
```

- **Bruta:** uma linha por declaração ou cadastro, como veio da fonte
  (normalizada: CNPJ só dígitos, UF em sigla, quilos em toneladas).
- **Derivada:** agregações que o app e as planilhas usam. Podem ser
  reconstruídas a qualquer momento a partir da bruta.

## 2. Diagrama entidade-relacionamento

As chaves abaixo são **lógicas**: o SQLite é gravado pelo pandas, que não
declara `PRIMARY KEY` nem `FOREIGN KEY`. A unicidade e a integridade foram
verificadas (seção 5).

```mermaid
erDiagram
  RESIDUOS ||--o{ OFERTAS : "classifica"
  RESIDUOS ||--o{ DEMANDAS : "classifica"
  RESIDUOS ||--o{ DECLARACOES : "classifica"
  RESIDUOS ||--o{ DESTINACOES : "classifica"

  EMPRESAS ||--o{ OFERTAS : "gera (cnpj)"
  EMPRESAS ||--o{ DEMANDAS : "recebe (cnpj_destinador)"
  EMPRESAS ||--o| TRANSPORTADORES : "é elo"
  EMPRESAS ||--o| ARMAZENADORES : "é elo"
  TRANSPORTADORES ||--o{ TRANSPORTES : "atendeu"
  EMPRESAS ||--o{ POTENCIAIS : "poderia usar (CNAE)"
  FAMILIAS ||--o{ POTENCIAIS : "material"
  RESIDUOS ||--o| FAMILIAS : "pertence a"

  DECLARACOES }o--|| OFERTAS : "agregadas em"
  DESTINACOES }o--|| DEMANDAS : "agregadas em"
  DESTINACOES }o--o| OFERTAS : "define destino_atual"

  OFERTAS ||--o{ CASAMENTOS : "recebe sugestões"
  DEMANDAS ||--o{ CASAMENTOS : "é sugerida"

  RESIDUOS {
    text cod_residuo PK "6 dígitos, Lista Brasileira"
    text descricao
    int perigoso
    text capitulo
    int n_geradores
    real n_recuperadores
  }
  EMPRESAS {
    text cnpj PK "14 dígitos (estabelecimento)"
    text razao_social
    text tipo_pessoa "Pessoa jurídica, Empresário individual, MEI"
    int prospectar "0 = MEI"
    text porte "Micro, Pequeno, Demais"
    text cnae_principal
    text cnae_gerador
    text cnae_comprador
    text cnae_elo
    text cnae_operador
    text uf
    text municipio
    text telefone1 "já filtrado pela LGPD"
    text email "já filtrado pela LGPD"
    text contato_omitido
    int ativa
  }
  DECLARACOES {
    text cnpj FK
    text cod_residuo FK
    int ano
    real qtd
    text unidade
    real qtd_t
  }
  DESTINACOES {
    text cnpj_destinador FK
    text cnpj_gerador FK
    text cod_residuo FK
    int ano
    text operacao "R1..R12, D1..D14"
    int recupera
    real qtd_t
  }
  OFERTAS {
    text cnpj PK,FK
    text cod_residuo PK,FK
    int ano_ultimo
    real qtd_t_ano_ultimo
    text destino_atual "disposicao, recuperacao ou vazio"
    text destinador_atual
    int volume_suspeito
  }
  DEMANDAS {
    text cnpj_destinador PK,FK
    text cod_residuo PK,FK
    int recupera
    int intermediario "só R12/R13"
    text operacoes
    int n_geradores
    real qtd_t_recente
    int ano_ultimo
  }
  CASAMENTOS {
    text cnpj_gerador PK,FK
    text cod_residuo PK,FK
    text cnpj_destinador PK,FK
    int posicao "ordem padrão (km)"
    int posicao_admin
    int posicao_km
    int proximidade "3 município, 2 UF, 1 fora"
    real distancia_km
    int ja_atende
    int equivalente "1 = outro código da mesma família"
    text cod_comprador FK "código que o comprador recebe"
  }
  FAMILIAS {
    text cod_residuo PK,FK
    text familia
    text nome
  }
  POTENCIAIS {
    text cnpj PK,FK
    text familia PK
    text classe "CNAE que indica o uso"
    int pela_principal
    int evid_n "recuperadores do ramo que já recebem"
    int evid_total
    int n_geradores "até 100 km"
  }
  TRANSPORTES {
    text cnpj_transportador PK,FK
    text cnpj_cliente PK,FK
    int ano_ultimo
  }
  TRANSPORTADORES {
    text cnpj PK,FK
    int n_clientes
    int ano_ultimo
    int ativo_ibama
  }
  ARMAZENADORES {
    text cnpj PK,FK
    int n_residuos
    int ano_ultimo
  }
```

**Como ler o coração do modelo.** A tabela `casamentos` é uma associação
N:N entre `ofertas` e `demandas`, ligando a oferta pelo
`cod_residuo` e a demanda pelo **`cod_comprador`**. Os dois são iguais no código
exato e diferentes no material equivalente (D17). Um gerador × resíduo recebe até
5 compradores exatos e 3 equivalentes em cada ordem, e um
comprador × resíduo pode ser sugerido a muitos geradores. Tudo o que o app
mostra como "oportunidade" é uma linha de `casamentos` com a oferta e a
demanda de cada lado.

## 3. Dicionário das tabelas

### Camada bruta

| Tabela | Linhas | Grão (uma linha por) | Origem | Para que serve |
|---|---:|---|---|---|
| `declaracoes` | 2.811.397 | gerador × resíduo × ano (× linha declarada) | Ibama, `residuoSolidosGerador` | Histórico de geração; base das `ofertas` |
| `destinacoes` | 170.400 | destinador × gerador × resíduo × ano × operação | Ibama, `residuoSolidosDestinador` | Quem recebeu o quê, de quem e como tratou; base das `demandas`, do `destino_atual` e do `ja_atende` |
| `transportadores` | 2.688 | CNPJ | Ibama, `residuoSolidosTransportador` | Elos de logística (D13) |
| `transportes` | 59.282 | transportador × cliente | Ibama, `residuoSolidosTransportador` | Quem cada transportadora já atendeu (D19); o Ibama não diz o resíduo |
| `armazenadores` | 1.419 | CNPJ | Ibama, `residuoSolidosArmazenador` | Elos de armazenagem (D13) |
| `empresas` | 1.236.507 | estabelecimento (CNPJ 14 dígitos) | Receita (passo 3 filtra) | Cadastro, porte, tipo de pessoa, funções por CNAE e contatos já filtrados pela LGPD |

`empresas` não é o Brasil inteiro: guarda os estabelecimentos **ativos** das
UFs do recorte com alguma função por CNAE, mais **todo CNPJ citado pelo
Ibama** (de qualquer UF, ativo ou não). Por isso toda oferta, demanda e
transportador encontra sua empresa.

### Camada derivada

| Tabela | Linhas | Chave lógica | Construída por | Regra |
|---|---:|---|---|---|
| `residuos` | 865 | `cod_residuo` | passo 4 | Catálogo: descrição mais frequente, perigoso, contagens |
| `ofertas` | 835.099 | `cnpj` + `cod_residuo` | passo 4, de `declaracoes` + `destinacoes` | Último ano declarado, volume, média de 3 anos, destino atual, volume suspeito |
| `demandas` | 32.009 | `cnpj_destinador` + `cod_residuo` | passo 4, de `destinacoes` | Se recupera (operação R), se é intermediário, operações, geradores atendidos |
| `casamentos` | 361.371 | `cnpj_gerador` + `cod_residuo` + `cnpj_destinador` | passo 5 | Ofertas do recorte × recuperadores ativos do mesmo código ou de código equivalente (D17), sem empresas baixadas na Receita, ordenados por km e por proximidade (D8, D9, D16) |

| `familias` | 105 | `cod_residuo` | passo 5, de `pipeline/familias.py` | Códigos que são o mesmo material (D17) |
| `potenciais` | 43.476 | `cnpj` + `familia` | passo 10 | Indústrias que poderiam usar o material, pelo CNAE; hipótese (D18) |
| `distancias` | 24.267 | município da indústria × município do gerador | passo 10 | Pares a até 100 km |
| `transporte_sugestoes` | 43.190 | `cnpj_gerador` + `perigoso` + `posicao` | passo 11 | Até 3 transportadoras por gerador, com lista própria para resíduo perigoso (D21) |
| `transporte_perfil` | 2.430 | `cnpj` | passo 11 | Uma linha por transportadora: nome, local, se declara transporte, se tem CNAE de perigosos e se também recupera |
| `transporte_alcance` | 7.472 | `cnpj` + `uf` + `municipio` | passo 11 | Municípios de recuperadores a até 50 km da base ou de um cliente |
| `atendimentos` | 46.517 | `cnpj_transportador` + `cnpj_cliente` | passo 11 | Com quem cada transportadora trabalha: `declarado` = 1 (transporte declarado) ou 0 (provável, D25) |
| `atendimento_residuos` | 47.342 | `cnpj_transportador` + `cnpj_cliente` + `cod_residuo` | passo 11 | Quais resíduos cada coletora declarou receber de cada gerador |
| `transporte_lugares` | 19.353 | `cnpj` + `uf` + `chave` | passo 11 | Quantos clientes cada transportadora tem por município (busca pública) |
| `municipios` | 5.571 | `uf` + `chave` | passo 11 | Nome com acento e coordenadas |
| `transporte_destinos` | 1.353 | `cnpj_transportador` + `cnpj_destinador` | passo 11 | Para quem cada transportadora já mandou material |

### Colunas que carregam decisões

| Coluna | Significado | Decisão |
|---|---|---|
| `ofertas.destino_atual` | Último tratamento do resíduo daquele gerador: `disposicao` (aterro, incineração), `recuperacao` ou vazio (destinador não informou o CNPJ do gerador; ~77% no PR) | — |
| `ofertas.volume_suspeito` | Mais de 10 mil t **e** mais de 100× a mediana do resíduo; o volume não é exibido | — |
| `ofertas.qtd_t_ano_ultimo` | Vazio quando o resíduo foi declarado só em litros ou unidades | — |
| `demandas.intermediario` | Só faz R12/R13: repassa, não recupera | D9 |
| `casamentos.posicao` | Cópia de `posicao_km` ou `posicao_admin`, conforme `config.RANKING_PADRAO` | D8 |
| `casamentos.equivalente`, `cod_comprador` | O comprador recebe outro código da mesma família | D17 |
| `empresas.tipo_pessoa`, `prospectar` | MEI pelo Simples; empresário individual pela natureza 2135 | D3, D4 |
| `empresas.telefone1`, `email`, `contato_omitido` | Contatos já filtrados; o motivo fica registrado | D2, D7 |
| `empresas.cnae_*` | Funções estimadas pelo CNAE (camada potencial) | D6, D10, D12, D13 |

## 4. Fora do banco, mas parte do modelo

`dados/app/pedidos.sqlite` guarda os pedidos "Tenho interesse" e é o **único** arquivo que
o pipeline não consegue refazer: **precisa de backup**. Tem dados pessoais. Fica
separado porque o passo 4 recria o banco principal do zero.

| Arquivo | Usado por | Conteúdo |
|---|---|---|
| `dados/brutos/municipios_coord.csv` | passo 5 (`pipeline/geo.py`) | Latitude e longitude da sede de cada município, para `distancia_km` |
| `dados/intermediarios/contagem_cnae.csv` | passo 9 (aba Calibração) | Todos os estabelecimentos ativos por UF e classe CNAE: o denominador da taxa de declaração ao Ibama |
| `dados/intermediarios/simples.csv` | passo 4 | Opção pelo MEI, por raiz de CNPJ |

## 5. Integridade verificada (26/12/2026)

| Verificação | Resultado |
|---|---|
| Chaves lógicas únicas em `ofertas`, `demandas`, `casamentos`, `empresas`, `transportadores`, `armazenadores` | sem repetição |
| `casamentos` → `ofertas` e → `demandas` | 0 órfãos |
| `ofertas.cod_residuo` → `residuos` | 0 órfãos |
| CNPJs de `ofertas` (131.983), `demandas` (3.098) e `transportadores` (2.688) em `empresas` | 100% encontrados |
| `destinacoes` com CNPJ do gerador válido (14 dígitos) | 170.285 de 170.400 |

## 6. Índices

| Índice | Atende |
|---|---|
| `ix_of_cnpj (cnpj, cod_residuo)` | detalhe da oferta; junção casamentos → ofertas |
| `ix_of_res (cod_residuo, uf)` | filtros por resíduo e estado |
| `ix_dem_cnpj (cnpj_destinador)`, `ix_dem_res (cod_residuo, uf)` | detalhe do comprador; filtros |
| `ix_cas (cnpj_gerador, cod_residuo)`, `ix_cas_dest (cnpj_destinador)` | sugestões de uma oferta; sugestões recebidas por um comprador |
| `ix_emp (cnpj)`, `ix_emp_uf (uf, cnae_principal)` | contatos e porte; filtro de porte (via `EXISTS`) |
| `ix_decl`, `ix_dest_ger`, `ix_tr_uf`, `ix_res` | consultas de apoio |

O passo 5 roda `ANALYZE` no final, para o SQLite escolher esses índices.

## 7. Limitações conhecidas do esquema

- **Sem restrições declaradas.** PK e FK são lógicas; a integridade depende
  do pipeline. Se o banco passar a receber escrita de usuários (anúncios,
  status de negociação), vale migrar para Postgres com chaves declaradas e
  guardar esses dados **fora** das tabelas que o passo 4 recria do zero.
- **Desnormalizações de propósito:** `razao_social`, `uf` e `municipio`
  aparecem em várias tabelas (como o Ibama declarou), e
  `casamentos.dest_qtd_t_recente` repete `demandas.qtd_t_recente`.
- **`municipio` é texto**, não código IBGE. As junções geográficas usam
  UF + nome normalizado (`pipeline/geo.py`).
- **`residuos.n_recuperadores`** é gravado como REAL por causa do
  preenchimento de vazios; o valor é inteiro.
