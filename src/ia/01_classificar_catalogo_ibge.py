# Databricks notebook source
# MAGIC %md
# MAGIC # IA · Classificação do catálogo de tabelas do IBGE (`ai_classify`)
# MAGIC Classifica as tabelas SIDRA de `catalogo_censo.txt` por tema, para achar fontes novas
# MAGIC sobre moradia, vulnerabilidade e território urbano sem ler as ~9 mil descrições.
# MAGIC
# MAGIC - **Incremental:** só classifica agregados ainda sem categoria; linhas com erro são refeitas na próxima execução.
# MAGIC - **Custo controlado:** no máximo `limite_linhas` chamadas por execução, filtradas pelas `pesquisas` escolhidas.
# MAGIC - **Saídas:** `silver.catalogo_ibge_classificado` (acumulado), `monitoramento.ia_catalogo_ibge_lote`
# MAGIC   (lote da execução, inclusive erros) e uma linha em `monitoramento.ia_execucoes`.

# COMMAND ----------

import json
import os
import sys
from datetime import datetime, timezone

sys.path.append(os.path.abspath(".."))

from pyspark.sql import functions as F

from ocupacao.catalogo import CATEGORIAS_CATALOGO, CATEGORIAS_RELEVANTES, parse_catalogo
from ocupacao.monitoramento import SCHEMA_LOG, TABELA_LOG, resumir_execucao, verificar_limite
from ocupacao.sql import literal_sql

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("pesquisas", "Censo Demográfico")  # separadas por vírgula
dbutils.widgets.text("limite_linhas", "300")
dbutils.widgets.text("limite_taxa_erro", "0.1")
dbutils.widgets.text("execucao_id", "manual")

catalog = dbutils.widgets.get("catalog")
pesquisas = [p.strip() for p in dbutils.widgets.get("pesquisas").split(",") if p.strip()]
limite_linhas = int(dbutils.widgets.get("limite_linhas"))
limite_taxa_erro = float(dbutils.widgets.get("limite_taxa_erro"))
execucao_id = dbutils.widgets.get("execucao_id")

destino = f"`{catalog}`.silver.catalogo_ibge_classificado"
lote = f"`{catalog}`.monitoramento.ia_catalogo_ibge_lote"

# COMMAND ----------

# MAGIC %md ## Candidatos: catálogo filtrado, menos o que já foi classificado

# COMMAND ----------

with open(os.path.abspath("../../catalogo_censo.txt"), encoding="utf-8") as f:
    itens = parse_catalogo(f)

