# Entrega das correções da 16ª revisão do Já SEI!

Versão **2026-11-23.13**, na cópia de trabalho `correcoes-revisao-16`, a partir de `7dd4409`.

| Achado | O que foi feito | Arquivos | Teste em `test_revisao_codex_2026_11_23_k.py` |
|---|---|---|---|
| A1 | A avulsa autoriza `calculos_entrada.json` e o registro imediato em `pranchas_conferidas.md`. O comando, a regra e o texto que o robô acrescenta ao pedido concordam. | `.claude/commands/conferir-calculos.md`, `.claude/regras/pranchas.md`, `jasei/analise.py` | `test_a1_avulsa_autoriza_registro_imediato_nos_quatro_perfis` |
| B1 | A consulta lê e envia a conferência e a planilha guardadas. Uma nova extração validada refaz as contas e publica as pendências antes do envio. Se a conferência nova falhar, a tentativa restaura os arquivos anteriores. | `jasei/analise.py` | `test_b1_consulta_guardada_apos_rapida_so_envia`, `test_b1_extracao_nova_publica_e_envia_a_conferencia` |
| B2 | Os escritores usam a mesma trava por unidade e número. A minuciosa rejeitada restaura a análise e os três artefatos de cálculo a partir dos arquivos vigentes antes da tentativa, qualquer que seja o rótulo produzido. | `.claude/commands/analisar-caixa.md`, `jasei/analise.py`, `jasei/rotinas.py`, `sei_caixa.py`, `sei_relatorio_conferencia.py`, `sei_unidades.py` | `test_b2_minuciosa_rejeitada_restaura_analise_e_insumos`, `test_b2_lote_trava_todos_os_alvos_ate_o_carimbo` |
| B3 | Linhas de páginas de texto passam a usar `"tipo": "texto"`. O resumo exclui essas linhas e reconhece o formato legado da regra, com página ou intervalo explícito e título terminado em `(texto)`. A validação usa todas as páginas e o resumo informa a causa de cada prancha indisponível. | `.claude/regras/pranchas.md`, `jasei/analise.py` | `test_b3_texto_cobre_paginas_sem_contar_como_prancha` |

`VERSAO.txt` identifica a entrega. As quatro regressões principais falharam no código original e passaram com as correções. Os testes de B2 das revisões C, D e E foram ajustados à decisão do revisor sobre a restauração sob trava. A comparação de resultados reais é condicionada a alterações em `sei_calculos.py`. O motor está fora do diff e B3 corrige a contagem da mensagem.

## Escritores de `analise.json`

| Escritor | Onde detém a trava |
|---|---|
| Claude na completa, na rápida, na incremental e na minuciosa individual | `analisar_processo_agora`, com `RT.trava_processo` adquirida ali ou nas chamadas já travadas da sequência noturna. |
| Claude na minuciosa de fundo | `minuciosa_de_fundo`, com `RT.trava_processo` durante a chamada e seu término. |
| Claude em novidades, pendentes e triagem inicial | `analisar_lote` trava os processos da lista explícita enviada à chamada e mantém as travas até o carimbo. As travas múltiplas são adquiridas em ordem de número. |
| Carimbo de modelo, hora e metadados por `carimbar_arquivo` | `carimbar_modelo` opera dentro da gravação individual ou de fundo. `carimbar_lote` opera dentro de `analisar_lote`. |
| Registro de minuciosa parcial em `resultado_minuciosa` e restauração em `AnaliseVigente` | Sob a trava da tentativa individual, de fundo ou da avulsa. A restauração também pode ocorrer dentro do ciclo de tentativas de `rodar_claude`. |
| Mesclagem de cálculos por `aplicar_calculos` | Sob `RT.trava_processo`. A publicação individual ou de fundo e a extração avulsa já detêm a trava e passam `processo_travado=True`. |
| Ajuste da contagem em `provavel_resposta` por `alinhar_contagem` | Usa a trava de arquivo compartilhada, pelo número da pasta e pela unidade ativa, durante a leitura e a gravação. |
| Cópia da análise à coleta mais recente por `sei_caixa.copiar_extras` | Usa a mesma trava de arquivo durante a seleção da origem, a decisão pelo mtime e a cópia. A importação de outra unidade grava `analise_anterior.json` e também usa a trava ao copiar os insumos de cálculo. |

