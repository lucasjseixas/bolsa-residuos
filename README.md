# Bolsa de Resíduos Industriais

**O resíduo de uma indústria pode ser a matéria-prima de outra.** A Bolsa liga quem gera, quem
usa e quem transporta resíduo industrial no Paraná, a partir de dados públicos.

![Página inicial da Bolsa, com a pergunta "O que você precisa?" e três opções: tenho, compro ou transporto resíduo](docs/imagens/inicio.jpg)

> **Situação:** protótipo (MVP), ainda não publicado.

## O que dá para fazer

| Eu… | A Bolsa mostra |
|---|---|
| **tenho resíduo** | quem compra, quem poderia usar e quem transporta |
| **compro resíduo** | quem gera o material e quem transporta |
| **transporto resíduo** | quem gera e quem recebe a até 100 km |

Encontrou uma empresa? Clique em **Tenho interesse** e a equipe faz a ponte.

## Os números

| 7.202 | 499 | 655 | 383 |
|:---:|:---:|:---:|:---:|
| empresas do Paraná que geram resíduo | empresas que reaproveitam, no PR, SP, SC e MS | tipos de resíduo | municípios do Paraná |

![Mapa do Paraná em hexágonos, com as seis regiões coloridas pela quantidade de empresas geradoras](docs/imagens/mapa.jpg)

## Como funciona

```mermaid
flowchart LR
    I["Ibama<br>quem gera, recebe e transporta"] --> B[("Banco<br>SQLite")]
    R["Receita Federal<br>cadastro das empresas"] --> B
    B --> C["Cruzamento<br>por material e distância"]
    C --> S["Site"]
```

- **Só dados públicos:** o que as empresas declararam ao Ibama e o cadastro da Receita Federal.
- **Contato protegido:** a página pública não mostra telefone nem e-mail, e só revela o nome da
  primeira empresa de cada lista. Pessoa física e MEI aparecem sem nome.
- **Sugestão não é garantia:** licença, preço e interesse precisam ser confirmados com a empresa.

## Rodar no seu computador

Precisa de Python 3.11 ou mais novo.

```bash
pip install -r requirements.txt
python -m app.servidor        # http://localhost:5000
```

O banco de dados **não vem no repositório**. Antes da primeira vez, gere o seu com o
[guia técnico](docs/GUIA_TECNICO.md#como-rodar-do-zero).

## Documentação

| Documento | Para quê |
|---|---|
| [Guia técnico](docs/GUIA_TECNICO.md) | gerar e atualizar os dados, organização do código, conceitos |
| [Banco de dados](docs/BANCO.md) | tabelas, colunas e diagrama |
| [Decisões](DECISOES.md) | o que foi decidido, quando e por quê, incluindo LGPD |
| [Fotos](docs/FOTOS.md) | como trocar as imagens do site |

## Feito com

Python, Flask, SQLite, Tailwind CSS e daisyUI. Fonte [Archivo](https://github.com/Omnibus-Type/Archivo)
(OFL) e ícones [Tabler](https://tabler.io/icons) (MIT).

**Dados:** [Ibama](https://dados.gov.br) (declarações de resíduos, RAPP),
[Receita Federal](https://arquivos.receitafederal.gov.br/index.php/s/gn672Ad4CF8N6TK) (CNPJ) e IBGE (mapa).
