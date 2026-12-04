-- Monitoramento das AI Functions (ai_classify e ai_query) do pipeline.
-- Troque `workspace` pelo catálogo do bundle (variável `catalog`) se for diferente.

-- 1. Últimas execuções: status, volume, erros, duração e tokens estimados
SELECT inicio, etapa, funcao, modelo, status,
       linhas_entrada, linhas_erro, taxa_erro, limite_taxa_erro,
       duracao_s, tokens_entrada_estimados, tokens_saida_estimados, execucao_id
FROM workspace.monitoramento.ia_execucoes
ORDER BY inicio DESC
LIMIT 50;

-- 2. Saúde por etapa nos últimos 90 dias
SELECT etapa,
       count(*) AS execucoes,
       count_if(status IN ('falha', 'acima_do_limite')) AS execucoes_com_problema,
       sum(linhas_entrada) AS linhas,
       round(sum(linhas_erro) / nullif(sum(linhas_entrada), 0), 4) AS taxa_erro,
       round(avg(duracao_s), 1) AS duracao_media_s,
       round(sum(duracao_s) / nullif(sum(linhas_entrada), 0), 3) AS segundos_por_linha,
       sum(tokens_entrada_estimados + tokens_saida_estimados) AS tokens_estimados
FROM workspace.monitoramento.ia_execucoes
WHERE inicio >= current_date() - INTERVAL 90 DAYS
GROUP BY etapa;

-- 3. Tokens estimados por mês (proxy de custo; ~4 caracteres por token)
SELECT date_trunc('MONTH', inicio) AS mes, etapa,
       sum(tokens_entrada_estimados) AS tokens_entrada, sum(tokens_saida_estimados) AS tokens_saida
FROM workspace.monitoramento.ia_execucoes
GROUP BY ALL
ORDER BY mes DESC, etapa;

-- 4. Execuções com problema e a mensagem de erro
SELECT inicio, etapa, status, taxa_erro, detalhes:erro_execucao::string AS erro_execucao,
       detalhes:mensagens_erro AS mensagens_erro
FROM workspace.monitoramento.ia_execucoes
WHERE status IN ('falha', 'acima_do_limite')
ORDER BY inicio DESC;

-- 5. Erros linha a linha do último lote de cada etapa
SELECT 'classificar_catalogo_ibge' AS etapa, agregado AS chave, erro
FROM workspace.monitoramento.ia_catalogo_ibge_lote WHERE erro IS NOT NULL
UNION ALL
SELECT 'nota_analitica', municipio_codigo, erro
FROM workspace.monitoramento.ia_nota_analitica_lote WHERE erro IS NOT NULL;

-- 6. Progresso e distribuição da classificação do catálogo
SELECT pesquisa, coalesce(categoria, '(pendente/erro)') AS categoria, count(*) AS tabelas
FROM workspace.silver.catalogo_ibge_classificado
GROUP BY ALL
ORDER BY pesquisa, tabelas DESC;

-- 7. Resultado útil: tabelas candidatas a novas fontes do projeto
SELECT agregado, categoria, descricao, pesquisa
FROM workspace.silver.catalogo_ibge_classificado
WHERE relevante
ORDER BY categoria, agregado;

-- 8. Custo real (DBUs) por produto nos últimos 30 dias. Precisa de acesso às system tables,
--    que pode não estar liberado na Free Edition. As AI Functions aparecem como inferência
--    serverless (procure linhas de MODEL_SERVING / SKUs de inferência).
SELECT usage_date, billing_origin_product, sku_name, sum(usage_quantity) AS dbus
FROM system.billing.usage
WHERE usage_date >= current_date() - INTERVAL 30 DAYS
GROUP BY ALL
ORDER BY usage_date DESC, dbus DESC;
