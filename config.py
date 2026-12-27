"""
Configuração central da Bolsa de Resíduos Industriais.

Todos os scripts do pipeline importam este arquivo. Para mudar onde os dados
ficam ou qual edição da Receita usar, altere SÓ aqui.

Estrutura de pastas criada automaticamente:

    dados/
      brutos/ibama/      CSVs baixados do portal de dados abertos do Ibama
      brutos/receita/<edição>/  ZIPs da Receita, uma pasta por edição mensal
      intermediarios/    CSVs filtrados (indústrias ativas + CNPJs do Ibama)
      saida/             banco SQLite final e planilha Excel de resumo
"""
import os
from pathlib import Path

# Pasta raiz dos dados. Pode ser trocada pela variável de ambiente BOLSA_DADOS
# (útil para guardar os dados em outro disco, porque a Receita ocupa ~7 GB).
RAIZ = Path(__file__).resolve().parent
DADOS = Path(os.environ.get("BOLSA_DADOS", RAIZ / "dados"))

BRUTOS_IBAMA = DADOS / "brutos" / "ibama"
INTERMEDIARIOS = DADOS / "intermediarios"
SAIDA = DADOS / "saida"
APP_DADOS = DADOS / "app"      # o que o app grava: pedidos de contato, senha da equipe. FAÇA BACKUP.

BANCO = SAIDA / "bolsa_residuos.sqlite"      # banco final usado pelo app
PLANILHA = SAIDA / "bolsa_residuos_resumo.xlsx"


# ---------------------------------------------------------------------------
# Ibama: Relatório Anual de Atividades Potencialmente Poluidoras (RAPP)
# Cada conjunto tem um CSV em UTF-8, separado por ponto e vírgula.
# Catálogo: https://dadosabertos.ibama.gov.br/dataset?q=residuos
# ---------------------------------------------------------------------------
IBAMA_URL = "https://dadosabertos.ibama.gov.br/dados/RAPP/{nome}/relatorio.csv"
# Fora do ar desde 12/2026 (403): os dados migraram para o portal abaixo, sem
# link direto. Ver as instruções no passo 1.
IBAMA_PORTAL_NOVO = ("https://dados.gov.br/dados/organizacoes/visualizar/instituto-brasileiro-"
                     "do-meio-ambiente-e-dos-recursos-naturais-renovaveis-ibama")
IBAMA_CONJUNTOS = {
    "gerador": "residuoSolidosGerador",          # quem gera cada resíduo (oferta)
    "destinador": "residuoSolidosDestinador",    # quem recebe e trata (demanda)
    "transportador": "residuoSolidosTransportador",
    "armazenador": "residuoSolidosArmazenador",
    "reciclados": "produtosReciclados",
}

# ---------------------------------------------------------------------------
# Receita Federal: dados abertos do CNPJ
# O endereço antigo (dadosabertos.rfb.gov.br) não responde mais. Os arquivos
# estão num compartilhamento público do Nextcloud da Receita, lido por WebDAV:
# usuário = token do compartilhamento, senha vazia.
# ---------------------------------------------------------------------------
RECEITA_TOKEN = "gn672Ad4CF8N6TK"
RECEITA_EDICAO = "2026-12"   # pasta mensal; troque para atualizar a base
# Uma pasta por edição: trocar a edição nunca reaproveita ZIPs da anterior.
BRUTOS_RECEITA = DADOS / "brutos" / "receita" / RECEITA_EDICAO
RECEITA_URL = (
    "https://arquivos.receitafederal.gov.br/public.php/webdav/"
    f"Dados/Cadastros/CNPJ/{RECEITA_EDICAO}/"
)
for pasta in (BRUTOS_IBAMA, BRUTOS_RECEITA, INTERMEDIARIOS, SAIDA, APP_DADOS):
    pasta.mkdir(parents=True, exist_ok=True)

RECEITA_ARQUIVOS = (
    ["Cnaes.zip", "Municipios.zip", "Simples.zip"]   # Simples: identifica MEI
    + [f"Estabelecimentos{i}.zip" for i in range(10)]
    + [f"Empresas{i}.zip" for i in range(10)]
)

