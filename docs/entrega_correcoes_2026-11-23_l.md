# Entrega da 17ª revisão do Já SEI! · 2026-11-23.14

| Achado | O que foi feito | Arquivos | Teste de regressão |
|---|---|---|---|
| A1 | O pedido do robô e o manual autorizam `pranchas_conferidas.md` sempre que o serviço segue a regra de pranchas. O registro fica na pasta do processo ou, no orçamento autônomo, na pasta de trabalho que recebe `sugestoes.json`. | `jasei/analise.py`, `CLAUDE.md` | `test_a1_instrucao_e_manual_autorizam_registro_de_pranchas` cobre pré-parecer e orçamento. |
| A2 | A rápida da GERCON reaproveita a demanda conferida. Reabre a instrução original se o documento novo mudar o objeto ou o escopo. | `unidades/GERCON/perfil.md` | `test_a2_rapida_gercon_reaproveita_demanda_conferida` confere a regra no perfil anexado à rápida. |
| B1 | A consulta reaproveita o par somente se os dois arquivos forem posteriores à entrada integral vigente e tiverem a versão atual do cálculo. Se algum arquivo estiver ausente, ilegível ou desatualizado, gera o par sob a trava existente e publica as duas saídas. A consulta preserva `analise.json`. | `jasei/analise.py` | `test_b1_minuciosa_parcial_atualiza_so_o_par_da_entrada_vigente` cobre CBR sintético de 20% × 1,5%, valida a exigência de substituição de 1,00 m no resumo e no XLSX e verifica a preservação da análise. `test_b1_regenera_par_ao_encontrar_versao_antiga_em_qualquer_saida` cobre cada arquivo. |

A versão da entrega está em `VERSAO.txt`. Os quatro testes em `tests/test_revisao_codex_2026_11_23_l.py` falharam no código original e passaram com as correções.

## Suíte completa

`/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` em dois HOMEs temporários com link para a cópia de trabalho e configuração fictícia.

| Execução | Testes | Aprovados | Pulados | Erros | Falhas | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base (7554f94) | 1568 | 1509 | 16 | 42 | 1 | 212,858 s |
| Depois | 1572 | 1513 | 16 | 42 | 1 | 202,988 s |

Os 43 resultados abaixo coincidiram por nome e tipo. Nenhum erro ou falha nova.

| Teste | Linha de base | Depois |
|---|---|---|
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` | Erro | Erro |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` | Erro | Erro |
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` | Erro | Erro |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` | Erro | Erro |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` | Erro | Erro |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` | Erro | Erro |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` | Erro | Erro |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | Erro | Erro |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` | Erro | Erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |

## Riscos e limites

- A autorização de gravação e a regra da rápida foram verificadas no texto recebido pelo Claude. Os testes usam entradas sintéticas e chamadas simuladas.
- A verificação da planilha lê a versão no resumo sob a trava existente. A gravação do par usa arquivos temporários na pasta do processo para concluir a geração antes de substituir as saídas. Se a regeneração falhar, a consulta avisa e encerra sem anexar o par.
- Os 42 erros preexistentes ocorreram em testes com operações barradas pelo sandbox, XLSX temporário ausente ou metadados locais de tipos de documento ausentes. Também se repetiu a falha preexistente de recálculo de fórmulas sem resultado gravado.
- O cálculo técnico continua na mesma versão de `sei_calculos.py`. A exigência de rodar a conferência antes e depois em todas as entradas reais se aplica a alterações nesse módulo.

## Revisão (Claude)

- A1, A2 e B1 aceitos sem mudança. sei_calculos.py não mudou. Suíte: só a falha conhecida (test_termo_nome_arvore).
