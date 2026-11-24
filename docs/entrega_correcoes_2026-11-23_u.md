# Entrega da 26ª revisão do Já SEI!

Versão `2026-11-23.23` · 24/11/2026

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | O manual e o comando agora definem o mesmo estado para o pedido expedido que ainda aguarda resposta. Na reapresentação, a análise registra o resultado e conserva as verificações anteriores ainda válidas. | [CLAUDE.md](../CLAUDE.md), [atualizar-analise.md](../.claude/commands/atualizar-analise.md) | `test_a1_aguardando_reapresentacao` confere o valor no esquema e no comando e a renderização com ⏳ pelo `sei_resumo`. |
| B1 | A validação conserva fonte, mês e categoria do índice. O cartão consulta os dois regimes na categoria validada e encaminha o insumo SINAPI como `SINAPI INS.`. Um código SINAPI presente nas duas categorias fica sem preço e com aviso quando a sugestão omite a categoria. | [sei_montagem.py](../sei_montagem.py), [gercon.py](../jasei/unidades/gercon.py), [sei_orcamento.py](../sei_orcamento.py) | `test_b1_precos_sinapi_da_categoria_validada` cobre os preços no JSON e no cartão, a ambiguidade e a escolha explícita de cada categoria com índice sintético. |

Os dois testes de [regressão](../tests/test_revisao_codex_2026_11_23_u.py) falharam no código de base pelos sintomas relatados e passaram após a correção.

Na conferência somente leitura do índice SINAPI de setembro de 2026, o cartão mostrou o código **45333** com **R$ 178,46 no onerado** e **R$ 178,46 no desonerado**. Um controle sintético da GOINFRA também confirmou que a consulta usa o ramo validado e aplica o desconto de BDI do próprio índice.

## Suíte completa

As duas execuções usaram `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests -v` com HOME temporário, vínculo para a cópia de trabalho e configuração fictícia do Telegram.

| Execução | Total | Passaram | Ignorados | Falhas | Erros |
|---|---:|---:|---:|---:|---:|
| Antes | 1605 | 1546 | 16 | 1 | 42 |
| Depois | 1607 | 1548 | 16 | 1 | 42 |

A comparação por nome e resultado encontrou zero erros ou falhas novos. Os dois testes adicionados passaram. Os testes ignorados coincidiram nas duas execuções.

<details>
<summary>Testes com erro ou falha na linha de base e após a correção</summary>

