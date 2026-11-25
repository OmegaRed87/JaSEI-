# Entrega da 35ª revisão do Já SEI!

Rodada final de 24/11/2026. Versão `2026-11-23.32`, ramo `correcoes-revisao-35`, base `531806f`. Alterações na cópia de trabalho, sem commit e com o acervo instalado em somente leitura.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 | O pré-parecer da GERCON pode usar texto e imagens já extraídos do DWG. Sem extração, a folha fica como “não verificada”, com o motivo solicitado. Abrir o DWG continua reservado à minuciosa. | `.claude/commands/pre-parecer.md`, `.claude/regras/desenhos_e_imagens.md` | `test_a1_extracoes_dwg_no_pre_parecer` |
| B1 | Incluída a localização `onde`, com escape HTML, nas linhas de falta e de conferência. | `jasei/unidades/gercon.py` | `test_b1_onde_nas_duas_situacoes` |
| C1 | O limite de 8 é aplicado também ao K declarado. Quando a curva fica abaixo do limite por qualquer dos valores, a pendência mostra o declarado e o recalculado disponíveis. Com apenas o declarado, o valor é avaliado pelo mesmo limite. | `sei_calculos.py` | `test_c1_k_declarado_e_recalculado` |
| R26-1 | `SaidaVigente` restaura a saída anterior nas retentativas ou quando a saída não pode ser publicada. Só é publicada uma saída nova, com código zero, sem interrupção e com a lista de sugestões validada. | `jasei/unidades/gercon.py`, `tests/test_revisao_codex_2026_11_23_u.py` | `test_r26_1_so_publica_sugestoes_novas_validas_e_concluidas` |
| R29-1 | O saneador existente remove e-mails, telefones e CPFs do journal e dos eventos exportados, incluindo a lista `ultimas` do download. O dossiê semanal reutiliza os arquivos do ZIP. | `jasei/rotinas.py` | `test_r29_1_contatos_saem_do_zip` |
| R30-1 | A coleta com erro após criar o documento oferece refazer a atualização do SEI. A análise rápida só é oferecida após a coleta bem-sucedida. | `jasei/sei_chrome.py` | `test_r30_1_coleta_falha_oferece_nova_coleta` |
| R32-1 | A releitura conservadora se aplica quando coleta e análise estão no mesmo minuto, inclusive se o horário da análise contém segundos. | `sei_caixa.py` | `test_r32_1_coleta_no_mesmo_minuto_da_analise` |
| R33-1 | Os limites de diâmetro e extensão são conferidos antes da saída antecipada por declividade nula ou negativa. A declividade continua como `VERIFICAR`. | `sei_calculos.py` | `test_r33_1_limites_geometricos_com_declividade_nula` |
| R34-1 | Com zero pendências, a rotina reconcilia a fila sob a trava do escritor, retira as entradas já examinadas e preserva inclusões concorrentes. | `jasei/analise.py` | `test_r34_1_fila_sem_pendencias_preserva_inclusao_concorrente` |

Os nove testes estão em `tests/test_revisao_codex_2026_11_23_ad.py`. Todos reproduziram os achados antes da mudança e passaram depois. O teste existente de preços por categoria SINAPI recebeu apenas o novo argumento no executor simulado, para continuar exercitando a validação com `SaidaVigente`.

## Conferência dos cálculos reais

Foram executadas duas conferências em memória de todos os 202 arquivos `calculos_entrada.json` encontrados no acervo instalado, sem seguir links e sem gravar resultados. As duas execuções tiveram o mesmo conjunto de entradas e nenhuma seção falhou. A comparação desconsiderou o timestamp de geração. As saídas de 194 entradas foram idênticas, e as oito restantes pertenciam ao mesmo processo.

| Processo | Ocorrências | Antes | Depois |
| --- | ---: | --- | --- |
| `26.18.000001902-6` | 16 em oito coletas | `OK`, K recalculado 8,7, mínimo 8 | `VERIFICAR`, K declarado 7,795 e K recalculado 8,666, mínimo 8 |
| `26.18.000001902-6` | 8 em oito coletas | `VERIFICAR`, K recalculado 5,9, mínimo 8 | `VERIFICAR`, K declarado 5,878 e K recalculado 5,875, mínimo 8 |

O acervo confirmou as 16 mudanças de status esperadas. As outras oito ocorrências já estavam em `VERIFICAR` e ganharam o K declarado no texto da pendência, como exige C1. Nenhum outro item da conferência mudou.

## Suíte

`/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` foi executado antes e depois com HOME temporário, link para a cópia de trabalho e configuração fictícia do Telegram.

| Execução | Testes | Aprovados | Pulados | Erros | Falhas |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linha de base | 1.624 | 1.565 | 16 | 42 | 1 |
| Depois | 1.633 | 1.574 | 16 | 42 | 1 |

A comparação por nome qualificado e tipo encontrou zero ocorrências novas e zero removidas. As mesmas 43 ocorrências aparecem nas duas execuções.