# ---------------------------------------------------------------------------
# Recorte geográfico (decisões em DECISOES.md)
# Ofertas só do Paraná; recuperadores do PR e dos estados vizinhos, porque
# parte do PR fica mais perto de recuperadores de SP/SC/MS que da capital.
# ---------------------------------------------------------------------------
UFS_OFERTA = {"PR"}
UFS_RECUPERADOR = {"PR", "SP", "SC", "MS"}

# Região piloto para a planilha de prospecção (passo 9). Nomes como aparecem
# no Ibama e na Receita: maiúsculas, sem acento.
REGIAO_NOME = "Campos Gerais"
REGIAO_UF = "PR"
REGIAO_MUNICIPIOS = {
    "PONTA GROSSA", "CASTRO", "IRATI", "TELEMACO BORBA", "IMBITUVA", "PALMEIRA",
    "JAGUARIAIVA", "CARAMBEI", "ARAPOTI", "RESERVA", "PIRAI DO SUL", "TIBAGI",
    "ORTIGUEIRA", "SENGES", "IVAI", "IPIRANGA", "TEIXEIRA SOARES", "IMBAU",
    "PORTO AMAZONAS", "CURIUVA", "SAO JOAO DO TRIUNFO", "VENTANIA",
}

# Só ofertas e demandas declaradas a partir deste ano contam como "recentes".
ANO_CORTE = 2021

# ---------------------------------------------------------------------------
# Casamentos: duas classificações, guardadas lado a lado (DECISOES.md, D8)
#   "admin": mesmo município > mesmo estado > outro estado (a original)
#   "km":    faixa de distância em linha reta (FAIXAS_KM) entre as sedes dos
#            municípios; dentro da faixa, quem atende mais geradores
# RANKING_PADRAO decide qual vira a coluna "posicao" usada pelo app e pelas
# planilhas. As duas ficam no banco (posicao_admin e posicao_km).
# ---------------------------------------------------------------------------
RANKING_PADRAO = "km"
FAIXAS_KM = [50, 150, 300]          # até 50 km, até 150, até 300, acima
MUNICIPIOS_COORD_URL = ("https://raw.githubusercontent.com/kelvins/"
                        "municipios-brasileiros/main/csv/municipios.csv")
# Grafias do Ibama que diferem do IBGE (já normalizadas: maiúsculas, sem acento)
MUNICIPIO_APELIDOS = {"MOJI MIRIM": "MOGI MIRIM", "EMBU": "EMBU DAS ARTES"}

# Operações de "intermediário" (DECISOES.md, D9): R12 = intercâmbio de
# resíduos para repassar a R1-R11; R13 = acumulação antes de R1-R12. Quem só
# faz essas operações com um resíduo continua nos casamentos, marcado como
# intermediário (coluna demandas.intermediario).
OPERACOES_INTERMEDIARIO = {"R12", "R13"}

# ---------------------------------------------------------------------------
# Funções estimadas pelo CNAE (camada "potencial", nível B)
#
# O CNAE NÃO decide quem é gerador ou recuperador de fato: isso vem do Ibama
# (nível A). Aqui ele só estima o mercado potencial e descreve as empresas.
# Chave = classe CNAE (4 primeiros dígitos), valor = motivo. Vale tanto para a
# CNAE principal quanto para as secundárias.
#
# STATUS: lista inicial, ainda NÃO calibrada. A aba "Calibração CNAE" do passo
# 9 mostra, por classe, quantos estabelecimentos ativos declaram resíduo ao
# Ibama; use-a para tirar classes com taxa perto de zero e incluir as que
# faltam (ex.: agropecuária, divisões 01 a 03, ainda fora).
# ---------------------------------------------------------------------------
CNAE_GERADOR_DIVISOES = set(range(5, 34))   # extração (05-09) e transformação (10-33)

