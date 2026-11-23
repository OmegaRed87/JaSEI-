# Já SEI! · Entrega da 15ª revisão · 2026-11-23.12

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | O filtro de novidades vale na seleção automática da caixa. O pedido de análise completa pelo número inclui processos sem andamento novo. | `CLAUDE.md` | `test_a1_filtro_so_na_selecao_automatica` |
| B1 | O validador comum às minuciosas manual e de fundo exige `pedido` textual preenchido antes de verificar cobertura. A rejeição restaura a análise e os insumos e preserva o estado de continuação. | `jasei/rotinas.py`, `tests/test_revisao_codex_2026_11_23_a.py` (pedido sintético no cenário de continuação válido) | `test_b1_minuciosa_invalida_restaura_analise_insumos_e_continuacao` |
| B2 | A rápida mantém a trava e a validação de publicação. A mesclagem depende de `calculos_entrada.json` presente e regravado durante a tentativa. | `jasei/analise.py` | `test_b2_rapida_so_mescla_com_entrada_regravada` |
| B3 | A validação de publicação e cache da avulsa considera o total conhecido pela coleta para os desenhos, inclusive o cabeçalho de prévia e o intervalo registrado de páginas. Usa identificadores únicos na contagem pela fonte e exige causa para folha indisponível. | `jasei/analise.py`, `sei_relatorio_conferencia.py` | `test_b3_previa_exige_registro_unico_das_folhas_declaradas` |
| B4 | A admissão do Pergunte considera a mediana de custo de `pergunta` antes de iniciar o preparo, com a regra de manhã ainda desativada para essa chamada. | `jasei/pergunte.py` | `test_b4_previsao_da_pergunta_conta_no_teto_diurno` |
| C1 | No caso de vazão externa sem área descrito na revisão, um título de fonte só reforça a classificação quando há evidência no trecho. Posição explícita, PVs e descrição continuam valendo. A ponta rasa no destino identificado conserva a classificação conforme a posição. | `sei_calculos.py`, `VERSAO.txt` | `test_c1_titulo_da_fonte_nao_localiza_o_trecho` |

Os seis testes da tabela estão em `tests/test_revisao_codex_2026_11_23_j.py`. Todos falharam no código anterior e passaram após a correção. A execução das regressões das revisões de 23/11 passou nos 79 testes.

## Conferência do acervo real

Executei `sei_calculos.conferir` em memória sobre todos os 180 arquivos `calculos_entrada.json` de produção e repeti a execução após a edição. Foram 4.105 linhas de rede e zero falhas de seção em cada execução. A comparação ignora os carimbos de versão e horário. A prévia antes da edição identificou os processos `26.18.000001902-6` e `26.18.000002758-4`. A execução após a edição confirmou as mesmas 16 linhas em nove cópias, com 16 pendências adicionais de recobrimento.

| Processo | Cópia | Trecho | Status de recobrimento antes → depois | Classe estimada antes → depois | Carga antes → depois (kN/m) |
|---|---|---|---|---|---|
| 26.18.000002758-4 | caixa/2026-10-20 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-10-20 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000001902-6 | caixa/2026-11-04 | PV63→PV64 | ALERTA → VERIFICAR | PA2 → PA4 | 60,4 → 118,0 |
| 26.18.000001902-6 | caixa/2026-11-06 | PV63→PV64 | ALERTA → VERIFICAR | PA2 → PA4 | 60,4 → 118,0 |
| 26.18.000002758-4 | caixa/2026-11-16 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-16 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-17 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-17 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-18 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-18 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-19 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-19 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-20 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-20 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-23 | SB1-PV1→SB1-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |
| 26.18.000002758-4 | caixa/2026-11-23 | SB2-PV1→SB2-PV2 | ALERTA → VERIFICAR | PA1 → mais que PA4 | — → 325,0 |

- **26.18.000001902-6.** O recobrimento de 0,27 m em PV63→PV64 passa de aviso para pendência. A localização continua desconhecida e o título da fonte sozinho não autoriza retirar a roda rodoviária. O item interno “Classe dos tubos” passa de 44 trechos PA2 e um PA4 para 43 PA2 e dois PA4 pela NBR 8890 e passa a registrar PV63→PV64 acima da classe PA3 da tabela da SEINFRA.
- **26.18.000002758-4.** Os recobrimentos de −1,08 m em SB1-PV1→SB1-PV2 e −0,87 m em SB2-PV1→SB2-PV2 passam de aviso para pendência. A origem da vazão e o título da fonte são insuficientes para localizar esses dois trechos entre PVs. A roda rodoviária passa a entrar na estimativa e a carga fica em 325,0 kN/m em cada linha. O item interno “Classe dos tubos” passa de 35 trechos PA1 para 33 PA1 e dois acima de PA4 pela NBR 8890.

O travessão na coluna de carga indica que o resultado anterior não exibia carga numérica. Os demais itens e seções da conferência permaneceram iguais.

## Suíte completa

Executei `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` com um HOME temporário, o link `sei_coleta` para a cópia de trabalho e um token de teste falso.

| Execução | Total | Passaram | Pulados | Erros | Falhas | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1558 | 1499 | 16 | 42 | 1 | 211,925 s |
| Após a correção | 1564 | 1505 | 16 | 42 | 1 | 215,501 s |

Os 43 resultados abaixo coincidem por nome e tipo nas duas rodadas. A diferença no total vem dos seis testes novos, todos aprovados. Os erros de socket local e os casos de conversão ou recálculo de orçamento já estavam na linha de base.

| Teste | Linha de base | Após a correção |
|---|---|---|
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` | Erro | Erro |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | Erro | Erro |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` | Erro | Erro |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` | Erro | Erro |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | Erro | Erro |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` | Erro | Erro |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` | Erro | Erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | Erro | Erro |

## Riscos residuais

- A classe calculada com tráfego é estimativa para posição desconhecida. A planta e as condições reais de instalação são necessárias para confirmar a classe e o recobrimento aplicáveis.
- A cobertura da avulsa usa os metadados e as declarações disponíveis na coleta. Um documento com a contagem original omitida pode continuar com lacunas invisíveis ao validador.
- O custo previsto no Pergunte é uma estimativa com base no histórico. A admissão continua sujeita à precisão da estimativa e ao consumo simultâneo.

## Revisão (Claude)

- C1 revertido. Nos dados reais, a fonte nomeia o próprio trecho como lançamento («Rede Saída Bacia 1, PV 1 - PV 2 Lançamento», fundo = terreno a jusante, 26.18.000002758-4): tratá-lo como sob a via dava 325 kN/m e tubo «acima de PA4», resultado falso. A inferência pela fonte fica como estava (decisão do revisor). Teste do C1 retirado. Cálculos reais: nenhuma mudança em relação à 2026-11-23.11 (359 entradas).
- A1, B1, B2, B3, B4 aceitos. Suíte: 1563 testes, só a falha conhecida (test_termo_nome_arvore).