| Resultado na linha de base | Teste | Após a correção |
|---|---|---|
| ERROR | `test_acesso_registrado_com_camada_e_unidade (test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade)` | mesmo resultado |
| ERROR | `test_acha_bdi_errado_e_item_sem_memoria (test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria)` | mesmo resultado |
| ERROR | `test_apresentacao_arquivo_unico_sem_nomes (test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes)` | mesmo resultado |
| ERROR | `test_apresentacao_so_administrador (test_painel_servico.TestPainelServico.test_apresentacao_so_administrador)` | mesmo resultado |
| ERROR | `test_arquivo_falso_token_errado_e_fora_de_ordem (test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem)` | mesmo resultado |
| ERROR | `test_baixa_com_cookie (test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie)` | mesmo resultado |
| ERROR | `test_caminho_sem_prefixo_painel_e_tolerado (test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado)` | mesmo resultado |
| ERROR | `test_codigo_certo_da_cookie_e_errado_401 (test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401)` | mesmo resultado |
| ERROR | `test_convite_get_nao_consome_e_post_entra (test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra)` | mesmo resultado |
| ERROR | `test_convite_invalido_403 (test_painel_servico.TestPainelServico.test_convite_invalido_403)` | mesmo resultado |
| ERROR | `test_cookie_e_cabecalhos (test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos)` | mesmo resultado |
| ERROR | `test_corpo_grande_413_e_json_invalido_400 (test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400)` | mesmo resultado |
| ERROR | `test_dados_usam_cache_com_siglas (test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas)` | mesmo resultado |
| ERROR | `test_diretor_so_a_propria_unidade (test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade)` | mesmo resultado |
| ERROR | `test_documentos_seguem_os_projetos_marcados (test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados)` | mesmo resultado |
| ERROR | `test_envio_so_passa_completo_e_guarda_com_nome_padronizado (test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado)` | mesmo resultado |
| ERROR | `test_erro_ao_montar_dados_500 (test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500)` | mesmo resultado |
| ERROR | `test_eu_devolve_nome_e_permissoes (test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes)` | mesmo resultado |
| ERROR | `test_eu_do_convidado_traz_o_papel_com_acento (test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento)` | mesmo resultado |
| ERROR | `test_get_autorizar_nao_autoriza_e_post_autoriza (test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza)` | mesmo resultado |
| ERROR | `test_head_e_503_trazem_cabecalhos (test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos)` | mesmo resultado |
| ERROR | `test_ip_ignora_cf_e_usa_ultimo_do_xff (test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff)` | mesmo resultado |
| ERROR | `test_limite_do_pedir_nao_espera (test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera)` | mesmo resultado |
| ERROR | `test_limite_por_endereco_e_origem_permitida (test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida)` | mesmo resultado |
| ERROR | `test_link_direto_corpo_grande_413 (test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413)` | mesmo resultado |
| ERROR | `test_link_direto_get_escapa (test_painel_servico.TestPainelServico.test_link_direto_get_escapa)` | mesmo resultado |
| ERROR | `test_link_direto_get_nao_consome_e_post_entra (test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra)` | mesmo resultado |
| ERROR | `test_link_direto_usado_ou_invalido (test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido)` | mesmo resultado |
| ERROR | `test_matricula_desconhecida_mesma_resposta_nada_enviado (test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado)` | mesmo resultado |
| ERROR | `test_modelo_usa_o_tipo_termo (test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo)` | mesmo resultado |
| ERROR | `test_nona_conexao_recebe_503 (test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503)` | mesmo resultado |
| ERROR | `test_pedir_espera_o_tempo_minimo (test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo)` | mesmo resultado |
| ERROR | `test_preco_diferente_da_tabela_oficial_do_mes_declarado (test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado)` | mesmo resultado |
| ERROR | `test_prefeito_recusado_em_comparativo_e_unidade (test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade)` | mesmo resultado |
| ERROR | `test_requerimento_incompleto_e_recusado_com_a_lista (test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista)` | mesmo resultado |
| ERROR | `test_resumo_diferente_da_soma_vira_erro (test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro)` | mesmo resultado |
| ERROR | `test_sair_encerra_sessao (test_painel_servico.TestPainelServico.test_sair_encerra_sessao)` | mesmo resultado |
| ERROR | `test_sem_sessao_ou_vencida_401 (test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401)` | mesmo resultado |
| ERROR | `test_servidor_sem_pessoas (test_painel_servico.TestPainelServico.test_servidor_sem_pessoas)` | mesmo resultado |
| ERROR | `test_sessao_de_9_horas_atras_401_e_cookie_limpo (test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo)` | mesmo resultado |
| ERROR | `test_sigla_desconhecida_404_e_estatico_fora_da_lista (test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista)` | mesmo resultado |
| ERROR | `test_teto_pelo_cabecalho_e_sem_ele (test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele)` | mesmo resultado |
| FAIL | `test_formulas_sem_resultado_gravado_sao_recalculadas (test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas)` | mesmo resultado |

</details>

## Riscos e limites da verificação

- Cartões reapresentados a partir de JSONs já gravados exibem os preços da geração original. A correção é aplicada quando as sugestões são geradas e validadas.
- A verificação do cartão usou renderização local. A suíte depende, em alguns casos, de sockets locais, conversão ou recálculo de planilhas e do arquivo de estado com os tipos de documento.
