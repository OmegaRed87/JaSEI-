# Já SEI! · Entrega da 18ª revisão

Versão `2026-11-23.15`, sobre a base `40da73f` no ramo `correcoes-revisao-18`.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | Uma linha orienta a gravar os alertas da conferência avulsa na chave `"alertas"` da raiz de `calculos_entrada.json`. | `.claude/commands/conferir-calculos.md` | `test_a1_avulsa_indica_campo_de_alertas_na_raiz` |
| B1 | Medição e revisão processual só anunciam conclusão após saída com código zero, sem interrupção e com um novo objeto JSON gravado. A saída vigente é restaurada em caso de falha, inclusive entre tentativas automáticas. A decisão ocorre sob a trava existente do processo. Na revisão, o contexto segue na instrução e o número identifica a pasta e a trava. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b1_so_publica_saida_nova_valida_de_execucao_bem_sucedida` |
| C1 | Quando o CBR adotado está ausente e os dois valores são conhecidos, Hm usa o menor CBR, com a exceção da troca que eleva o subleito de menos de 8% a pelo menos 8%. Essa troca usa o CBR do material de substituição. O CBR adotado explicitamente tem prioridade. | `sei_calculos.py` | `test_c1_hm_usa_menor_cbr_salvo_troca_valida_ou_adocao_explicita` |

Os três testes em `tests/test_revisao_codex_2026_11_23_m.py` falharam na base e passaram com as correções. A autoconferência de `sei_calculos.py --teste` também passou.

## Conferência do acervo real

Foram conferidas em memória as 190 entradas `calculos_entrada.json` encontradas em `/home/gustavo/sei_coleta`, antes e depois. A comparação confirmou os mesmos caminhos e conteúdos de entrada entre as execuções. Os resultados foram comparados integralmente, excluídos os metadados de versão e horário.

**Processos com resultado alterado: nenhum.** No caso citado no relatório, o item Hm ficou **OK com 39,0 cm exigidos × OK com 39,0 cm exigidos**, para 42,0 cm equivalentes. O CBR original de 10% já era usado e é o menor entre 10% e 11%. Quando o material de troca tem CBR menor fora da exceção, a regressão sintética demonstra o efeito conservador: Hm passa de OK com CBR de 12% a VERIFICAR com CBR de 10%.

## Suíte completa

Comando `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, link `sei_coleta` para a cópia de trabalho e configuração fictícia de Telegram.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Executados | 1572 | 1575 |
| Aprovados | 1513 | 1516 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |

### Ocorrências por nome

| Teste | Linha de base | Depois |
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

A comparação por nome registrou os mesmos erros e a mesma falha nas duas execuções.

## Riscos e limites

- A restauração de B1 protege a saída ao fim de uma tentativa rejeitada. Durante a execução, o comando ainda grava diretamente na pasta do processo. Um leitor que acesse o arquivo fora da trava pode ver uma gravação provisória. O teste cobre a aceitação, a restauração e a entrega com a execução externa simulada.
- C1 pode aumentar a espessura exigida por Hm em entradas futuras cujo material de troca tenha CBR menor que o original. A verificação independente de substituição obrigatória de 1,00 m continua usando o CBR original.
- A suíte teve limitações já presentes na linha de base. Houve bloqueio de sockets pelo sandbox, falhas de geração ou recálculo de planilhas e ausência de `estado/_tipos_documento.json` na cópia de trabalho.

## Revisão (Claude)

- A1, B1 e C1 aceitos. C1 segue a decisão do revisor (menor CBR, sem ALERTA). Cálculos reais: 379 entradas, nenhuma mudança. Suíte: só a falha conhecida (test_termo_nome_arvore).
