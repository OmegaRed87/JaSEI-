# Entrega da 13ª revisão do Já SEI!

Versão `2026-11-23.10`, no ramo `correcoes-revisao-13`, a partir de `72ec818`.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | O roteiro e a redação aplicam VERIFICAR sob o pavimento confirmado, inclusive na ponta do lançamento. A ponta rasa de lançamento identificado fica em ALERTA quando estiver fora da via ou tiver posição desconhecida. Nos demais trechos com posição desconhecida, a orientação é VERIFICAR. | `.claude/roteiros/empreendimento_profunda.md`, `.claude/commands/redigir-documento.md` | `test_a1_precedencia_do_recobrimento` |
| B1 | A tentativa guarda cópias dos insumos e da planilha sob a trava do processo. Se a tentativa falhar, restaura a entrada, a conferência e a planilha anteriores ou remove os arquivos criados na tentativa. A extração avulsa usa a mesma trava ao gravar a entrada. | `jasei/rotinas.py`, `jasei/analise.py` | `test_b1_restaura_insumos_da_analise` |
| B2 | A minuciosa de fundo inclui o custo previsto ao consultar o teto. Repete a checagem depois do preparo de pranchas e CAD, antes de lançar o subprocesso. | `jasei/rotinas.py` | `test_b2_previsao_impede_lancamento_acima_do_teto` |
| B3 | A conferência JSON preserva as linhas de cobertura por folha. O resumo mostra o total registrado, quantas folhas foram conferidas e o motivo de cada indisponibilidade. O XLSX apresenta os totais e o detalhamento na aba Pranchas. O cache sem cobertura é refeito quando a entrada existe. | `sei_calculos.py`, `jasei/analise.py` | `test_b3_cobertura_no_cache_no_resumo_e_na_planilha` |
| C1 | A regra da ponta do lançamento exige um destino terminal identificado. O PV terminal comum segue a regra geral. O comando de extração pede que o destino comprovado seja identificado em `pv_jus`. O teste legado de lançamento passou a identificar o destino no dado de entrada. | `sei_calculos.py`, `.claude/commands/conferir-calculos.md`, `tests/test_revisao_codex_2026_11_22.py` | `test_c1_pv_terminal_raso_nao_identifica_lancamento` |
| C2 | O leitor interpreta a mantissa completa da notação E antes de procurar a multiplicação por 10. Aceita vírgula ou ponto decimal, expoente sobrescrito e as formas com `×` e `x`. | `sei_calculos.py` | `test_c2_notacao_cientifica_preserva_a_mantissa` |

Os seis testes de regressão estão em `tests/test_revisao_codex_2026_11_23_h.py`. Cada método registrou falha no código original. Na versão corrigida, os seis passaram. `VERSAO.txt` e a versão da conferência foram atualizados para `2026-11-23.10`.

## Suíte completa

`/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` foi executado na cópia de trabalho, com HOME temporário, link `~/sei_coleta` apontando para a cópia e configuração fictícia do Telegram.

| Execução | Total | Aprovados | Pulados | Erros | Falhas | Duração |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1546 | 1487 | 16 | 42 | 1 | 203.165 s |
| Após as correções | 1552 | 1493 | 16 | 42 | 1 | 234.640 s |

A comparação por nome e resultado encontrou os mesmos 42 erros e a mesma falha nas duas execuções. Os erros abrangem 38 testes de socket bloqueado pelo ambiente, três de orçamento sem o XLSX esperado e um de arquivo de estado ausente. A falha é do recálculo de fórmulas em XLSX sem cache.

| Teste | Linha de base | Após as correções |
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

- A restauração em B1 depende de o robô continuar em execução para tratar a interrupção do subprocesso. A captura e o rollback não persistem se o próprio robô cair no meio da tentativa.
- A previsão em B2 depende da estimativa de capacidade da janela já usada pelas demais modalidades. A checagem continua sujeita à folga observada no momento da admissão.
- Conferências antigas sem o JSON de entrada mantêm a cobertura que já estiver no cache. Se o cache também carecer da cobertura, é necessária uma nova extração para preencher as lacunas.
- Uma estrutura de lançamento identificada apenas na planta precisa ser registrada em `pv_jus` na extração para receber a regra específica no cálculo.
