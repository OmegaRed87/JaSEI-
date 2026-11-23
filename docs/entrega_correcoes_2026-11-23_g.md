# Entrega da 12ª revisão do Já SEI!

23/11/2026 · versão de publicação `2026-11-23.9`

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 · CBR do subleito | O comando e o roteiro separam o CBR original, o do material de troca e o adotado no dimensionamento. O original abaixo de 2% aciona a exigência de 1,00 m. O CBR de troca verifica a qualidade do material e `cbr_dimensionamento` alimenta a inequação de espessura total. Se o CBR original estiver indisponível, a extração registra a lacuna e a conferência emite ALERTA. | `.claude/commands/conferir-calculos.md`, `.claude/roteiros/empreendimento_profunda.md`, `sei_calculos.py` | `test_a1_cbr_original_dispara_um_metro_independentemente_do_dimensionamento` |
| B1 · Publicação concorrente | Registra a identidade de `analise.json` antes da espera pela trava. Sob a trava, relê a análise vigente e lê ou recalcula a conferência. Se a identidade mudar, descarta a aplicação sem sobrescrever pendências, avisos internos ou metadados. Preserva o caminho para chamadores que já detêm a trava. | `jasei/analise.py`, `tests/test_revisao_codex_2026_11_23_f.py` | `test_b1_consulta_descarta_aplicacao_quando_publicacao_troca_analise_e_conferencia` |
| C1 · Volume sem TR de projeto | Usa o TR mínimo como referência quando há Kc e emite ALERTA de suficiência inconclusiva. Se o volume já for insuficiente para o mínimo, emite VERIFICAR com a indicação do TR usado. | `sei_calculos.py`, `tests/test_revisao_codex_2026_11_22_d.py` | `test_c1_volume_sem_tr_so_tem_estimativa_e_deficiencia_no_minimo` |

Os três testes de `tests/test_revisao_codex_2026_11_23_g.py` falharam contra o código anterior e passaram com as correções. O teste de concorrência da 11ª revisão passou a sinalizar a espera pela trava e a verificar que a aplicação antiga foi descartada. O teste anterior sobre a descarga de fundo passou a declarar TR de 20 anos para isolar o efeito da descarga. As reproduções do relatório preservaram a pendência nova e confirmaram a classificação do volume com TR ausente (ALERTA), de 20 anos (OK) e de 50 anos (VERIFICAR).

## Suíte completa

Executada com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, link `sei_coleta` para a cópia de trabalho e configuração falsa de Telegram.

| Execução | Total | Aprovados | Pulados | Erros | Falhas | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1543 | 1484 | 16 | 42 | 1 | 219,307 s |
| Após as correções | 1546 | 1487 | 16 | 42 | 1 | 202,003 s |

Os mesmos 43 testes registraram erro ou falha nas duas execuções, com o mesmo resultado por nome. Os três testes novos passaram. O ambiente registrou erros de permissão em sockets, ausência de arquivos esperados em testes de orçamento e de tipo documental e uma falha no recálculo de fórmulas sem cache.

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

## Riscos

- Extrações antigas de pavimentos podem trazer em `cbr_subleito` o valor adotado após a substituição. Para identificar o CBR original nesses casos, é preciso reextrair os dados das sondagens ou dos ensaios. Em vias com substituição, a verificação de Hm requer o CBR adotado no dimensionamento.
- A proteção de B1 cobre a troca da análise durante a aplicação sob a trava do processo. A identidade é verificada durante a chamada. Quando há entrada de cálculo, a reutilização do cache em disco continua condicionada à data da entrada e à versão das regras.
- Sem TR de projeto, é preciso obter o valor adotado para concluir sobre a suficiência do reservatório. Se também faltar Kc, os 20 anos usados na estimativa são uma premissa de cálculo.
