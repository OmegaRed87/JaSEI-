# Entrega da 21ª revisão do Já SEI!

Versão `2026-11-23.18`, ramo `correcoes-revisao-21`, base `ab4f01f`.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 | A minuta de resposta automática passa o caminho absoluto da lista oficial. O comando usa o campo `tipos_sei` para localizar a lista a partir de qualquer unidade. | `jasei/redacao.py`, `.claude/commands/redigir-documento.md` | `test_a1_lista_oficial_absoluta` |
| B1 | A redação captura a minuta vigente sob a trava do processo. Falha, interrupção ou saída inválida restaura a captura e impede a entrega. A resposta automática com texto vazio e explicação em `alertas` continua informando o motivo ao servidor. | `jasei/redacao.py` | `test_b1_preserva_minuta_apos_falha` |
| B2 | A classificação captura o arquivo vigente sob a trava do processo quando há número, valida o término e exige uma lista válida para os anexos originais na mesma ordem. Se a tentativa falhar, restaura o estado anterior. Na primeira classificação, usa os nomes dos arquivos e avisa o servidor. | `jasei/processo_novo.py` | `test_b2_preserva_classificacao_apos_falha` |
| C1 | A vazão total declarada acima de 105% do limite de pré-ocupação gera VERIFICAR. Quando há cálculo pelo orifício, o item registra a vazão declarada, o limite e a estimativa do orifício. | `sei_calculos.py` | `test_c1_saida_total_declarada_acima_do_limite` |

Os quatro testes de `tests/test_revisao_codex_2026_11_23_p.py` falharam no código original e passaram após as correções. O teste existente que verifica o modelo gravado na minuta passou a simular o executor gravando o JSON em disco e recebendo a captura, como ocorre no fluxo normal. Em simulações locais, também conferi o aviso de texto vazio explicado, a restauração no cancelamento, a primeira classificação pelo nome após falha e o uso do caminho original do anexo após sucesso.

## Conferência das entradas reais

Executei `sei_calculos.conferir` em memória antes e depois, sobre os mesmos 196 arquivos `calculos_entrada.json` localizados na árvore de produção e nas caixas das unidades, deduplicados pelo caminho físico. A comparação excluiu o horário de geração. Em 186 arquivos o resultado foi idêntico. Os dez arquivos com mudança pertencem ao processo abaixo. Em cada um, a única alteração de item repercutiu na contagem por situação e na lista de pendências.

| Processo | Arquivos | Item | Antes | Depois | Motivo |
| --- | ---: | --- | --- | --- | --- |
| 26.18.000003449-1 | 10 | Vazão de saída | **OK** pela descarga estimada de 694,5 L/s, abaixo de 1.867,4 L/s | **VERIFICAR** pela vazão total declarada de 2.950,0 L/s, com limite de 1.867,4 L/s e descarga estimada de 694,5 L/s | A declaração excede o limite em cerca de 58%, acima da tolerância de 5%. A estimativa do orifício, por si só, é insuficiente para confirmar a conformidade da descarga total. |

## Suíte completa

