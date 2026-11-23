# Entrega da 5ª revisão do Já SEI!

Versão `2026-11-22.7`, no ramo `correcoes-revisao-5`, sobre o commit `8246958`. Alterações locais para revisão.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | Na análise completa, a extração abre só as pranchas e os quadros com dados necessários ao JSON, registra as folhas abertas e aponta a conferência integral ainda pendente. A conferência de cálculos e a minuciosa mantêm o exame integral. | `.claude/commands/analisar-processo.md`, `.claude/commands/conferir-calculos.md`, `.claude/regras/pranchas.md` | `test_a1_pranchas_na_analise_completa` |
| B1 | A minuciosa em sequência aplica a pausa semanal, o bloqueio até o reinício e o teto da janela antes do subprocesso. Quando bloqueada, retorna `reservada` e informa o motivo no painel. | `jasei/rotinas.py` | `test_b1_minuciosa_respeita_pausa_e_reinicio` |
| B2 | A fila do Pergunte revalida os bloqueios no despacho e avisa o chat de quem enviou a pergunta. A cota é conferida antes de preparar a consulta. | `jasei/pergunte.py` | `test_b2_fila_revalida_pausa_no_chat_do_remetente` |
| B3 | A minuciosa registra código e metadados operacionais. A exportação saneia eventos e linhas históricas de journal antes de montar o ZIP e o resumo. | `jasei/rotinas.py` | `test_b3_dossie_omite_saida_historica_em_todos_os_arquivos`, `test_b3_minuciosa_registra_codigo_sem_saida_livre` |
| C1 | Calcula o recobrimento da ponta com cotas conhecidas, identifica a outra como não verificada e exibe o recobrimento parcial em coluna própria. Preserva ALERTA no lançamento e VERIFICAR sob a via. | `sei_calculos.py` | `test_c1_recobrimento_parcial_em_ambas_as_pontas` |
| C2 | Normaliza a espessura de substituição para cm, inclusive `"1 m"` e `"1,00 m"` como 100 cm. Aplica a substituição mínima obrigatória de 100 cm do DNER 667 para CBR inferior a 2%. | `sei_calculos.py` | `test_c2_dner_normaliza_espessura_e_exige_um_metro` |
| C3 | Normaliza a capacidade de cada boca de lobo para L/s. Com duas bocas de 60 L/s, o caso reproduzido dá o mesmo escape de 1.268,1 L/s nas duas unidades de entrada. | `sei_calculos.py` | `test_c3_sarjeta_normaliza_capacidade_e_escape` |
| C4 | Valida vazão, geometria, rugosidade e declividade antes de Manning. Para vazão negativa, emite ALERTA interno e omite o resultado hidráulico do canal. | `sei_calculos.py` | `test_c4_canal_invalido_sem_resultado_hidraulico` |

As nove regressões em `tests/test_revisao_codex_2026_11_22_e.py` falharam no código original e passaram no corrigido.

## Suíte completa

Comando `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, em dois HOMEs temporários com link `sei_coleta` para esta árvore de trabalho e configuração fictícia de Telegram. A primeira tentativa de referência usou um caminho de configuração incorreto e foi descartada. A linha de base abaixo usou o caminho esperado pelo aplicativo.

| Execução | Testes | Aprovados | Pulados | Falhas | Erros | Tempo (s) |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1472 | 1413 | 16 | 1 | 42 | 215.449 |
| Depois | 1481 | 1422 | 16 | 1 | 42 | 217.995 |

Nenhuma falha ou erro novo por nome. As duas execuções apresentaram a mesma falha de recálculo de XLSX sem cache e os mesmos 42 erros, associados a sockets bloqueados pelo sandbox, conversão de orçamento sem XLSX e ausência de `estado/_tipos_documento.json`.

| Teste | Linha de base | Depois |
|---|---|---|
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

## Riscos e limites da verificação

- A regra de pranchas foi verificada por teste estático dos comandos. A interpretação em uma execução real do Claude fica para revisão.
- O journal histórico separa a saída antiga em linhas e não identifica onde termina cada resposta. Depois de um cabeçalho antigo, a limpeza pode omitir linhas operacionais do mesmo emissor dentro dos 400 caracteres que a rotina imprimia. Os eventos estruturados mantêm o código, o resultado, o tempo e os demais metadados disponíveis.
- Nos trechos com uma ponta sem cotas, o recobrimento parcial comprova apenas a condição da ponta conhecida. A estimativa de extensão abaixo do mínimo e a classe do tubo continuam a exigir dados das duas pontas.
- As correções técnicas atuam no JSON de entrada e na saída da conferência. O gatilho para repetir verificações nos modelos de orçamento, nas tabelas reais de BDI ou em DXF não se aplica a este diff.
