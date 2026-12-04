# Databricks notebook source
# MAGIC %md
# MAGIC # IA · Nota analítica por município (`ai_query`)
# MAGIC Gera um resumo em texto dos indicadores da camada gold (domicílios vagos e de uso ocasional
# MAGIC x pessoas em situação de rua), com resposta em JSON validada.
# MAGIC
# MAGIC - **Saídas:** `gold.nota_analitica_ia` (só respostas válidas; a nota anterior é mantida se a nova falhar),
# MAGIC   `monitoramento.ia_nota_analitica_lote` (todas as respostas da execução, inclusive erros)
# MAGIC   e uma linha em `monitoramento.ia_execucoes`.
# MAGIC - **Modelo:** parâmetro `modelo_ia`. Confira os nomes disponíveis no workspace com
# MAGIC   `databricks serving-endpoints list` (em workspaces migrados para o Unity Gateway o nome é `system.ai.<modelo>`).
# MAGIC
# MAGIC O texto é gerado por IA: revise antes de publicar.

# COMMAND ----------

import json
import os
import sys
from datetime import datetime, timezone

sys.path.append(os.path.abspath(".."))

from ocupacao.monitoramento import SCHEMA_LOG, TABELA_LOG, resumir_execucao, verificar_limite
from ocupacao.sql import literal_sql

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("modelo_ia", "databricks-meta-llama-3-3-70b-instruct")
dbutils.widgets.text("limite_taxa_erro", "0.0")
dbutils.widgets.text("execucao_id", "manual")

catalog = dbutils.widgets.get("catalog")
modelo = dbutils.widgets.get("modelo_ia")
limite_taxa_erro = float(dbutils.widgets.get("limite_taxa_erro"))
execucao_id = dbutils.widgets.get("execucao_id")

gold = f"`{catalog}`.gold"
lote = f"`{catalog}`.monitoramento.ia_nota_analitica_lote"
destino = f"{gold}.nota_analitica_ia"

TENDENCIAS = ("crescimento", "estabilidade", "queda", "indefinida")

# COMMAND ----------

# MAGIC %md ## Prompt
# MAGIC Os números entram como texto no prompt; o modelo só redige. Regras de interpretação do
# MAGIC projeto (defasagem, uso ocasional, subnotificação) vão explícitas.

# COMMAND ----------

instrucoes = f"""Você é analista de políticas urbanas. Com base APENAS nos dados abaixo, escreva
uma nota curta, em português do Brasil, sobre domicílios vagos e de uso ocasional e sobre a
população em situação de rua do município.

Regras:
- Não invente números nem fontes; use só os dados fornecidos.
- O Censo é de 2022 e a série do CadÚnico termina antes; deixe a defasagem clara.
- Domicílio de uso ocasional (ex.: veraneio) não é imóvel ocioso; não some com os vagos.
- O CadÚnico subestima a população em situação de rua.
- Não faça recomendação de política pública.

Responda somente com um JSON neste formato:
{{"resumo": "<até 120 palavras>",
  "tendencia_pop_rua": "<um de: {', '.join(TENDENCIAS)}>",
  "alertas": ["<até 3 frases curtas sobre limitações ou pontos de atenção>"]}}

Dados:
"""

# COMMAND ----------

spark.sql(f"""
CREATE OR REPLACE TEMP VIEW ia_contexto AS
WITH serie AS (
  SELECT municipio_codigo,
         array_join(
           transform(array_sort(collect_list(struct(ano, qtd_pop_rua))),
                     x -> concat(x.ano, ': ', x.qtd_pop_rua)), '; ') AS serie_txt
  FROM {gold}.pop_rua_serie
  GROUP BY municipio_codigo
)
SELECT o.municipio_codigo, o.municipio,
  concat(
    'Município: ', o.municipio, ' (IBGE ', o.municipio_codigo, ')\\n',
    'Censo ', o.ano, ': ', o.domicilios_ocupados, ' domicílios ocupados, ',
    o.domicilios_vagos, ' vagos (', o.pct_vagos, '% do total), ',
    o.domicilios_uso_ocasional, ' de uso ocasional (', o.pct_uso_ocasional, '% do total), ',
    o.domicilios_total, ' no total.\\n',
    'Pessoas em situação de rua no CadÚnico por ano: ', coalesce(s.serie_txt, 'sem dados'), '.'
  ) AS contexto
FROM {gold}.ocupacao_municipio o
LEFT JOIN serie s USING (municipio_codigo)
WHERE o.ano = (SELECT max(ano) FROM {gold}.ocupacao_municipio)
""")

# COMMAND ----------

