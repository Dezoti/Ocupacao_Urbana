import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from ocupacao.catalogo import (
    CATEGORIAS_CATALOGO,
    CATEGORIAS_RELEVANTES,
    parse_catalogo,
    parse_linha,
)
from ocupacao.monitoramento import estimar_tokens, resumir_execucao, verificar_limite
from ocupacao.sql import literal_sql

RAIZ = Path(__file__).resolve().parents[1]
INICIO = datetime(2026, 1, 1, 12, 0, 0)


def _registro(**kw):
    base = dict(
        execucao_id="1",
        etapa="teste",
        funcao="ai_classify",
        modelo=None,
        inicio=INICIO,
        fim=INICIO + timedelta(seconds=10),
        linhas_entrada=100,
        linhas_erro=0,
        chars_entrada=400,
        chars_saida=40,
        limite_taxa_erro=0.1,
    )
    base.update(kw)
    return resumir_execucao(**base)


# --- catálogo ---------------------------------------------------------------


def test_parse_linha():
    linha = "  4712  Domicílios particulares permanentes ocupados  [Censo Demográfico]\n"
    assert parse_linha(linha) == {
        "agregado": "4712",
        "descricao": "Domicílios particulares permanentes ocupados",
        "pesquisa": "Censo Demográfico",
    }


def test_parse_linha_pesquisa_com_espaco_final():
    linha = " 10510  Índice de conhecimento  [Avaliação dos dados sobre a Biodiversidade ]"
    assert parse_linha(linha)["pesquisa"] == "Avaliação dos dados sobre a Biodiversidade"


def test_parse_linha_invalida():
    for linha in ("", "cabeçalho", "4712 sem pesquisa"):
        assert parse_linha(linha) is None


def test_parse_catalogo_remove_duplicados():
    linhas = [
        " 1  Primeira  [A]",
        "lixo",
        " 1  Repetida  [B]",
        " 2  Segunda  [A]",
    ]
    itens = parse_catalogo(linhas)
    assert [i["agregado"] for i in itens] == ["1", "2"]
    assert itens[0]["descricao"] == "Primeira"


def test_catalogo_do_repositorio_e_legivel():
    with open(RAIZ / "catalogo_censo.txt", encoding="utf-8") as f:
        linhas = f.readlines()
    itens = parse_catalogo(linhas)
    assert len(itens) > 9000
    assert any(i["pesquisa"] == "Censo Demográfico" for i in itens)


def test_rotulos_validos_para_ai_classify():
    # ai_classify: 2 a 500 rótulos, cada um com 1 a 100 caracteres, descrição até 1000
    assert 2 <= len(CATEGORIAS_CATALOGO) <= 500
    for rotulo, descricao in CATEGORIAS_CATALOGO.items():
        assert 1 <= len(rotulo) <= 100
        assert len(descricao) <= 1000
    assert set(CATEGORIAS_RELEVANTES) <= set(CATEGORIAS_CATALOGO)


# --- SQL --------------------------------------------------------------------


def test_literal_sql_escapa_aspas_e_barras():
    assert literal_sql("abc") == "'abc'"
    assert literal_sql("d'água") == "'d\\'água'"
    assert literal_sql("a\\b") == "'a\\\\b'"


# --- monitoramento ----------------------------------------------------------


def test_estimar_tokens():
    assert estimar_tokens(0) == 0
    assert estimar_tokens(None) == 0
    assert estimar_tokens(1) == 1
    assert estimar_tokens(8) == 2


def test_resumir_execucao_ok():
    r = _registro(linhas_erro=5, detalhes={"distribuicao": {"outros": 95}})
    assert r["status"] == "ok"
    assert r["linhas_ok"] == 95
    assert r["taxa_erro"] == 0.05
    assert r["duracao_s"] == 10.0
    assert r["tokens_entrada_estimados"] == 100
    assert r["tokens_saida_estimados"] == 10
    assert json.loads(r["detalhes"]) == {"distribuicao": {"outros": 95}}
    verificar_limite(r)  # não levanta


def test_resumir_execucao_acima_do_limite_falha_a_task():
    r = _registro(linhas_erro=11)
    assert r["status"] == "acima_do_limite"
    with pytest.raises(RuntimeError, match="acima do limite"):
        verificar_limite(r)


def test_resumir_execucao_sem_dados():
    r = _registro(linhas_entrada=0, chars_entrada=0)
    assert r["status"] == "sem_dados"
    assert r["taxa_erro"] == 0.0
    verificar_limite(r)


def test_resumir_execucao_falha_guarda_mensagem():
    r = _registro(linhas_entrada=0, erro_execucao="PERMISSION_DENIED" + "x" * 5000)
    assert r["status"] == "falha"
    detalhes = json.loads(r["detalhes"])
    assert detalhes["erro_execucao"].startswith("PERMISSION_DENIED")
    assert len(detalhes["erro_execucao"]) == 2000


def test_resumir_execucao_rejeita_erros_maiores_que_entrada():
    with pytest.raises(ValueError):
        _registro(linhas_entrada=1, linhas_erro=2)


def test_registro_tem_todas_as_colunas_do_schema():
    from ocupacao.monitoramento import SCHEMA_LOG

    colunas = [c.strip().split(" ")[0] for c in SCHEMA_LOG.split(",")]
    assert list(_registro().keys()) == colunas
