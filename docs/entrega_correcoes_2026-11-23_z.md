# Entrega da 31ª revisão do Já SEI!

Revisão de 24/11/2026 sobre `604255e`, no ramo `correcoes-revisao-31`. Versão `2026-11-23.28` em `VERSAO.txt`.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | Restringi a pesquisa de novos relacionados ao serviço minuciosa. A rápida e a completa incrementais preservam os vínculos confirmados que continuam válidos. As instruções do campo opcional remetem à mesma regra. | `CLAUDE.md`, `.claude/regras/incremental.md` | `test_a1_incremental_preserva_relacionados_confirmados` |
| B1 | Incluí a análise publicada na pasta de destino entre as fontes de `analise_anterior.json`. A seleção usa `analisado_em`, com `mtime` como alternativa e desempate. A cópia protege contra o mesmo arquivo e o cabeçalho usa os documentos e andamentos da coleta da base escolhida. | `sei_caixa.py` | `test_b1_segunda_coleta_do_dia_usa_analise_publicada_e_sua_coleta` |
| C1 | Após fundir as estacas coincidentes, emiti um `ALERTA` por lado declarado que ficou com área faltante, quando há pelo menos duas seções e a fusão é compatível. O volume recalculado fica em branco e o diagnóstico existente cobre seções conflitantes. | `sei_calculos.py` | `test_c1_alerta_por_volume_declarado_sem_areas` |

Os três testes estão em [`tests/test_revisao_codex_2026_11_23_z.py`](../tests/test_revisao_codex_2026_11_23_z.py). Todos falharam por asserção no código de `604255e` e passaram após as correções. O teste de B1 executa apenas o bloco local de cópia e montagem de novidades com arquivos sintéticos. Ele confirma a análise de hoje e, quando ela falta, confirma que a ART volta a aparecer como novidade em relação à análise de ontem. O teste de C1 cobre os dois lados, o cálculo de 60 m³ após uma fusão compatível e o diagnóstico de conflito.

## Conferência do acervo

Executei `sei_calculos.conferir` antes e depois para os 202 arquivos `calculos_entrada.json` encontrados sob `/home/gustavo/sei_coleta`, em leitura. Comparei o conteúdo das entradas por SHA-256 e os resultados completos retornados pela função, excluindo os campos de versão e horário de geração. As 202 entradas tinham o mesmo conteúdo em ambas as execuções e nenhuma seção falhou.

Só mudou o processo **26.18.000001902-6**, nestas oito cópias de conteúdo idêntico, em caminhos relativos à raiz de produção.

- `caixa/2026-11-13/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-16/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-17/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-18/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-19/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-20/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-23/26_18_000001902-6/calculos_entrada.json`
- `caixa/2026-11-24/26_18_000001902-6/calculos_entrada.json`

Cada cópia ganhou dois alertas de terraplenagem, um de corte e um de aterro, com a via e a mensagem “faltam as áreas das seções para conferir o volume declarado”. A contagem de alertas subiu em dois por cópia. A comparação confirmou igualdade dos demais campos, inclusive os volumes recalculados em branco e as pendências.

## Suíte completa

Ambas as execuções usaram `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, link `~/sei_coleta` para a cópia de trabalho e configuração fictícia de Telegram.

| Execução | Total | Passaram | Falhas | Erros | Pulados |
|---|---:|---:|---:|---:|---:|
| Linha de base | 1612 | 1553 | 1 | 42 | 16 |
| Após as correções | 1615 | 1556 | 1 | 42 | 16 |

A comparação por nome e tipo encontrou **zero ocorrências novas**. As duas execuções tiveram 38 erros de socket bloqueado pelo sandbox, três erros de XLSX de orçamento sem saída do LibreOffice, um erro pela ausência de `estado/_tipos_documento.json` e uma falha de asserção no recálculo de fórmula sem cache.

<details>
<summary>Falhas e erros presentes nas duas execuções, por nome</summary>

- Erro em `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade`
- Erro em `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria`
- Erro em `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes`
- Erro em `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador`
- Erro em `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem`
- Erro em `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie`
- Erro em `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado`
- Erro em `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401`
- Erro em `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra`
- Erro em `test_painel_servico.TestPainelServico.test_convite_invalido_403`
- Erro em `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos`
- Erro em `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400`
- Erro em `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas`
- Erro em `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade`
- Erro em `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados`
- Erro em `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado`
- Erro em `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500`
- Erro em `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes`
- Erro em `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento`
- Erro em `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza`
- Erro em `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos`
- Erro em `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff`
- Erro em `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera`
- Erro em `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida`
- Erro em `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413`
- Erro em `test_painel_servico.TestPainelServico.test_link_direto_get_escapa`
- Erro em `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra`
- Erro em `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido`
- Erro em `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado`
- Erro em `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo`
- Erro em `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503`
- Erro em `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo`
- Erro em `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado`
- Erro em `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade`
- Erro em `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista`
- Erro em `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro`
- Erro em `test_painel_servico.TestPainelServico.test_sair_encerra_sessao`
- Erro em `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401`
- Erro em `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas`
- Erro em `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo`
- Erro em `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista`
- Erro em `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele`
- Falha em `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas`

</details>

## Riscos e limites

- A1 foi verificado por teste de texto. A aplicação das instruções pelo Claude fica para a revisão.
- B1 usa o `dados.json` da pasta de origem. Se esse arquivo estiver ausente, ilegível ou tiver horário de coleta posterior ao da análise, o cabeçalho lista conservadoramente os documentos atuais e os andamentos até o limite existente de 30. Isso pode levar à releitura de documentos. A detecção de coleta posterior depende da precisão dos horários disponíveis.
- C1 torna explícita a lacuna de insumos. Os volumes só podem ser conferidos quando houver dados de área suficientes e seções compatíveis.

## Revisão (Claude)
- B1: conferido que o dados.json da coleta atual só é gravado depois da cópia. As novidades comparam com a coleta anterior do mesmo dia. Na dúvida, tudo entra como novo, o que custa mais leitura mas não perde nada.
- C1: cmp_calc em 403 entradas reais. Mudaram só as 16 cópias do 26.18.000001902-6, cada uma com +2 ALERTA (volumes de corte e aterro sem áreas). Os demais resultados ficaram iguais.
