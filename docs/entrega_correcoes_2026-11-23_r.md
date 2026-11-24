# Correções da 23ª revisão do Já SEI!

Versão `2026-11-23.20`, na worktree `correcoes-revisao-23` a partir de `403933e`.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 | A avaliação semanal recebe o caminho absoluto da pasta do dossiê e roda a partir da raiz. A regra de escrita relativa resolve `relatorios/melhorias/` nessa raiz. | [Comando da avaliação](../.claude/commands/avaliar-agentes.md), [analise.py](../jasei/analise.py), [rotinas.py](../jasei/rotinas.py) | `test_a1_avaliacao_usa_raiz_e_argumento_absoluto` |
| B1 | Os botões da revisão e a espera da justificativa carregam 16 caracteres de `pendencias_hash` e um identificador renovado ao reabrir a revisão. A validação compara também o hash inteiro com as pendências da análise publicada. Uma ação vencida mostra a revisão vigente. | [redacao.py](../jasei/redacao.py), [processo_novo.py](../jasei/processo_novo.py) | `test_b1_cartao_e_justificativa_vencidos` |
| B2 | O ID de cada nova minuta ganha um UUID. O caminho usado pelo trabalhador descartado fica exclusivo daquela minuta, inclusive se ele gravar depois do descarte. IDs antigos continuam válidos. | [redacao.py](../jasei/redacao.py) | `test_b2_redacao_descartada_so_limpa_a_propria_minuta` |
| B3 | Ao concluir a revisão, a entrada automática de `correcao.json` é atualizada ou removida quando perde todas as exclusões. As correções registradas pelo servidor são preservadas. | [redacao.py](../jasei/redacao.py) | `test_b3_fechar_revisao_remove_exclusao_revogada` |
| B4 | A avaliação usa `SaidaVigente` para restaurar `sugestoes.json` em caso de falha, interrupção ou saída inválida. Só registra a semana em `feitas` depois de verificar que a execução bem-sucedida gravou um JSON novo com os campos mínimos. | [rotinas.py](../jasei/rotinas.py) | `test_b4_so_publica_e_marca_semana_com_saida_valida` |

As cinco regressões em [test_revisao_codex_2026_11_23_r.py](../tests/test_revisao_codex_2026_11_23_r.py) reproduziram os defeitos no código original e passaram com as correções. O lote das revisões de 23/11 passou com 111 testes, incluindo os três da rodada anterior.

## Suíte completa

As duas execuções usaram `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` com HOME temporário, symlink para a worktree e configuração fictícia do Telegram.

| Execução | Total | Passaram | Pulados | Falhas | Erros |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linha de base | 1591 | 1532 | 16 | 1 | 42 |
| Após as correções | 1596 | 1537 | 16 | 1 | 42 |

A comparação pelo nome qualificado e pelo tipo de ocorrência encontrou os mesmos 43 testes com problema. Nenhuma falha ou erro novo.

Os 38 erros de socket ocorreram por restrição de permissões do ambiente. Três erros de orçamento vieram da ausência do XLSX de conversão e o teste de termo depende da lista oficial de tipos, ausente na worktree. No teste de recálculo via LibreOffice, o valor da célula ficou vazio.