`RT.trava_processo` mantém a exclusão entre threads e usa a trava de arquivo em `sei_unidades.trava_processo`, compartilhada com o coletor. O arquivo de trava identifica a unidade e os dígitos do processo.

## Suíte completa

Antes e depois com HOME temporário, o symlink para a cópia de trabalho, o Telegram falso especificado e `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`.

| Execução | Testes | Passaram | Pulados | Erros | Falhas | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1563 | 1504 | 16 | 42 | 1 | 227.637 s |
| Pós-correção | 1569 | 1510 | 16 | 42 | 1 | 204.180 s |

**Zero falhas ou erros novos, por nome e tipo.** Os resultados abaixo ocorreram nas duas execuções.

| Tipo | Nome |
|---|---|
| Erro | `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` |
| Erro | `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` |
| Erro | `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` |
| Erro | `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` |
| Erro | `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` |
| Erro | `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` |
| Erro | `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` |
| Erro | `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` |
| Erro | `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` |
| Erro | `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` |
| Erro | `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` |
| Erro | `test_painel_servico.TestPainelServico.test_convite_invalido_403` |
| Erro | `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` |
| Erro | `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` |
| Erro | `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` |
| Erro | `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` |
| Erro | `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` |
| Erro | `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` |
| Erro | `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` |
| Erro | `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` |
| Erro | `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` |
| Erro | `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` |
| Erro | `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` |
| Erro | `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` |
| Erro | `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` |
| Erro | `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` |
| Erro | `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` |
| Erro | `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` |
| Erro | `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` |
| Erro | `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` |
| Erro | `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` |
| Erro | `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` |
| Erro | `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` |
| Erro | `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` |
| Erro | `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` |
| Erro | `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` |
| Erro | `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` |
| Erro | `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` |
| Erro | `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` |
| Erro | `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` |
| Erro | `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` |
| Erro | `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` |
| Falha | `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` |

## Riscos

- O lote mantém as travas até o carimbo. Uma tarefa ou coleta simultânea do mesmo processo pode esperar pela conclusão do lote ou da análise em curso. O teste verifica exclusão local e entre processos com gravações simuladas.
- A trava de arquivo é cooperativa. Edições diretas dos arquivos ou invocações do Claude fora dos fluxos do robô podem contorná-la.
- Registros novos de páginas de texto dependem do marcador definido no comando. A compatibilidade com entradas antigas cobre o formato prescrito no relatório. A planilha continua registrando a cobertura completa do PDF.
- A validação dos fluxos usou dados sintéticos e envios simulados. A verificação de produção fica com o revisor.

## Revisão (Claude)

- B2 reduzido. A trava em arquivo entre processos (sei_unidades.trava_processo) foi recusada porque faria a varredura (copiar_extras) esperar uma minuciosa inteira, que pode levar horas. Também foram recusados a lista explícita no analisar-caixa (parser novo do _novidades.txt sem teste com dados reais) e as mudanças em sei_caixa.py e alinhar_contagem. A correção adotada é mínima: AnaliseVigente só preserva uma publicação concorrente (triagem/completa/rápida) que tenha "pedido" preenchido; o rascunho da minuciosa sem pedido é sempre restaurado. Nos testes antigos c/e, a publicação concorrente sintética ganhou "pedido". O teste do lote foi retirado.
- A1, B1 e B3 aceitos. sei_calculos.py não mudou. Suíte: só a falha conhecida (test_termo_nome_arvore).