# Classes fora da indústria que declaram muito resíduo ao Ibama (D10). Contam
# como gerador só pela CNAE PRINCIPAL, como as divisões acima. A chave pode ser
# a classe (4 dígitos) ou a subclasse (7 dígitos), quando a classe mistura
# atividades diferentes.
CNAE_GERADOR_CLASSES = {
    "4731": "posto de combustível",
    "4681": "distribuidora de combustíveis",
    "4511101": "concessionária de veículos novos",   # 4511-1/02 (usados) não declara
    "4692": "atacado de insumos agropecuários",
    "4683": "atacado de defensivos e fertilizantes",
    "4623": "atacado de animais vivos",
    "4632": "atacado de cereais",
    "5211": "armazéns gerais",
    "0210": "cultivo de eucalipto e pinus",
    # D12: classes pequenas com taxa alta na calibração do PR
    "4682": "atacado de GLP",
    "0141": "produção de sementes certificadas",
    "3600": "tratamento de água (lodo de ETA)",
    "3701": "gestão de redes de esgoto (lodo de ETE)",
    "3702": "tratamento de esgoto (lodo de ETE)",
    "4684": "atacado de resinas e elastômeros",
}

# Nível B1 x B2 (D11): B1 = classe da CNAE principal em que pelo menos
# TAXA_B1 % dos estabelecimentos ativos da UF da região declaram resíduo ao
# Ibama, ou empresa com função de comprador/elo/operador pelo CNAE. B2 = o resto.
TAXA_B1 = 2.0

CNAE_COMPRADOR = {
    # recuperação de materiais e comércio de resíduos
    "3831": "recuperação de sucatas de alumínio",
    "3832": "recuperação de materiais plásticos",
    "3839": "recuperação de outros materiais",
    "2212": "reforma de pneus (usa pneu usado)",
    # indústrias que usam resíduo como insumo
    "2320": "cimento (coprocessamento)",
    "1710": "celulose", "1721": "papel", "1722": "cartolina e papel-cartão",
    "2411": "siderurgia (gusa)", "2412": "ferroligas", "2421": "semiacabados de aço",
    "2423": "laminados de aço", "2441": "alumínio", "2451": "fundição de ferro e aço",
    "2452": "fundição de não ferrosos",
    "2311": "vidro plano", "2312": "embalagens de vidro", "2319": "artigos de vidro",
    "2222": "embalagens de plástico", "2229": "artefatos de plástico",
    "2341": "cerâmica refratária", "2342": "cerâmica não refratária para construção",
    "2349": "outros produtos cerâmicos",
    "2012": "intermediários para fertilizantes", "2013": "adubos e fertilizantes",
    "1066": "ração animal", "1931": "álcool", "1932": "biocombustíveis",
}

# Elo (D13): compra e revende ou movimenta o resíduo, sem ser o destino final.
# Não entra no casamento (que é gerador -> comprador); é etiqueta de apoio.
# Pelo CNAE só o comércio de sucata; os demais elos vêm do Ibama
# (transportadores, armazenadores e intermediários R12, no passo 9).
CNAE_ELO = {
    "4687": "comércio atacadista de resíduos e sucatas",
}

# Demanda potencial (D18): o que cada classe compradora pode usar, em famílias
# de pipeline/familias.py. Partiu do que os recuperadores com esse CNAE JÁ
# recebem segundo o Ibama; o passo 10 grava essa evidência ao lado de cada
# sugestão. Classe fora daqui (ex.: 1931, álcool) não gera demanda potencial.
CNAE_FAMILIAS = {
    "3831": ["aluminio", "nao_ferrosos", "sucata_mista", "ferrosos"],
    "3832": ["plastico"],
    "3839": ["papel", "plastico", "vidro", "borracha", "madeira"],
    "2212": ["pneus", "borracha"],
    "2320": ["pneus", "borracha", "escoria_aco"],
    "1710": ["papel", "madeira"], "1721": ["papel"], "1722": ["papel"],
    "2411": ["ferrosos", "sucata_mista"], "2412": ["ferrosos", "sucata_mista"],
    "2421": ["ferrosos", "sucata_mista"], "2423": ["ferrosos", "sucata_mista"],
    "2441": ["aluminio", "nao_ferrosos"],
    "2451": ["ferrosos", "sucata_mista"],
    "2452": ["nao_ferrosos", "aluminio", "cobre"],
    "2311": ["vidro"], "2312": ["vidro"], "2319": ["vidro"],
    "2222": ["plastico"], "2229": ["plastico"],
    "2341": ["refratarios"],
    "2342": ["madeira", "casca_madeira"],          # combustível do forno
    "2012": ["organicos", "cinzas"], "2013": ["organicos", "cinzas"],
    "1066": ["oleo_vegetal", "organicos"],
    "1932": ["oleo_vegetal"],
}
POTENCIAL_KM = 100   # raio em que se contam os geradores perto de cada indústria

