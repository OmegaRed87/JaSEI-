# Entrega da 4ª revisão do Já SEI! · 22/11/2026

Versão `2026-11-22.6` no ramo `correcoes-revisao-4`, a partir de `aa93f78`. Trabalho local para revisão, sem commit.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | O sufixo da análise autoriza o `analise.json` e as demais saídas exigidas pelo comando, incluindo `calculos_entrada.json` quando exigido. | `jasei/analise.py` | `test_a1_saidas_autorizadas_pelo_comando` |
| A2 | O passo CÁLCULO limita as contas manuais à cobertura que falta no 🧮 e à validação das premissas. As verificações cobertas pelo 🧮 não são refeitas nem duplicadas como 📐. | `.claude/roteiros/empreendimento_profunda.md` | `test_a2_calculo_manual_limitado` |
| B1 | Os dois ramos de `/cota` validam hora e minuto antes de gravar ou calcular a próxima ocorrência. A resposta mostra o formato válido. | `jasei/cota_claude.py` | `test_b1_horario_invalido_preserva_estado` |
| B2 | A cota restaurada e o registro de troca entram na mesma gravação atômica. A retentativa conclui a atualização da conta ativa e da configuração sem rearquivar a cota sob a identidade anterior. A trava cobre as gravações da transição. | `jasei/cota_claude.py` | `test_b2_retomada_preserva_historico_anterior` |
| B3 | A exportação do evento de troca mantém plano e condição de conta conhecida e omite os dois identificadores. | `jasei/rotinas.py` | `test_b3_dossie_sem_identificadores_de_conta` |
| B4 | O teste existente procura a mensagem de PDF entre as chamadas. Um teste próprio confirma a mensagem de anexos e a preservação de um anexo antigo. | `tests/test_revisao_codex_2026_11_22_b.py` | `test_b4_regressao_do_aviso_de_pdf`, `test_b4_aviso_de_anexos` |
| C1 | Apontamentos de bueiros, dissipadores, canais e lençol permanecem na conferência. O filtro de pendências também cobre as falhas dessas seções. | `sei_calculos.py` | `test_c1_avisos_e_falhas_so_para_o_analista` |
| C2 | Sem descarga de fundo, Volume recebe ALERTA e mostra o volume estimado, a vazão anterior à ocupação usada como premissa e a chuva crítica. | `sei_calculos.py` | `test_c2_volume_sem_descarga_inconclusivo` |
| C3 | A área do contorno soma as contribuições com sinal dos segmentos circulares representados por bulges. | `sei_dwg.py` | `test_c3_area_de_contorno_com_arco` |
| C4 | A conferência identifica linhas de serviço pelos seus dados e aponta os brancos de quantidade, unitário, unitário com BDI e parcial com a coordenada da célula. | `sei_orcamento.py` | `test_c4_celulas_obrigatorias_em_branco` |
| C5 | O leitor reconhece o quadro pela quantidade de rótulos. Com quatro blocos, valida os fatores do segundo e do quarto e informa as células oficiais ausentes ou inválidas. | `sei_bdi.py` | `test_c5_quadro_bdi_incompleto` |

As 12 verificações novas estão em `tests/test_revisao_codex_2026_11_22_d.py`. Antes das correções, cada achado falhou no teste correspondente. O teste adicional de aviso de anexos já passava e fixa o comportamento existente.

## Suíte

Execução com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, link para o worktree e configuração fictícia do Telegram em ambas as rodadas.

| Rodada | Total | Passaram | Pulados | Falhas | Erros |
|---|---:|---:|---:|---:|---:|
| Linha de base | 1459 | 1399 | 16 | 2 | 42 |
| Após as correções | 1471 | 1412 | 16 | 1 | 42 |

Nenhuma falha ou erro novo por nome. A única falha resolvida na suíte anterior foi `test_revisao_codex_2026_11_22_b.Programacao.test_pdf_compartilhado_com_estado_ilegivel` (B4). Os 12 testes novos passaram na suíte final.

<details>
<summary>Nomes dos testes com falha ou erro nas duas rodadas</summary>

| Teste | Linha de base | Após as correções |
|---|---|---|
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` | Erro | Erro |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` | Erro | Erro |
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` | Erro | Erro |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` | Erro | Erro |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` | Erro | Erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` | Erro | Erro |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` | Erro | Erro |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` | Erro | Erro |
| `test_revisao_codex_2026_11_22_b.Programacao.test_pdf_compartilhado_com_estado_ilegivel` | Falha | Passou |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` | Erro | Erro |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` | Erro | Erro |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | Erro | Erro |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | Erro | Erro |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` | Erro | Erro |

</details>

## Riscos e limites

- Permanecem 38 erros de sockets locais bloqueados, três erros de planilhas dependentes do LibreOffice, uma falha de recálculo sem cache e um erro por ausência do índice `estado/_tipos_documento.json`.
- B2 cobre interrupções da nova transição. Uma divergência já gravada pela versão anterior não contém dados suficientes para reatribuir automaticamente a cota à conta correta.
- C4 identifica serviços pelos dados de quantidade, preço, código ou unidade. Uma linha sem esses dados pode ter a mesma estrutura de um título de grupo.
- A montagem das instruções e a recuperação da troca foram verificadas com testes locais e dados sintéticos. A execução do Claude e as integrações de produção ficaram fora da validação.

## Revisão (Claude, 22/11/2026)
Testado com arquivos reais da produção (não só com casos sintéticos):
- C4 (orçamento): a regra nova dava 152 avisos falsos de "célula obrigatória em branco" na planilha real da Av. João Leite (R07), nas linhas de título de grupo, que trazem "-" em código e unidade. Corrigido: traço não conta como conteúdo. Agora 29 achados, igual à versão anterior.
- C5 (BDI): a regra nova dava de 2 a 6 alertas falsos por arquivo nos 13 arquivos reais de BDI da unidade (linhas de título e rótulo sem valor) e quebrava com célula vazia em modo read_only (EmptyCell.__eq__). Reescrita: linha sem valor é título; quadro com parte dos valores faltando gera alerta com as células; resultado idêntico ao anterior nos arquivos reais. Teste novo.
- Suíte: 1472 testes, só o erro de ambiente conhecido.
