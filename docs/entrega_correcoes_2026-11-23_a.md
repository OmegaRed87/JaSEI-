# Correções da 6ª revisão do Já SEI!

Versão `2026-11-23.1` · ramo `correcoes-revisao-6` · base `75822e8`

| Achado | O que foi feito | Arquivos | Teste em `tests/test_revisao_codex_2026_11_23_a.py` |
|---|---|---|---|
| A1 | A minuciosa lê o inventário inteiro e usa a análise anterior para estruturar o resultado. Pode reaproveitar a leitura somente quando a anterior for minuciosa com cobertura integral. Nesse caso, lê por inteiro tudo que entrou depois. O bloco da coleta aplica a regra também quando a análise veio de outra unidade. | `.claude/commands/analisar-minucioso.md`, `.claude/regras/incremental.md`, `.claude/regras/leitura_completa.md`, `.claude/regras/analise_de_outra_unidade.md`, `CLAUDE.md`, `sei_caixa.py` | `test_a1_minuciosa_so_e_incremental_com_cobertura_completa` |
| A2 | Todas as páginas dos digitalizados relevantes e todas as pranchas entram na minuciosa. O preparo de imagens no modo integral percorre todas as páginas disponíveis. A triagem e a completa mantêm seus limites de leitura de imagens. | `.claude/commands/analisar-minucioso.md`, `.claude/regras/desenhos_e_imagens.md`, `jasei/analise.py`, `sei_caixa.py` | `test_a2_todas_as_paginas_do_digitalizado_na_minuciosa` |
| B1 | Fundo, sequência e rotina validam `cobertura` antes de finalizar. O cartão mostra **análise aprofundada parcial** e o evento registra `resultado=parcial`. O estado por unidade e processo dá direito a uma continuação, sujeita à cota. Se a lacuna persistir, avisa o administrador uma vez e suspende novas tentativas automáticas até chegar documento novo ou haver pedido manual. A indisponibilidade justificada permite concluir com a lacuna registrada. | `jasei/analise.py`, `jasei/rotinas.py`, `sei_resumo.py`, `CLAUDE.md`, `.claude/commands/analisar-minucioso.md` | `test_b1_parcial_continua_uma_vez_em_cada_executor` |
| B2 | O executor comum suprime a impressão da resposta da minuciosa. Eventos mantêm os metadados operacionais. O dossiê limpa os campos livres dos eventos históricos da rotina e projeta as mensagens do Python no journal que têm estrutura operacional reconhecida. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b2_executor_comum_e_dossie_omitem_resposta_livre` |
| C1 | Com DN e fundos informados e sem terreno em ambas as pontas, emite ALERTA de recobrimento não verificado. | `sei_calculos.py` | `test_c1_recobrimento_sem_cota_de_terreno_nas_duas_pontas` |
| C2 | Capacidade negativa ou não finita e quantidade negativa ou não inteira emitem ALERTA de dado inválido e deixam o escape por captação sem verificação. A capacidade em m³/s continua convertida para L/s. | `sei_calculos.py` | `test_c2_escape_com_quantidade_ou_capacidade_invalida` |

As asserções existentes em `tests/test_analise_de_outra_unidade.py` e `tests/test_instrucoes_por_unidade.py` acompanham respectivamente a nova instrução da coleta e a inclusão de `cobertura` no modelo JSON.

## Suíte

Descoberta completa com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, HOME temporário, link `sei_coleta` para o worktree e configuração fictícia de Telegram. As seis regressões também foram executadas isoladamente contra a base `75822e8` em uma cópia temporária.

| Execução | Testes | Aprovados | Pulados | Erros | Falhas | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1481 | 1422 | 16 | 42 | 1 | 199,473 s |
| Após as correções | 1487 | 1428 | 16 | 42 | 1 | 205,766 s |

As seis regressões reprovaram na base e passaram após as correções. A comparação por nome e tipo de ocorrência encontrou os mesmos 43 casos nas duas execuções. A lista abaixo registra cada um.

| Nome do teste | Linha de base | Após as correções |
|---|---|---|
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie.test_baixa_com_cookie` | erro | erro |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele.test_teto_pelo_cabecalho_e_sem_ele` | erro | erro |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria.test_acha_bdi_errado_e_item_sem_memoria` | erro | erro |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | erro | erro |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro.test_resumo_diferente_da_soma_vira_erro` | erro | erro |
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade.test_acesso_registrado_com_camada_e_unidade` | erro | erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes.test_apresentacao_arquivo_unico_sem_nomes` | erro | erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador.test_apresentacao_so_administrador` | erro | erro |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado.test_caminho_sem_prefixo_painel_e_tolerado` | erro | erro |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401.test_codigo_certo_da_cookie_e_errado_401` | erro | erro |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra.test_convite_get_nao_consome_e_post_entra` | erro | erro |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403.test_convite_invalido_403` | erro | erro |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos.test_cookie_e_cabecalhos` | erro | erro |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400.test_corpo_grande_413_e_json_invalido_400` | erro | erro |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas.test_dados_usam_cache_com_siglas` | erro | erro |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade.test_diretor_so_a_propria_unidade` | erro | erro |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500.test_erro_ao_montar_dados_500` | erro | erro |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes.test_eu_devolve_nome_e_permissoes` | erro | erro |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento.test_eu_do_convidado_traz_o_papel_com_acento` | erro | erro |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza.test_get_autorizar_nao_autoriza_e_post_autoriza` | erro | erro |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos.test_head_e_503_trazem_cabecalhos` | erro | erro |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff.test_ip_ignora_cf_e_usa_ultimo_do_xff` | erro | erro |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera.test_limite_do_pedir_nao_espera` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413.test_link_direto_corpo_grande_413` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa.test_link_direto_get_escapa` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra.test_link_direto_get_nao_consome_e_post_entra` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido.test_link_direto_usado_ou_invalido` | erro | erro |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado.test_matricula_desconhecida_mesma_resposta_nada_enviado` | erro | erro |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503.test_nona_conexao_recebe_503` | erro | erro |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo.test_pedir_espera_o_tempo_minimo` | erro | erro |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade.test_prefeito_recusado_em_comparativo_e_unidade` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao.test_sair_encerra_sessao` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401.test_sem_sessao_ou_vencida_401` | erro | erro |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas.test_servidor_sem_pessoas` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | erro | erro |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem.test_arquivo_falso_token_errado_e_fora_de_ordem` | erro | erro |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados.test_documentos_seguem_os_projetos_marcados` | erro | erro |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | erro | erro |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida.test_limite_por_endereco_e_origem_permitida` | erro | erro |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista.test_requerimento_incompleto_e_recusado_com_a_lista` | erro | erro |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo.test_modelo_usa_o_tipo_termo` | erro | erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas.test_formulas_sem_resultado_gravado_sao_recalculadas` | falha | falha |