# MAGIC %md ## Geração
# MAGIC `failOnError => false`: um erro numa linha vira `errorMessage` em vez de derrubar a consulta.

# COMMAND ----------

schema_resposta = "STRUCT<resumo: STRING, tendencia_pop_rua: STRING, alertas: ARRAY<STRING>>"
tendencias_sql = ", ".join(literal_sql(t) for t in TENDENCIAS)

inicio = datetime.now(timezone.utc)
erro_execucao = None
try:
    spark.sql(f"""
    CREATE OR REPLACE TABLE {lote} AS
    WITH gerado AS (
      SELECT municipio_codigo, municipio, prompt,
        ai_query(
          {literal_sql(modelo)},
          prompt,
          responseFormat => '{{"type": "json_object"}}',
          modelParameters => named_struct('temperature', CAST(0.0 AS DOUBLE), 'max_tokens', 600),
          failOnError => false
        ) AS r
      FROM (SELECT *, concat({literal_sql(instrucoes)}, contexto) AS prompt FROM ia_contexto)
    ),
    lido AS (
      SELECT *, from_json(r.result, '{schema_resposta}') AS nota FROM gerado
    )
    SELECT municipio_codigo, municipio,
           nota.resumo AS resumo,
           nota.tendencia_pop_rua AS tendencia_pop_rua,
           nota.alertas AS alertas,
           r.result AS resposta_bruta,
           coalesce(
             nullif(r.errorMessage, ''),
             CASE WHEN nota.resumo IS NULL OR trim(nota.resumo) = ''
                  THEN 'resposta sem o campo resumo'
                  WHEN nota.tendencia_pop_rua NOT IN ({tendencias_sql})
                       OR nota.tendencia_pop_rua IS NULL
                  THEN 'tendencia_pop_rua fora do domínio' END
           ) AS erro,
           {literal_sql(modelo)} AS modelo,
           current_timestamp() AS gerado_em,
           {literal_sql(execucao_id)} AS execucao_id,
           length(prompt) AS chars_entrada
    FROM lido
    """)
except Exception as e:  # endpoint inexistente, sem permissão, função indisponível...
    erro_execucao = str(e)
fim = datetime.now(timezone.utc)

# COMMAND ----------

# MAGIC %md ## Gravação e monitoramento

# COMMAND ----------

if erro_execucao is None:
    m = spark.sql(f"""
      SELECT count(*) AS linhas, count_if(erro IS NOT NULL) AS erros,
             coalesce(sum(chars_entrada), 0) AS chars,
             coalesce(sum(length(resposta_bruta)), 0) AS chars_saida,
             collect_set(erro) AS mensagens
      FROM {lote}
    """).first()

    spark.sql(f"""
    CREATE TABLE IF NOT EXISTS {destino} (
      municipio_codigo string, municipio string, resumo string, tendencia_pop_rua string,
      alertas array<string>, modelo string, gerado_em timestamp, execucao_id string
    )
    COMMENT 'Nota analítica gerada por IA (ai_query) a partir da camada gold. Revisar antes de publicar.'
    """)
    spark.sql(f"""
      MERGE INTO {destino} t
      USING (SELECT municipio_codigo, municipio, resumo, tendencia_pop_rua, alertas,
                    modelo, gerado_em, execucao_id
             FROM {lote} WHERE erro IS NULL) s
      ON t.municipio_codigo = s.municipio_codigo
      WHEN MATCHED THEN UPDATE SET *
      WHEN NOT MATCHED THEN INSERT *
    """)
    linhas, erros, chars, chars_saida = m["linhas"], m["erros"], m["chars"], m["chars_saida"]
    detalhes = {"mensagens_erro": sorted(m["mensagens"])[:5]}
else:
    linhas, erros, chars, chars_saida, detalhes = 0, 0, 0, 0, {}

registro = resumir_execucao(
    execucao_id=execucao_id,
    etapa="nota_analitica",
    funcao="ai_query",
    modelo=modelo,
    inicio=inicio,
    fim=fim,
    linhas_entrada=linhas,
    linhas_erro=erros,
    chars_entrada=chars,
    chars_saida=chars_saida,
    limite_taxa_erro=limite_taxa_erro,
    detalhes=detalhes,
    erro_execucao=erro_execucao,
)
spark.createDataFrame([registro], SCHEMA_LOG).write.mode("append").saveAsTable(
    f"`{catalog}`.{TABELA_LOG}"
)
print(json.dumps(registro, default=str, ensure_ascii=False, indent=2))

if erro_execucao:
    raise RuntimeError(f"ai_query falhou: {erro_execucao}")
verificar_limite(registro)
