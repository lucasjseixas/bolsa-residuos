"""
Famílias de materiais: códigos de resíduo diferentes que são o mesmo material.

A Lista Brasileira classifica pela ORIGEM: garrafa de vidro é 150107 na
indústria, 200102 no lixo comercial e 191205 depois da triagem. Quem recicla
vidro usa os três. O passo 5 usa estas famílias para sugerir, além de quem
recebe o código exato, quem recebe um código equivalente (DECISOES.md, D17).

Regras para mexer na lista:
  - um código só pode estar em UMA família;
  - nunca misturar perigoso com não perigoso (conferir() recusa);
  - códigos "não especificados" (final 99) ficam de fora: não dizem o material;
  - na dúvida, deixar fora. Família errada gera ligação perdida.

Equivalente não é idêntico: polímero, cor do vidro ou liga podem não servir.
Por isso a tela sempre mostra a etiqueta "material equivalente".
Famílias de um código só não criam equivalência; existem para a demanda
potencial por CNAE (config.CNAE_FAMILIAS).
"""
FAMILIAS = {
    # chave: (nome, códigos)
    "papel": ("Papel e papelão", ["150101", "191201", "200101", "030308"]),
    "plastico": ("Plásticos", ["150102", "191204", "200139", "170203", "160119",
                               "020104", "070213", "120105"]),
    "vidro": ("Vidro", ["150107", "191205", "200102", "170202", "160120", "101112"]),
    "ferrosos": ("Metais ferrosos", ["120101", "160117", "170405", "191202", "191001"]),
    "nao_ferrosos": ("Metais não ferrosos (misturados)", ["120103", "160118", "191203", "191002"]),
    "aluminio": ("Alumínio", ["170402"]),
    "cobre": ("Cobre, bronze e latão", ["170401"]),
    "sucata_mista": ("Sucata metálica mista", ["150104", "200140", "170407", "020110"]),
    "madeira": ("Madeira sem contaminação", ["150103", "170201", "191207", "200138", "030105"]),
    "casca_madeira": ("Casca de madeira", ["030101", "030301"]),
    "pneus": ("Pneus usados", ["160123", "160124", "160125", "160126", "160127", "160128", "160129"]),
    "borracha": ("Borracha", ["191211"]),
    "texteis": ("Têxteis", ["040221", "040222", "150109", "191208", "200110", "200111"]),
    "eletronicos": ("Eletroeletrônicos sem componente perigoso", ["160214", "160216", "200136"]),
    "eletronicos_perigosos": ("Eletroeletrônicos com componente perigoso", ["160213", "160215", "200135"]),
    "pilhas": ("Pilhas e baterias não perigosas", ["160604", "160605", "200134"]),
    "oleo_lubrificante": ("Óleo lubrificante e hidráulico usado",
                          ["130110", "130111", "130113", "130201", "130299"]),
    "lodo_agua_oleo": ("Lodo de separador água e óleo", ["130502", "130503", "130508"]),
    "oleo_vegetal": ("Óleos e gorduras alimentares", ["200125", "190809"]),
    "organicos": ("Restos de alimentos e vegetais", ["200108", "020304", "020601", "020704"]),
    "entulho": ("Entulho mineral (concreto, tijolo, cerâmica)", ["170101", "170102", "170103", "170107"]),
    "solo": ("Terra e rochas sem contaminação", ["170504", "200202"]),
    "cinzas": ("Cinzas de caldeira", ["100101", "100103", "190116"]),
    "escoria_aco": ("Escória de ferro e aço", ["100201", "100202"]),
    "areia_fundicao": ("Moldes e areia de fundição", ["100906", "100908", "101006", "101008"]),
    "refratarios": ("Refratários usados", ["161102", "161104", "161106"]),
    "solventes": ("Solventes não halogenados",
                  ["140603", "070104", "070204", "070304", "070404", "070504", "070604", "070704"]),
    "tintas": ("Restos e lodos de tinta com solvente", ["080111", "080113"]),
}

# Como o menu da tela agrupa as famílias. Toda família tem de estar em um grupo.
GRUPOS = {
    "Metais": ["ferrosos", "sucata_mista", "aluminio", "cobre", "nao_ferrosos", "escoria_aco"],
    "Papel, plástico e vidro": ["papel", "plastico", "vidro"],
    "Madeira": ["madeira", "casca_madeira"],
    "Borracha e têxteis": ["pneus", "borracha", "texteis"],
    "Orgânicos": ["organicos", "oleo_vegetal"],
    "Óleos, tintas e solventes": ["oleo_lubrificante", "lodo_agua_oleo", "tintas", "solventes"],
    "Eletrônicos e pilhas": ["eletronicos", "eletronicos_perigosos", "pilhas"],
    "Construção, cinzas e fundição": ["entulho", "solo", "cinzas", "areia_fundicao", "refratarios"],
}

# Palavras do dia a dia que levam à família na busca (sem acento também acha)
SINONIMOS = {
    "ferrosos": "sucata metal metais ferro aço limalha cavaco", "sucata_mista": "sucata lata latinha metal metais",
    "aluminio": "sucata metal metais latinha perfil", "cobre": "sucata metal metais fio latão bronze",
    "nao_ferrosos": "sucata metal metais",
    "escoria_aco": "siderurgia", "papel": "papelão caixa cartão aparas", "plastico": "pet pead pvc pp filme sacola bombona",
    "vidro": "garrafa caco frasco", "madeira": "pallet palete serragem cavaco maravalha mdf",
    "casca_madeira": "biomassa", "pneus": "pneu borracha", "borracha": "pneu", "texteis": "tecido roupa retalho pano estopa uniforme",
    "organicos": "orgânico orgânicos comida cozinha refeitório compostagem lavagem", "oleo_vegetal": "óleo de cozinha fritura gordura sebo",
    "oleo_lubrificante": "óleo queimado motor oluc", "lodo_agua_oleo": "borra caixa separadora sao posto",
    "tintas": "borra verniz pintura", "solventes": "thinner tíner desengraxante",
    "eletronicos": "computador lixo eletrônico sucata eletrônica", "eletronicos_perigosos": "computador monitor lixo eletrônico",
    "pilhas": "bateria pilha", "entulho": "concreto tijolo telha obra demolição rcd", "solo": "terra escavação",
    "cinzas": "caldeira biomassa", "areia_fundicao": "areia descartada", "refratarios": "tijolo forno",
}

NOME = {k: nome for k, (nome, _) in FAMILIAS.items()}
FAMILIA_DO_CODIGO = {c: k for k, (_, cods) in FAMILIAS.items() for c in cods}


def conferir(perigoso: dict[str, int]) -> None:
    """Recusa código repetido ou família que mistura perigoso com não perigoso.
    `perigoso`: código -> 0/1, da tabela residuos."""
    total = sum(len(cods) for _, cods in FAMILIAS.values())
    if total != len(FAMILIA_DO_CODIGO):
        raise ValueError("familias.py: há código de resíduo em mais de uma família")
    agrupadas = [k for fams in GRUPOS.values() for k in fams]
    if sorted(agrupadas) != sorted(FAMILIAS) or not set(SINONIMOS) <= set(FAMILIAS):
        raise ValueError("familias.py: GRUPOS ou SINONIMOS não batem com FAMILIAS")
    for k, (_, cods) in FAMILIAS.items():
        classes = {int(perigoso[c]) for c in cods if c in perigoso}
        if len(classes) > 1:
            raise ValueError(f"familias.py: '{k}' mistura resíduo perigoso e não perigoso")