## Riscos e limites da validação

- A cobertura combina a declaração estruturada do modelo com o inventário e os registros de pranchas disponíveis. O código consegue verificar a consistência desses registros. A confirmação de que a leitura foi feita de fato depende da análise.
- Documentos grandes e digitalizados podem exigir mais espaço local e tempo de geração de imagens. A verificação de que uma prévia legada está completa depende do inventário de páginas disponível.
- O journal histórico do Python pode perder mensagens operacionais sem formato reconhecível. Os eventos estruturados preservam código, tempo, tokens e limite quando esses campos já estavam registrados.
- Os fluxos operacionais da minuciosa foram verificados com subprocesso simulado e arquivos sintéticos. A suíte conserva as limitações locais registradas na comparação por nome.

## Ajustes pedidos na revisão

| Ajuste | Implementação | Regressão em `tests/test_revisao_codex_2026_11_23_a.py` |
|---|---|---|
| Corte de memória na rotina | A análise automática detecta o corte, aguarda a recuperação e repete a chamada dentro de `FUNDO_TRAVA`. | `test_revisao_rotina_repete_apos_corte_dentro_da_trava` |
| Journal do dossiê | Preserva mensagens iniciadas por parêntese ou colchete, cabeçalhos e arquivos de traceback, nomes de exceção e formatos fixos do robô e dos coletores. A lista em `jasei/rotinas.py` inclui ações, erros do Telegram, sessão do SEI, coleta, OCR, PDFs, contagens, tempos e etapas. A resposta livre, o texto de ações sem botão e as continuações do registro antigo da minuciosa seguem omitidos. | `test_revisao_journal_preserva_linhas_operacionais` |
| Interrupções na continuação | A continuação passa pela recuperação de corte de memória e de conexão e pela espera do limite na rotina. Com erro ou parada sem novo `analise.json`, a validação devolve erro ao chamador, que mantém o tratamento de limite. O arquivo anterior e o direito à continuação são preservados. | `test_revisao_continuacao_espera_e_repete` e `test_revisao_falhas_sem_gravacao_preservam_continuacao` |
| Indisponibilidade | A cobertura aceita `indisponível` também sem acento e em qualquer combinação de maiúsculas e minúsculas. O comando pede que o motivo comece por `indisponível: ` seguido da causa. As contagens continuam sendo validadas. | `test_revisao_cobertura_aceita_indisponibilidade_e_confere_contagem` |

O arquivo de regressão passou com 11 testes. As chamadas do Claude e as interrupções foram simuladas, com journal e documentos sintéticos.

A suíte completa, com o mesmo comando e um novo HOME temporário, executou 1.492 testes em 196,327 s. Foram 1.433 aprovados, 16 pulados, 42 erros e 1 falha. A comparação por nome e tipo confirmou os mesmos 43 casos da linha de base listados acima, sem novas falhas ou erros.
