# Dicionário de dados

## Bronze
| Tabela | Descrição |
|---|---|
| `bronze.ibge_domicilios_raw` | Arquivos JSON (gerados por `scripts/baixar_ibge.py`) com a resposta da API de Dados Agregados do IBGE, 1 linha por arquivo (`conteudo`). Colunas de controle: `_ingestion_timestamp`, `_source`, `_source_file`. |
| `bronze.cadunico_pop_rua_raw` | CSV do CadÚnico/Observatório carregado via Auto Loader, tudo como texto. Colunas de controle: `_ingestion_timestamp`, `_source`, `_source_file`. |

## Silver
| Tabela | Chave | Descrição |
|---|---|---|
| `silver.domicilios_censo` | fonte, variavel_id, categoria, localidade_id, periodo | Domicílios do Censo achatados. `tipo_domicilio` ∈ ocupado, vago, uso_ocasional, outro. `valor` é nulo quando o IBGE retorna símbolo (`-`, `..`, `...`, `X`). |
| `silver.pop_rua` | municipio_codigo, ano_mes | Pessoas em situação de rua no CadÚnico. |
| `silver.catalogo_ibge_classificado` | agregado | Tabelas SIDRA de `catalogo_censo.txt` classificadas por tema com `ai_classify`. `categoria` ∈ moradia_domicilios, populacao_vulneravel, territorio_urbano, demografia_geral, outros; `relevante` = uma das três primeiras. Linhas com `erro` são reclassificadas na próxima execução. Classificação automática: confira antes de usar uma tabela. |

## Gold
| Tabela | Descrição |
|---|---|
| `gold.ocupacao_municipio` | Ocupados, vagos, uso ocasional, total e percentuais por município/ano. |
| `gold.pop_rua_serie` | Série mensal de pessoas em situação de rua. |
| `gold.indicadores_municipio` | Série mensal x estoque do Censo 2022: `vagos_por_pessoa_em_situacao_de_rua`. |
| `gold.nota_analitica_ia` | Nota em texto por município gerada com `ai_query` (`resumo`, `tendencia_pop_rua`, `alertas`, `modelo`, `gerado_em`). Só recebe respostas válidas; se a geração falhar, a nota anterior fica. **Texto gerado por IA: revise antes de publicar.** |

## Monitoramento (AI Functions)
| Tabela | Descrição |
|---|---|
| `monitoramento.ia_execucoes` | Uma linha por execução de etapa de IA: `etapa`, `funcao`, `modelo`, `duracao_s`, `linhas_entrada`, `linhas_erro`, `taxa_erro`, `limite_taxa_erro`, tokens estimados (~4 caracteres/token), `status` (ok, sem_dados, acima_do_limite, falha) e `detalhes` (JSON: distribuição das categorias, mensagens de erro). |
| `monitoramento.ia_catalogo_ibge_lote` | Lote da última execução do `ai_classify`, com o erro de cada linha. |
| `monitoramento.ia_nota_analitica_lote` | Lote da última execução do `ai_query`, com a resposta bruta e o erro de cada linha. |

## Limitações
- O Censo é uma foto de 2022; o CadÚnico é mensal e **subestima** a população em situação de rua (depende de abordagem do poder público).
- "Vago" e "uso ocasional" são categorias distintas do IBGE. Em cidades litorâneas, uso ocasional (veraneio) não equivale a imóvel ocioso.
- Números de tabela SIDRA em `src/ocupacao/config.py` marcados como `validada: False` precisam ser conferidos antes da primeira carga.
- Não carregue dados pessoais (nome de proprietário em cadastro de IPTU, por exemplo): LGPD.
