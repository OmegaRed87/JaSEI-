# Entrega da 34ª revisão do Já SEI! — 24/11/2026

Versão `2026-11-23.31`.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 | A regra dos recortes explicita que os necessários para preencher `calculos_entrada.json` ficam fora do limite de imagens na completa e na rápida que vira completa, em projeto com cálculos. | `.claude/regras/desenhos_e_imagens.md` | `test_a1_excecao_no_paragrafo_dos_recortes` verifica a exceção no próprio parágrafo dos recortes. |
| B2 | `cota_permite` consulta as leituras vigentes ao dispensar o teto da janela. Com 100% na janela ou na semana, recusa a chamada e informa a hora do reinício. O Diário continua usando essa verificação antes de abrir o subprocesso. | `jasei/cota_claude.py` | `TestLimiteRealDiario` cobre a recusa antes do subprocesso, a liberação com 80%, a expiração dos dois períodos e leituras do plano com reinícios distintos. |

Os testes estão em `tests/test_revisao_codex_2026_11_23_ac.py`. Antes da correção, a verificação de A1 e quatro verificações de B2 falharam. Com a correção, os seis testes passaram.

## Rotina noturna e riscos

O outro chamador explícito de `ignorar_janela=True` está em `jasei/analise.py`, na decisão de tentar novamente após um limite. Ele verifica a cota para um minuto depois do reinício informado. Nessa projeção, uma janela já encerrada libera a verificação da próxima tentativa. Uma leitura semanal de 100% ainda vigente impede a tentativa porque a renovação da janela de 5 h não repõe a cota semanal. A regra de reserva da manhã continua sendo avaliada pela rotina.

A precisão do horário informado depende da leitura registrada e, para a leitura semanal manual, do horário semanal configurado. A leitura só vale no seu período e uma estimativa de consumo de 100% não aciona a nova recusa. A1 foi validado por teste textual.

## Suíte completa

As duas execuções usaram o Python de `/home/gustavo/sei-venv/bin/python`, com HOME temporário e configuração fictícia.

| Execução | Testes | Aprovados | Pulados | Falhas | Erros |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linha de base | 1618 | 1559 | 16 | 1 | 42 |
| Depois | 1624 | 1565 | 16 | 1 | 42 |

Nenhum teste passou a falhar ou dar erro. Os nomes e tipos das ocorrências coincidem.

A linha de base registrou 38 erros de socket por restrição do ambiente, três erros de conversão sem XLSX gerado e um erro por falta de `estado/_tipos_documento.json`. A falha de asserção ocorreu no teste de recálculo de fórmulas sem resultado gravado.

| Teste | Linha de base | Depois |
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
