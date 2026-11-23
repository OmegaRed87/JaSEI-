# Entrega da 14ª revisão do Já SEI!

Versão `2026-11-23.11`. Base `0e31db7`.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | A regra de pranchas define quando abrir a imagem do DWG. Com PDF legível da mesma folha, abre-se o PDF e consulta-se o texto do DWG. Se a folha faltar no PDF ou estiver ilegível, abre-se a imagem do DWG. O roteiro remete a essa regra e mantém uma linha por prancha. | `.claude/regras/pranchas.md`, `.claude/roteiros/empreendimento_profunda.md` | `test_a1_imagem_dwg_tem_uma_regra_de_abertura` |
| B1 | Os dois caminhos de execução da completa exigem saída bem-sucedida e publicação nova com JSON de análise válido. Sob a trava do processo, uma tentativa rejeitada restaura a análise, a entrada e os dois arquivos de conferência. A mesma restauração ocorre antes de uma nova tentativa interna. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b1_restaura_completa_e_calculos_e_exige_publicacao_nova` |
| B2 | A entrada de cálculo declara a abrangência da extração. A avulsa exige cobertura integral da coleta vigente, registra cada folha indisponível com motivo e pede nova extração para cache legado, limitado ou desatualizado. Uma extração interrompida ou sem cobertura válida restaura os arquivos anteriores. | `.claude/commands/conferir-calculos.md`, `jasei/analise.py` | `test_b2_cache_legado_ou_limitado_pede_extracao_integral`, `test_b2_avulsa_publica_duas_folhas_e_so_reusa_coleta_vigente` |
| C1 | A ausência de área afeta a hidráulica. Para recobrimento e carga do tubo, a rotina usa a evidência de localização. Com posição desconhecida, aplica a regra geral de recobrimento e considera tráfego na estimativa de carga. A planilha explicita a premissa da roda de 75 kN. | `sei_calculos.py`, `.claude/commands/conferir-calculos.md` | `test_c1_sem_area_preserva_recobrimento_e_carga_rodoviaria` |

Os testes novos estão em `tests/test_revisao_codex_2026_11_23_i.py`. Os cinco testes falharam na base e passaram na versão corrigida, incluindo o caso de ponta a ponta da avulsa com duas folhas no resumo e na planilha.

## Conferência do acervo para C1

Executei `sei_calculos.conferir` em memória antes e depois, sobre as mesmas 180 entradas reais de `/home/gustavo/sei_coleta` (179 na caixa e uma em backup), em leitura. Comparei as seções, as contagens e as pendências. As duas rodadas tiveram zero falhas de seção. Sete arquivos da caixa, de dois processos, mudaram. As cargas abaixo são estimativas em kN/m e as classes são as estimadas pela NBR 8890.

| Processo | Cópias com mudança | Item | Antes × depois | Por que a mudança está certa |
|---|---:|---|---|---|
| 26.18.000000988-8 | 6 | SM-R3 PV 7 → SM-R3 PV 6 | Recobrimento de 0,73 m, ALERTA → VERIFICAR. Carga 17,3 → 40,6 kN/m. Classe PA1 → PA2. Pendências 30 → 31 por cópia. No aviso interno de classe, PA1 aparece em 34 → 33 trechos e PA2 em 15 → 16. | O trecho liga dois PVs comuns e a entrada não informa posição fora da via. O recobrimento fica abaixo de 1,00 m e a carga passa a incluir tráfego. |
| 24.18.000000718-3 | 1 | Estrutura de saída Bacia 4 → PV 108 | Carga 38,3 → 46,7 kN/m. Classe PA1 → PA2. Pendências 17 → 17. | A estrutura de saída é a origem e o destino é um PV comum. A origem na bacia, por si só, não comprova que o percurso até o PV esteja fora da via. A carga passa a incluir tráfego. |

## Suíte completa

Comando nas duas rodadas: `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`. Usei HOME temporário e configuração fictícia. A primeira execução da base recarregou o módulo de cálculos durante a edição. A comparação abaixo usa a repetição em uma cópia limpa de `0e31db7`, com o link do HOME apontando para essa cópia, e a execução final no worktree corrigido.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Total | 1553 | 1558 |
| Aprovados | 1494 | 1499 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |
| Tempo (s) | 291,387 | 268,302 |

Nenhuma falha ou erro novo. A comparação por nome inclui os resultados abaixo.

| Teste | Linha de base | Depois |
|---|---|---|
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie.test_baixa_com_cookie` | Erro | Erro |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele.test_teto_pelo_cabecalho_e_sem_ele` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria.test_acha_bdi_errado_e_item_sem_memoria` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro.test_resumo_diferente_da_soma_vira_erro` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade.test_acesso_registrado_com_camada_e_unidade` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes.test_apresentacao_arquivo_unico_sem_nomes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador.test_apresentacao_so_administrador` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado.test_caminho_sem_prefixo_painel_e_tolerado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401.test_codigo_certo_da_cookie_e_errado_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra.test_convite_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403.test_convite_invalido_403` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos.test_cookie_e_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400.test_corpo_grande_413_e_json_invalido_400` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas.test_dados_usam_cache_com_siglas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade.test_diretor_so_a_propria_unidade` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500.test_erro_ao_montar_dados_500` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes.test_eu_devolve_nome_e_permissoes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento.test_eu_do_convidado_traz_o_papel_com_acento` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza.test_get_autorizar_nao_autoriza_e_post_autoriza` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos.test_head_e_503_trazem_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff.test_ip_ignora_cf_e_usa_ultimo_do_xff` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera.test_limite_do_pedir_nao_espera` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413.test_link_direto_corpo_grande_413` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa.test_link_direto_get_escapa` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra.test_link_direto_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido.test_link_direto_usado_ou_invalido` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado.test_matricula_desconhecida_mesma_resposta_nada_enviado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503.test_nona_conexao_recebe_503` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo.test_pedir_espera_o_tempo_minimo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade.test_prefeito_recusado_em_comparativo_e_unidade` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao.test_sair_encerra_sessao` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401.test_sem_sessao_ou_vencida_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas.test_servidor_sem_pessoas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | Erro | Erro |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem.test_arquivo_falso_token_errado_e_fora_de_ordem` | Erro | Erro |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados.test_documentos_seguem_os_projetos_marcados` | Erro | Erro |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | Erro | Erro |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida.test_limite_por_endereco_e_origem_permitida` | Erro | Erro |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista.test_requerimento_incompleto_e_recusado_com_a_lista` | Erro | Erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo.test_modelo_usa_o_tipo_termo` | Erro | Erro |

## Riscos e limites da validação

- Uma coleta mais recente invalida a cobertura integral anterior. A primeira avulsa depois da atualização pode exigir o custo e o tempo de uma extração completa. Quando o total real de folhas não consta da coleta ou do carimbo, identificar folhas ausentes depende da leitura feita na extração.
- A carga com tráfego é uma estimativa conservadora até a planta confirmar a posição. O caso de ponta em lançamento identificado continua sendo avaliado pela regra específica de lançamento. A faixa de incerteza de até 2 cm pela espessura estimada da parede continua na regra geral.
- A execução do Claude e a entrega de mensagens foram simuladas nos testes da revisão.
