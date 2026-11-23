# Entrega da 11ª revisão do Já SEI!

23/11/2026 · versão de publicação `2026-11-23.9`

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 · Ligação predial avulsa | A restrição vale para as seções de cálculo. A extração mantém `processo`, as folhas em `pranchas` e os demais campos comuns aplicáveis. | `.claude/commands/conferir-calculos.md` | `test_a1_ligacao_predial_preserva_campos_comuns` |
| A2 · Recobrimento fora da via | Fora da via confirmada, o recobrimento inferior a 1,00 m fica como ATENÇÃO para decisão do analista. A redação e o roteiro mantêm a cobrança de 1,00 m sob a via ou com posição desconhecida e o ALERTA na ponta rasa no lançamento. | `.claude/commands/redigir-documento.md`, `.claude/roteiros/empreendimento_profunda.md` | `test_a2_recobrimento_fora_da_via_fica_a_criterio_do_analista` |
| A3 · NBR da biblioteca | Autoriza citar as NBR do acervo local. A referência à NBR 8890:2020 pode se apoiar no resumo para os itens e tabelas reproduzidos. As demais disposições exigem o texto integral. | `.claude/regras/biblioteca_normas.md` | `test_a3_biblioteca_autoriza_citar_nbr_local` |
| B1 · Teto da janela | Aplica `fracao_janela` à admissão, com leitura válida da mesma janela e consumo posterior do robô. Usa a leitura como piso e considera o custo previsto quando há capacidade medida. Mantém 70% de dia, 90% à noite, o aviso único e a possibilidade de renovar a leitura pela sonda. | `jasei/cota_claude.py` | `test_b1_teto_inclui_consumo_local_e_previsao` |
| B2 · Cálculos e publicação concorrente | Relê e grava a análise sob a trava da unidade e do processo. A mesclagem aplica as pendências de cálculo sobre a análise vigente. Os chamadores que já detêm a trava indicam essa condição. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b2_mescla_rele_analise_publicada_sob_a_trava` |
| C1 · Duração da chuva no HUT | Calcula a duração declarada ajustando o passo em torno de `tc/8`. A chuva de 1.440 min resultou em 26,320 m³/s no caso do relatório. Para duração fora da faixa computável, deixa a comparação inconclusiva e mostra as durações efetivamente calculadas na tabela. | `sei_calculos.py` | `test_c1_hut_calcula_chuva_de_1440_min` |
| C2 · Período de retorno do reservatório | Sem TR adotado identificado, emite ALERTA e usa o mínimo derivado do Kc nas estimativas. | `sei_calculos.py` | `test_c2_reservatorio_sem_tr_adotado_usa_minimo_com_alerta` |
| C3 · Dados pendentes do dissipador | A tabela e os avisos distinguem os tipos adequados dos condicionais. Para cada condicional, indicam os dados que faltam. | `sei_calculos.py` | `test_c3_tabela_dissipador_distingue_vazao_pendente` |
| C4 · Classe de tubo de concreto simples | Preserva PS-2 na coluna da classe declarada. Explica que a comparação de resistência implementada cobre classes PA de concreto armado. | `sei_tubos.py`, `sei_calculos.py` | `test_c4_tubo_simples_preserva_classe_declarada` |

Os nove testes de regressão estão em `tests/test_revisao_codex_2026_11_23_f.py`. Foram executados contra o código original e falharam nos nove achados, com duas subfalhas de A2, uma por documento. Com as correções, os nove passaram.

## Suíte completa

Executada com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, link `sei_coleta` para a cópia de trabalho e configuração falsa de Telegram.

| Execução | Total | Aprovados | Pulados | Erros | Falhas | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1.534 | 1.475 | 16 | 42 | 1 | 223,539 s |
| Após as correções | 1.543 | 1.484 | 16 | 42 | 1 | 205,378 s |

Os mesmos 43 testes deram erro ou falha nas duas execuções, com o mesmo resultado por nome. Os nove testes adicionados passaram na execução final.

| Teste | Linha de base | Após as correções |
|---|---|---|
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` | ERROR | ERROR |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` | ERROR | ERROR |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` | ERROR | ERROR |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | ERROR | ERROR |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | ERROR | ERROR |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` | ERROR | ERROR |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` | ERROR | ERROR |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | ERROR | ERROR |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` | ERROR | ERROR |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` | ERROR | ERROR |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | FAIL | FAIL |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | ERROR | ERROR |

## Riscos e limites

- O teto considera o consumo registrado pelo próprio robô e, quando disponível, a última leitura válida da janela. O uso externo posterior só aparece ao renovar a leitura. Sem capacidade medida, a leitura disponível é o piso para a decisão.
- A proteção da mesclagem usa a trava em memória do robô. Uma publicação que escreva o arquivo por fora dessa trava ainda pode concorrer com a mesclagem.
- A comparação do HUT fica inconclusiva fora da faixa de 1 a 1.440 blocos no passo de referência. A verificação de resistência implementada para tubos de concreto continua restrita às classes PA.
- Os testes de instruções verificam os textos localmente. A suíte mantém as limitações da linha de base, incluindo os testes que dependem de sockets, LibreOffice ou um arquivo de estado ausente.
