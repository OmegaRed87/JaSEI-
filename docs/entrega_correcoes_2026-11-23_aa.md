# Entrega da 32ª revisão do Já SEI!

24/11/2026 · versão `2026-11-23.29` · base `b0d0512`

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | A rápida manda gravar a entrada de cálculos com a coleta limitada quando passa de triagem a completa em projeto com cálculos. A instrução montada dá a mesma autorização de saída da completa individual. | `.claude/commands/atualizar-analise.md`, `jasei/analise.py` | `test_a1_rapida_autoriza_entrada_de_calculos_apos_triagem` |
| C1 | A falta de vazão é propagada a jusante e o alerta identifica os afluentes. Q recalculada, lâmina e velocidade ficam inconclusivas. Geometria, capacidade plena e Q declarada continuam disponíveis. Zero explícito continua sendo contribuição conhecida. | `sei_calculos.py` | `test_c1_propaga_vazao_desconhecida_e_respeita_zero_explicito` |

Os dois testes em `tests/test_revisao_codex_2026_11_23_aa.py` reproduzem os achados no código antigo. A versão da entrega está em `VERSAO.txt`.

## Conferência do acervo real

Executei `sei_calculos.conferir()` em memória antes e depois sobre os 202 arquivos `calculos_entrada.json` encontrados na árvore de produção, dos quais 201 em `caixa/`. Comparei os resultados ignorando os metadados de versão e horário. Houve zero falhas de seção. Os 4.009 itens `VERIFICAR` coincidiram integralmente, por arquivo e seção, incluindo o conteúdo e a multiplicidade.

O processo **26.18.000002874-2** foi o único com mudança, nas duas cópias abaixo. Todas as mudanças foram na seção de rede. Cada valor com seta mostra antes → depois.

| Cópia em `caixa/` | Trecho DN 600 | Q norma (L/s) | Q recalculada com parâmetros do projeto (L/s) | h/D (%) | V (m/s) | Q declarada / plena (L/s), nas duas versões |
|---|---|---|---|---|---|---|
| 2026-11-23 | PV-01→PV-02 | 246,0 → não calculado | 246,0 → não calculado | 34,0 → não calculado | 2,90 → não calculado | 246,32 / 989,6 |
| 2026-11-23 | PV-02→PV-EXISTENTE 01 | 380,5 → não calculado | 380,6 → não calculado | 42,9 → não calculado | 3,29 → não calculado | 382,72 / 996,3 |
| 2026-11-24 | PV-01→PV-02 | 246,0 → não calculado | 246,0 → não calculado | 34,0 → não calculado | 2,90 → não calculado | 246,32 / 989,6 |
| 2026-11-24 | PV-02→PV-EXISTENTE 01 | 380,5 → não calculado | 380,6 → não calculado | 42,9 → não calculado | 3,29 → não calculado | 382,72 / 996,3 |

Nas duas cópias, o primeiro trecho recebe `BLD-2→PV-01` sem vazão conhecida. O segundo recebe a lacuna do primeiro trecho e também as dos ramais `BLD-3→PV-02` e `BLD-4→PV-02`. Os alertas apontam essas ligações. As áreas disponíveis sustentam uma conta parcial, então a vazão total, a lâmina e a velocidade ficam inconclusivas. A capacidade plena continua calculável pela geometria, declividade e rugosidade.

## Suíte completa

Com o Python de `/home/gustavo/sei-venv/bin/python`, executei `-m unittest discover -s tests` usando HOME temporário, link para a cópia de trabalho e configuração fictícia do Telegram. Na execução dirigida anterior às mudanças, A1 falhou pela falta de autorização e C1 pela Q parcial de 17,4 L/s publicada como total. Os dois testes passaram após as mudanças.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Testes executados | 1.615 | 1.617 |
| Passaram | 1.556 | 1.558 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas de asserção | 1 | 1 |

A comparação por nome e tipo de ocorrência confirmou zero falhas ou erros novos. Os 42 erros incluem 38 bloqueios de socket, três conversões de orçamento sem XLSX produzido e a ausência de `estado/_tipos_documento.json`. A falha de asserção é do recálculo de fórmula. A conferência interna `sei_calculos.py --teste` também passou.

| Nome do teste | Linha de base | Depois |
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
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | Erro | Erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |

## Riscos residuais

- A1 foi validado pela montagem local da instrução. A extração depende da leitura dos documentos e o cálculo automático continua condicionado à alteração de `calculos_entrada.json`.
- C1 pode deixar resultados inconclusivos em redes com contribuições comprovadas no projeto e ausentes da extração. O alerta aponta os afluentes a conferir e a Q declarada permanece disponível.
- As limitações de ambiente registradas na linha de base afetam a cobertura da suíte.