| Teste (módulo e classe por grupo) | Linha de base | Depois |
| --- | --- | --- |
| **`test_baixar_direto.BaixarDiretoTests`** | | |
| `test_baixa_com_cookie` | Erro | Erro |
| `test_teto_pelo_cabecalho_e_sem_ele` | Erro | Erro |
| **`test_orcamento_conferencia.ConferenciaTests`** | | |
| `test_acha_bdi_errado_e_item_sem_memoria` | Erro | Erro |
| `test_preco_diferente_da_tabela_oficial_do_mes_declarado` | Erro | Erro |
| `test_resumo_diferente_da_soma_vira_erro` | Erro | Erro |
| **`test_painel_servico.TestPainelServico`** | | |
| `test_acesso_registrado_com_camada_e_unidade` | Erro | Erro |
| `test_apresentacao_arquivo_unico_sem_nomes` | Erro | Erro |
| `test_apresentacao_so_administrador` | Erro | Erro |
| `test_caminho_sem_prefixo_painel_e_tolerado` | Erro | Erro |
| `test_codigo_certo_da_cookie_e_errado_401` | Erro | Erro |
| `test_convite_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_convite_invalido_403` | Erro | Erro |
| `test_cookie_e_cabecalhos` | Erro | Erro |
| `test_corpo_grande_413_e_json_invalido_400` | Erro | Erro |
| `test_dados_usam_cache_com_siglas` | Erro | Erro |
| `test_diretor_so_a_propria_unidade` | Erro | Erro |
| `test_erro_ao_montar_dados_500` | Erro | Erro |
| `test_eu_devolve_nome_e_permissoes` | Erro | Erro |
| `test_eu_do_convidado_traz_o_papel_com_acento` | Erro | Erro |
| `test_get_autorizar_nao_autoriza_e_post_autoriza` | Erro | Erro |
| `test_head_e_503_trazem_cabecalhos` | Erro | Erro |
| `test_ip_ignora_cf_e_usa_ultimo_do_xff` | Erro | Erro |
| `test_limite_do_pedir_nao_espera` | Erro | Erro |
| `test_link_direto_corpo_grande_413` | Erro | Erro |
| `test_link_direto_get_escapa` | Erro | Erro |
| `test_link_direto_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_link_direto_usado_ou_invalido` | Erro | Erro |
| `test_matricula_desconhecida_mesma_resposta_nada_enviado` | Erro | Erro |
| `test_nona_conexao_recebe_503` | Erro | Erro |
| `test_pedir_espera_o_tempo_minimo` | Erro | Erro |
| `test_prefeito_recusado_em_comparativo_e_unidade` | Erro | Erro |
| `test_sair_encerra_sessao` | Erro | Erro |
| `test_sem_sessao_ou_vencida_401` | Erro | Erro |
| `test_servidor_sem_pessoas` | Erro | Erro |
| `test_sessao_de_9_horas_atras_401_e_cookie_limpo` | Erro | Erro |
| `test_sigla_desconhecida_404_e_estatico_fora_da_lista` | Erro | Erro |
| **`test_portal.PortalTests`** | | |
| `test_arquivo_falso_token_errado_e_fora_de_ordem` | Erro | Erro |
| `test_documentos_seguem_os_projetos_marcados` | Erro | Erro |
| `test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | Erro | Erro |
| `test_limite_por_endereco_e_origem_permitida` | Erro | Erro |
| `test_requerimento_incompleto_e_recusado_com_a_lista` | Erro | Erro |
| **`test_revisao_codex_2026_11_22.TestXlsxSemCache`** | | |
| `test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |
| **`test_termo_nome_arvore.TermoNomeArvoreTests`** | | |
| `test_modelo_usa_o_tipo_termo` | Erro | Erro |

## Riscos e limites

- Botões de revisão enviados antes da atualização serão recusados ao primeiro toque. O robô vai mostrar a revisão vigente com os botões atualizados.
- A validação da avaliação semanal cobre a estrutura mínima do JSON e os tipos usados na entrega. A qualidade do conteúdo continua sujeita à revisão humana. A restauração cobre `sugestoes.json`, que alimenta a entrega automática.
- As chamadas externas dos testes novos foram simuladas. A entrega está na worktree para revisão, sem commit ou implantação.

## Revisão (Claude)

- A1, B1, B3 e B4 aceitos. B2 com ajuste do revisor: o sufixo único do id da minuta ficou com 8 caracteres hex (32 estouravam o limite de 64 bytes do callback_data do Telegram em botões como ask:destino:{mid}, e o cartão não seria enviado). Cartões de pendência antigos passam a responder "revisão venceu" e mostram a vigente. Suíte: só a falha conhecida (test_termo_nome_arvore).