CNAE_OPERADOR = {
    "3811": "coleta de resíduos não perigosos",
    "3812": "coleta de resíduos perigosos",
    "3821": "tratamento de resíduos não perigosos",
    "3822": "tratamento de resíduos perigosos",
    "3900": "descontaminação e gestão de resíduos",
}


def funcoes_cnae(principal: str, secundarias=()) -> dict[str, list[str]]:
    """Funções estimadas pelo CNAE, com os motivos (D10):
      gerador ............ só pela CNAE PRINCIPAL (divisões 05-33 ou
                           CNAE_GERADOR_CLASSES). Secundária industrial não
                           conta: restaurantes, lojas e construtoras com uma
                           "fabricação de pães" secundária inflavam a lista.
      comprador/elo/operador  principal OU secundárias (recicladores e
                           sucateiros costumam aparecer como secundária)."""
    so_dig = lambda c: "".join(ch for ch in str(c) if ch.isdigit())
    out = {"gerador": [], "comprador": [], "elo": [], "operador": []}
    p = so_dig(principal)
    if len(p) >= 4:
        if int(p[:2]) in CNAE_GERADOR_DIVISOES:
            out["gerador"].append("indústria")
        elif p[:7] in CNAE_GERADOR_CLASSES or p[:4] in CNAE_GERADOR_CLASSES:
            out["gerador"].append(CNAE_GERADOR_CLASSES.get(p[:7]) or CNAE_GERADOR_CLASSES[p[:4]])
    for c in [p, *map(so_dig, secundarias)]:
        if len(c) < 4:
            continue
        if c[:4] in CNAE_COMPRADOR:
            out["comprador"].append(CNAE_COMPRADOR[c[:4]])
        if c[:4] in CNAE_ELO:
            out["elo"].append(CNAE_ELO[c[:4]])
        if c[:4] in CNAE_OPERADOR:
            out["operador"].append(CNAE_OPERADOR[c[:4]])
    return {k: sorted(set(v)) for k, v in out.items() if v}


def cnae_relevante(principal: str, secundarias=()) -> bool:
    return bool(funcoes_cnae(principal, secundarias))


# ---------------------------------------------------------------------------
# LGPD: regras de contato (decisões em DECISOES.md)
#   Pessoa jurídica ............ contato mantido, depois da limpeza abaixo
#   Empresário individual ...... ENTRA na prospecção, SEM contato (telefone e
#     (não MEI)                   e-mail de empresário individual são dados
#                                 da pessoa física)
#   MEI ........................ FORA da prospecção e sem contato; continua
#                                 no cruzamento com o Ibama
# ---------------------------------------------------------------------------
NATUREZA_EMPRESARIO_INDIVIDUAL = "2135"
# Telefone ou e-mail que aparece em pelo menos tantas empresas diferentes (raiz
# do CNPJ) é tratado como contato de contador ou escritório e removido.
CONTATO_COMPARTILHADO_MIN = 5

# Siglas das UFs a partir do nome por extenso usado pelo Ibama.
UF_SIGLA = {
    "ACRE": "AC", "ALAGOAS": "AL", "AMAPA": "AP", "AMAZONAS": "AM", "BAHIA": "BA",
    "CEARA": "CE", "DISTRITO FEDERAL": "DF", "ESPIRITO SANTO": "ES", "GOIAS": "GO",
    "MARANHAO": "MA", "MATO GROSSO": "MT", "MATO GROSSO DO SUL": "MS",
    "MINAS GERAIS": "MG", "PARA": "PA", "PARAIBA": "PB", "PARANA": "PR",
    "PERNAMBUCO": "PE", "PIAUI": "PI", "RIO DE JANEIRO": "RJ",
    "RIO GRANDE DO NORTE": "RN", "RIO GRANDE DO SUL": "RS", "RONDONIA": "RO",
    "RORAIMA": "RR", "SANTA CATARINA": "SC", "SAO PAULO": "SP", "SERGIPE": "SE",
    "TOCANTINS": "TO",
}
