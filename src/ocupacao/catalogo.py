"""Leitura do catálogo de tabelas SIDRA (`catalogo_censo.txt`).

Cada linha tem o formato `<agregado>  <descrição>  [<pesquisa>]`, com dois espaços
separando os campos. O catálogo é a entrada da classificação com `ai_classify`.
"""

import re

_LINHA = re.compile(r"^\s*(\d+)\s{2,}(.+?)\s{2,}\[\s*(.+?)\s*\]\s*$")

# Rótulos do ai_classify, com descrições (melhoram a precisão da classificação).
# Os três primeiros são os temas do projeto; ver `CATEGORIAS_RELEVANTES`.
CATEGORIAS_CATALOGO = {
    "moradia_domicilios": (
        "Domicílios e condições de moradia: domicílios ocupados, vagos ou de uso ocasional, "
        "espécie e tipo de domicílio, posse, aluguel, densidade de moradores, adequação."
    ),
    "populacao_vulneravel": (
        "Populações em vulnerabilidade social: pobreza, baixa renda, situação de rua, "
        "programas sociais, assistência social, insegurança alimentar."
    ),
    "territorio_urbano": (
        "Território e infraestrutura urbana: áreas urbanizadas, vazios urbanos, favelas e "
        "comunidades urbanas, aglomerados subnormais, saneamento, entorno dos domicílios."
    ),
    "demografia_geral": (
        "Características gerais da população: idade, sexo, cor ou raça, migração, "
        "fecundidade, mortalidade, educação, trabalho e rendimento."
    ),
    "outros": "Qualquer outro tema (agropecuária, economia, empresas, saúde, indústria etc.).",
}

CATEGORIAS_RELEVANTES = ("moradia_domicilios", "populacao_vulneravel", "territorio_urbano")


def parse_linha(linha: str) -> dict | None:
    """Converte uma linha do catálogo em dict; devolve None se a linha não segue o formato."""
    m = _LINHA.match(linha)
    if not m:
        return None
    agregado, descricao, pesquisa = m.groups()
    return {"agregado": agregado, "descricao": descricao.strip(), "pesquisa": pesquisa}


def parse_catalogo(linhas) -> list[dict]:
    """Lê todas as linhas válidas, sem repetir agregado (fica a primeira ocorrência)."""
    vistos: set[str] = set()
    saida = []
    for linha in linhas:
        item = parse_linha(linha)
        if item and item["agregado"] not in vistos:
            vistos.add(item["agregado"])
            saida.append(item)
    return saida