Comando `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com um HOME temporário por execução, link `sei_coleta` para o worktree e configuração fictícia de Telegram.

| Resultado | Linha de base | Após as correções |
| --- | ---: | ---: |
| Total | 1584 | 1588 |
| Passaram | 1525 | 1529 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |

A comparação por nome encontrou os mesmos 43 testes com erro ou falha nas duas execuções.

<details>
<summary>Testes com erro ou falha antes e depois</summary>

| Teste | Linha de base | Após as correções |
| --- | --- | --- |
| `test_acesso_registrado_com_camada_e_unidade (test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade)` | Erro | Erro |
| `test_acha_bdi_errado_e_item_sem_memoria (test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria)` | Erro | Erro |
| `test_apresentacao_arquivo_unico_sem_nomes (test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes)` | Erro | Erro |
| `test_apresentacao_so_administrador (test_painel_servico.TestPainelServico.test_apresentacao_so_administrador)` | Erro | Erro |
| `test_arquivo_falso_token_errado_e_fora_de_ordem (test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem)` | Erro | Erro |
| `test_baixa_com_cookie (test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie)` | Erro | Erro |
| `test_caminho_sem_prefixo_painel_e_tolerado (test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado)` | Erro | Erro |
| `test_codigo_certo_da_cookie_e_errado_401 (test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401)` | Erro | Erro |
| `test_convite_get_nao_consome_e_post_entra (test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra)` | Erro | Erro |
| `test_convite_invalido_403 (test_painel_servico.TestPainelServico.test_convite_invalido_403)` | Erro | Erro |
| `test_cookie_e_cabecalhos (test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos)` | Erro | Erro |
| `test_corpo_grande_413_e_json_invalido_400 (test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400)` | Erro | Erro |
| `test_dados_usam_cache_com_siglas (test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas)` | Erro | Erro |
| `test_diretor_so_a_propria_unidade (test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade)` | Erro | Erro |
| `test_documentos_seguem_os_projetos_marcados (test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados)` | Erro | Erro |
| `test_envio_so_passa_completo_e_guarda_com_nome_padronizado (test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado)` | Erro | Erro |
| `test_erro_ao_montar_dados_500 (test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500)` | Erro | Erro |
| `test_eu_devolve_nome_e_permissoes (test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes)` | Erro | Erro |
| `test_eu_do_convidado_traz_o_papel_com_acento (test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento)` | Erro | Erro |
| `test_formulas_sem_resultado_gravado_sao_recalculadas (test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas)` | Falha | Falha |
| `test_get_autorizar_nao_autoriza_e_post_autoriza (test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza)` | Erro | Erro |
| `test_head_e_503_trazem_cabecalhos (test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos)` | Erro | Erro |
| `test_ip_ignora_cf_e_usa_ultimo_do_xff (test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff)` | Erro | Erro |
| `test_limite_do_pedir_nao_espera (test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera)` | Erro | Erro |
| `test_limite_por_endereco_e_origem_permitida (test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida)` | Erro | Erro |
| `test_link_direto_corpo_grande_413 (test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413)` | Erro | Erro |
| `test_link_direto_get_escapa (test_painel_servico.TestPainelServico.test_link_direto_get_escapa)` | Erro | Erro |
| `test_link_direto_get_nao_consome_e_post_entra (test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra)` | Erro | Erro |
| `test_link_direto_usado_ou_invalido (test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido)` | Erro | Erro |
| `test_matricula_desconhecida_mesma_resposta_nada_enviado (test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado)` | Erro | Erro |
| `test_modelo_usa_o_tipo_termo (test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo)` | Erro | Erro |
| `test_nona_conexao_recebe_503 (test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503)` | Erro | Erro |
| `test_pedir_espera_o_tempo_minimo (test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo)` | Erro | Erro |
| `test_preco_diferente_da_tabela_oficial_do_mes_declarado (test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado)` | Erro | Erro |
| `test_prefeito_recusado_em_comparativo_e_unidade (test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade)` | Erro | Erro |
| `test_requerimento_incompleto_e_recusado_com_a_lista (test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista)` | Erro | Erro |
| `test_resumo_diferente_da_soma_vira_erro (test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro)` | Erro | Erro |
| `test_sair_encerra_sessao (test_painel_servico.TestPainelServico.test_sair_encerra_sessao)` | Erro | Erro |
| `test_sem_sessao_ou_vencida_401 (test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401)` | Erro | Erro |
| `test_servidor_sem_pessoas (test_painel_servico.TestPainelServico.test_servidor_sem_pessoas)` | Erro | Erro |
| `test_sessao_de_9_horas_atras_401_e_cookie_limpo (test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo)` | Erro | Erro |
| `test_sigla_desconhecida_404_e_estatico_fora_da_lista (test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista)` | Erro | Erro |
| `test_teto_pelo_cabecalho_e_sem_ele (test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele)` | Erro | Erro |

</details>

## Riscos e limites

- A restauração usa uma captura em memória. O encerramento abrupto do próprio robô entre a gravação pelo executor e a validação pode deixar uma saída parcial em disco.
- A classificação alternativa usa apenas o nome e a dica dos arquivos. O servidor confere o resultado antes de incluir os anexos.
- Os fluxos de redação e classificação foram exercitados com executor e entrega simulados. Os erros da suíte ligados a sockets, XLSX e ao índice local limitam a verificação dessas integrações no clone.

## Revisão (Claude)

- A1, B1 e C1 aceitos. B2 com ajuste do revisor: a validação não exige mais que o Claude repita o nome exato de cada arquivo; nome e caminho voltam a vir do arquivo real, como antes. Valem a contagem e o tipo SEI de cada item.
- Cálculos reais (395 entradas): muda só 26.18.000003449-1 (20 cópias), com a vazão de saída do reservatório indo de OK para VERIFICAR (2.950 L/s declarados > 1.867 L/s antes da ocupação). Suíte: só a falha conhecida (test_termo_nome_arvore).