catalogo = spark.createDataFrame(itens, "agregado string, descricao string, pesquisa string")
if pesquisas:
    catalogo = catalogo.filter(F.col("pesquisa").isin(pesquisas))

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {destino} (
  agregado string, descricao string, pesquisa string,
  categoria string, relevante boolean, erro string,
  classificado_em timestamp, execucao_id string
)
COMMENT 'Tabelas SIDRA classificadas por tema com ai_classify (classificação automática, sujeita a erro)'
""")

ja_classificados = spark.table(destino).filter("categoria IS NOT NULL").select("agregado")
candidatos = catalogo.join(ja_classificados, "agregado", "left_anti")
total_pendente = candidatos.count()
candidatos.orderBy("agregado").limit(limite_linhas).createOrReplaceTempView("ia_candidatos")
print(f"{len(itens)} tabelas no catálogo; {total_pendente} pendentes; classificando até {limite_linhas}")

# COMMAND ----------

# MAGIC %md ## Classificação
# MAGIC O resultado é gravado numa tabela antes de qualquer leitura: cada chamada é uma inferência
# MAGIC cobrada, e consultar uma view com `ai_classify` repetiria as chamadas.

# COMMAND ----------

rotulos = json.dumps(CATEGORIAS_CATALOGO, ensure_ascii=False)
instrucoes = (
    "Cada texto é a descrição de uma tabela estatística do IBGE (SIDRA), seguida da pesquisa "
    "de origem. Classifique pelo tema principal da tabela."
)
relevantes = ", ".join(literal_sql(c) for c in CATEGORIAS_RELEVANTES)
validas = ", ".join(literal_sql(c) for c in CATEGORIAS_CATALOGO)

inicio = datetime.now(timezone.utc)
erro_execucao = None
try:
    spark.sql(f"""
    CREATE OR REPLACE TABLE {lote} AS
    WITH entrada AS (
      SELECT *, concat(descricao, ' [pesquisa: ', pesquisa, ']') AS texto FROM ia_candidatos
    ),
    classificado AS (
      SELECT *,
        ai_classify(texto, {literal_sql(rotulos)},
                    map('version', '2.0', 'instructions', {literal_sql(instrucoes)})) AS r
      FROM entrada
    )
    SELECT agregado, descricao, pesquisa,
           CASE WHEN r:response[0]::string IN ({validas}) THEN r:response[0]::string END AS categoria,
           r:response[0]::string IN ({relevantes}) AS relevante,
           coalesce(r:error_message::string,
                    CASE WHEN r:response[0]::string NOT IN ({validas}) OR r:response[0] IS NULL
                         THEN 'resposta fora dos rótulos: ' || coalesce(r:response::string, 'nula') END
           ) AS erro,
           current_timestamp() AS classificado_em,
           {literal_sql(execucao_id)} AS execucao_id,
           length(texto) AS chars_entrada
    FROM classificado
    """)
except Exception as e:  # consulta inteira falhou (permissão, região, função indisponível...)
    erro_execucao = str(e)
fim = datetime.now(timezone.utc)

# COMMAND ----------

# MAGIC %md ## Gravação incremental e monitoramento

# COMMAND ----------

if erro_execucao is None:
    m = spark.sql(f"""
      SELECT count(*) AS linhas,
             count_if(categoria IS NULL OR erro IS NOT NULL) AS erros,
             coalesce(sum(chars_entrada), 0) AS chars,
             coalesce(sum(length(categoria)), 0) AS chars_saida
      FROM {lote}
    """).first()
    distribuicao = {
        r["categoria"] or "erro": r["n"]
        for r in spark.sql(f"SELECT categoria, count(*) AS n FROM {lote} GROUP BY categoria").collect()
    }
    spark.sql(f"""
      MERGE INTO {destino} t
      USING (SELECT * EXCEPT (chars_entrada) FROM {lote}) s
      ON t.agregado = s.agregado
      WHEN MATCHED THEN UPDATE SET *
      WHEN NOT MATCHED THEN INSERT *
    """)
    linhas, erros = m["linhas"], m["erros"]
    # rótulos e instruções vão junto em cada chamada
    chars = m["chars"] + linhas * (len(rotulos) + len(instrucoes))
    chars_saida = m["chars_saida"]
else:
    linhas, erros, chars, chars_saida, distribuicao = 0, 0, 0, 0, {}

registro = resumir_execucao(
    execucao_id=execucao_id,
    etapa="classificar_catalogo_ibge",
    funcao="ai_classify",
    modelo=None,  # ai_classify usa o modelo gerenciado pela Databricks
    inicio=inicio,
    fim=fim,
    linhas_entrada=linhas,
    linhas_erro=erros,
    chars_entrada=chars,
    chars_saida=chars_saida,
    limite_taxa_erro=limite_taxa_erro,
    detalhes={
        "distribuicao": distribuicao,
        "pendentes_antes": total_pendente,
        "pesquisas": pesquisas,
    },
    erro_execucao=erro_execucao,
)
spark.createDataFrame([registro], SCHEMA_LOG).write.mode("append").saveAsTable(
    f"`{catalog}`.{TABELA_LOG}"
)
print(json.dumps(registro, default=str, ensure_ascii=False, indent=2))

if erro_execucao:
    raise RuntimeError(f"ai_classify falhou: {erro_execucao}")
verificar_limite(registro)
