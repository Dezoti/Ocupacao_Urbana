"""Monitoramento básico das chamadas às AI Functions.

Cada etapa de IA grava uma linha por execução em `monitoramento.ia_execucoes`:
volume, erros, duração e uma estimativa de tokens. Se a taxa de erro passar do
limite, a task falha depois de gravar o registro, e o job envia o e-mail de falha.

As AI Functions não devolvem a contagem de tokens; a estimativa usa ~4 caracteres
por token. O custo real fica em `system.billing.usage` (ver dashboards/monitoramento_ia.sql).
"""

import json
import math
from datetime import datetime

CHARS_POR_TOKEN = 4

TABELA_LOG = "monitoramento.ia_execucoes"

SCHEMA_LOG = (
    "execucao_id string, etapa string, funcao string, modelo string, "
    "inicio timestamp, fim timestamp, duracao_s double, "
    "linhas_entrada long, linhas_ok long, linhas_erro long, taxa_erro double, "
    "limite_taxa_erro double, tokens_entrada_estimados long, tokens_saida_estimados long, "
    "status string, detalhes string"
)


def estimar_tokens(chars: int | None) -> int:
    return math.ceil((chars or 0) / CHARS_POR_TOKEN)


def resumir_execucao(
    *,
    execucao_id: str,
    etapa: str,
    funcao: str,
    modelo: str | None,
    inicio: datetime,
    fim: datetime,
    linhas_entrada: int,
    linhas_erro: int,
    chars_entrada: int,
    chars_saida: int = 0,
    limite_taxa_erro: float,
    detalhes: dict | None = None,
    erro_execucao: str | None = None,
) -> dict:
    """Monta o registro de monitoramento de uma execução (uma linha de `ia_execucoes`).

    `erro_execucao` é a mensagem de uma exceção que derrubou a consulta inteira
    (endpoint inexistente, permissão negada...): a execução fica com status `falha`.
    """
    if linhas_erro > linhas_entrada:
        raise ValueError("linhas_erro não pode ser maior que linhas_entrada")
    taxa_erro = linhas_erro / linhas_entrada if linhas_entrada else 0.0
    detalhes = dict(detalhes or {})
    if erro_execucao:
        status = "falha"
        detalhes["erro_execucao"] = erro_execucao[:2000]
    elif linhas_entrada == 0:
        status = "sem_dados"
    elif taxa_erro > limite_taxa_erro:
        status = "acima_do_limite"
    else:
        status = "ok"
    return {
        "execucao_id": execucao_id,
        "etapa": etapa,
        "funcao": funcao,
        "modelo": modelo,
        "inicio": inicio,
        "fim": fim,
        "duracao_s": round((fim - inicio).total_seconds(), 3),
        "linhas_entrada": linhas_entrada,
        "linhas_ok": linhas_entrada - linhas_erro,
        "linhas_erro": linhas_erro,
        "taxa_erro": round(taxa_erro, 4),
        "limite_taxa_erro": limite_taxa_erro,
        "tokens_entrada_estimados": estimar_tokens(chars_entrada),
        "tokens_saida_estimados": estimar_tokens(chars_saida),
        "status": status,
        "detalhes": json.dumps(detalhes, ensure_ascii=False, sort_keys=True),
    }


def verificar_limite(registro: dict) -> None:
    """Falha a task quando a taxa de erro passou do limite (chame depois de gravar o log).

    Execuções com status `falha` não passam por aqui: o notebook relança a exceção original.
    """
    if registro["status"] == "acima_do_limite":
        raise RuntimeError(
            f"{registro['etapa']}: taxa de erro {registro['taxa_erro']:.1%} acima do limite "
            f"{registro['limite_taxa_erro']:.1%} ({registro['linhas_erro']} de "
            f"{registro['linhas_entrada']} linhas). Veja {TABELA_LOG}."
        )
