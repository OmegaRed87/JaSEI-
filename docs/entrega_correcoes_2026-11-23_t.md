# Entrega da 25ª revisão do Já SEI!

Versão `2026-11-23.22`, a partir de `7ff6795`.

| Achado | O que foi feito | Arquivos | Teste em `tests/test_revisao_codex_2026_11_23_t.py` |
|---|---|---|---|
| A1 | Comando e regras agora dizem que a prévia DWG já disponível conta na cobertura da avulsa. Quando for a única fonte, dela se leem os valores e nela se baseia a indicação da fonte. Sem a prévia, registra-se “não verificada” com a observação padronizada. A leitura do arquivo DWG é reservada à minuciosa. A regra de pranchas remete à exceção na avulsa. | `CLAUDE.md`, `.claude/commands/conferir-calculos.md`, `.claude/regras/desenhos_e_imagens.md`, `.claude/regras/pranchas.md` | `test_a1_folha_so_em_dwg_na_avulsa` amplia para as três instruções a verificação do comando feita na 24ª rodada. |
| B1 | O callback `pt:` da revisão carrega o identificador persistido da conclusão. Alterar status ou justificativa, ou reabrir a revisão, invalida o identificador. A validação usa a trava de revisão existente. Ao receber um botão vencido, o robô mostra os modelos da conclusão vigente. | `jasei/redacao.py` | `test_b1_modelo_vence_quando_a_decisao_muda_no_mesmo_cartao` troca uma justificativa por “Mantém” no mesmo cartão, verifica a recusa do botão anterior e usa o modelo vigente. O callback com índice de dois dígitos tem 49 bytes, abaixo do limite de 64. |
| B2 | A correção manual e “Vale como regra” usam a mesma função para acrescentar ao histórico. Uma `threading.Lock` global cobre leitura, atualização e `os.replace` de `aprendizados.md`. | `jasei/analise.py`, `jasei/redacao.py` | `test_b2_correcao_e_regra_preservam_os_dois_aprendizados` sobrepõe uma correção e uma regra de processos fictícios distintos e verifica as duas entradas no histórico. |

## Suíte

As três regressões falharam no código original e passaram no corrigido. Os seis testes da 24ª rodada também passaram no código corrigido.

Comando `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, vínculo `sei_coleta` e Telegram fictício. A primeira execução da linha de base foi encerrada com código 137. Repeti a linha de base com saída detalhada em uma cópia do commit `7ff6795` em `/tmp`, apontando o vínculo dessa execução para a cópia original.

| Execução | Total | Passaram | Falhas | Erros | Ignorados |
|---|---:|---:|---:|---:|---:|
| Linha de base | 1602 | 1543 | 1 | 42 | 16 |
| Após as correções | 1605 | 1546 | 1 | 42 | 16 |

A comparação pelo par categoria e nome qualificado retornou conjuntos idênticos. Nenhuma falha ou erro novo. Os 38 erros de socket, os três erros de geração de planilha, o erro no teste de nome do Termo e a falha de recálculo já estavam na base.

### Falha nas duas execuções

- `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas`

### Erros nas duas execuções

- `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie`
- `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele`
- `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria`
- `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado`
- `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro`
- `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade`
- `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes`
- `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador`
- `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado`
- `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401`
- `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra`
- `test_painel_servico.TestPainelServico.test_convite_invalido_403`
- `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos`
- `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400`
- `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas`
- `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade`
- `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500`
- `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes`
- `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento`
- `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza`
- `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos`
- `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff`
- `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera`
- `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413`
- `test_painel_servico.TestPainelServico.test_link_direto_get_escapa`
- `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra`
- `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido`
- `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado`
- `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503`
- `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo`
- `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade`
- `test_painel_servico.TestPainelServico.test_sair_encerra_sessao`
- `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401`
- `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas`
- `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo`
- `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista`
- `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem`
- `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados`
- `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado`
- `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida`
- `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista`
- `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo`

## Riscos

- A avulsa depende da legibilidade da prévia e da identificação da fonte no registro de valores.
- Botões de modelo da revisão de pendências emitidos antes desta versão vencem no primeiro uso. O robô consulta a revisão vigente e oferece os botões correspondentes.
- A trava dos aprendizados coordena as threads do mesmo processo do robô. Processos independentes têm travas próprias.