<details>
<summary>Nomes comparados nas duas execuções</summary>

```text
ERROR test_baixa_com_cookie (test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie)
ERROR test_teto_pelo_cabecalho_e_sem_ele (test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele)
ERROR test_acha_bdi_errado_e_item_sem_memoria (test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria)
ERROR test_preco_diferente_da_tabela_oficial_do_mes_declarado (test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado)
ERROR test_resumo_diferente_da_soma_vira_erro (test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro)
ERROR test_acesso_registrado_com_camada_e_unidade (test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade)
ERROR test_apresentacao_arquivo_unico_sem_nomes (test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes)
ERROR test_apresentacao_so_administrador (test_painel_servico.TestPainelServico.test_apresentacao_so_administrador)
ERROR test_caminho_sem_prefixo_painel_e_tolerado (test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado)
ERROR test_codigo_certo_da_cookie_e_errado_401 (test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401)
ERROR test_convite_get_nao_consome_e_post_entra (test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra)
ERROR test_convite_invalido_403 (test_painel_servico.TestPainelServico.test_convite_invalido_403)
ERROR test_cookie_e_cabecalhos (test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos)
ERROR test_corpo_grande_413_e_json_invalido_400 (test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400)
ERROR test_dados_usam_cache_com_siglas (test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas)
ERROR test_diretor_so_a_propria_unidade (test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade)
ERROR test_erro_ao_montar_dados_500 (test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500)
ERROR test_eu_devolve_nome_e_permissoes (test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes)
ERROR test_eu_do_convidado_traz_o_papel_com_acento (test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento)
ERROR test_get_autorizar_nao_autoriza_e_post_autoriza (test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza)
ERROR test_head_e_503_trazem_cabecalhos (test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos)
ERROR test_ip_ignora_cf_e_usa_ultimo_do_xff (test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff)
ERROR test_limite_do_pedir_nao_espera (test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera)
ERROR test_link_direto_corpo_grande_413 (test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413)
ERROR test_link_direto_get_escapa (test_painel_servico.TestPainelServico.test_link_direto_get_escapa)
ERROR test_link_direto_get_nao_consome_e_post_entra (test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra)
ERROR test_link_direto_usado_ou_invalido (test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido)
ERROR test_matricula_desconhecida_mesma_resposta_nada_enviado (test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado)
ERROR test_nona_conexao_recebe_503 (test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503)
ERROR test_pedir_espera_o_tempo_minimo (test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo)
ERROR test_prefeito_recusado_em_comparativo_e_unidade (test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade)
ERROR test_sair_encerra_sessao (test_painel_servico.TestPainelServico.test_sair_encerra_sessao)
ERROR test_sem_sessao_ou_vencida_401 (test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401)
ERROR test_servidor_sem_pessoas (test_painel_servico.TestPainelServico.test_servidor_sem_pessoas)
ERROR test_sessao_de_9_horas_atras_401_e_cookie_limpo (test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo)
ERROR test_sigla_desconhecida_404_e_estatico_fora_da_lista (test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista)
ERROR test_arquivo_falso_token_errado_e_fora_de_ordem (test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem)
ERROR test_documentos_seguem_os_projetos_marcados (test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados)
ERROR test_envio_so_passa_completo_e_guarda_com_nome_padronizado (test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado)
ERROR test_limite_por_endereco_e_origem_permitida (test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida)
ERROR test_requerimento_incompleto_e_recusado_com_a_lista (test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista)
ERROR test_modelo_usa_o_tipo_termo (test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo)
FAIL test_formulas_sem_resultado_gravado_sao_recalculadas (test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas)
```

</details>

## Riscos e limites da verificação

- A releitura conservadora pode reexaminar documentos já analisados quando a coleta cair no mesmo minuto.
- O saneador usa padrões de texto. Identificadores numéricos que tenham formato semelhante ao de telefone ou CPF podem ser omitidos da exportação.
- A proteção de publicação vale para novas tentativas de orçamento. Sugestões legadas, gravadas antes da correção, podem ter vindo de uma tentativa interrompida e ainda ser recuperadas pelo reenvio daquela revisão.
- Os testes exercitaram os fluxos com dados fictícios e serviços simulados. A linha de base e a suíte final registraram as mesmas limitações de sockets locais e conversão no LibreOffice, além do erro preexistente no teste de nome de termo.

## Revisão (Claude)
- R30-1: a mensagem de falha da coleta pós-criação também traz o botão do cartão e a orientação de baixar e assinar o documento pelo SEI.
- C1: cmp_calc em 403 entradas reais. Mudaram só as 16 cópias do 26.18.000001902-6: as 2 curvas com K declarado abaixo de 8 passaram de OK para VERIFICAR. A mudança de R33-1 (DN e extensão antes do continue) não alterou nenhum resultado real.
- Rodada final do ciclo (decisão do dono, 24/11): sem revisão 36.
