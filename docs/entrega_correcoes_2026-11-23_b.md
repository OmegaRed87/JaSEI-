# Entrega da 7ª revisão do Já SEI!

Versão `2026-11-23.2`, no ramo `correcoes-revisao-7`, a partir de `d062070`. As 13 regressões foram executadas contra o código anterior e o corrigido. Cada uma falhou no anterior e passou no corrigido.

| Achado | O que foi feito | Arquivos | Teste em `tests/test_revisao_codex_2026_11_23_b.py` |
|---|---|---|---|
| A1 | A minuciosa de outra unidade exige leitura integral, com exceção restrita à minuciosa anterior com cobertura completa. Registra profundidade minuciosa e descreve a leitura efetivamente reaproveitada. | `.claude/regras/analise_de_outra_unidade.md` | `test_a1_minuciosa_de_outra_unidade` |
| A2 | A conformidade da minuta usa o artigo e o modelo do perfil ativo. Os exemplos e modelos da GEREST ficam restritos à GEREST. | `.claude/commands/redigir-documento.md` | `test_a2_conformidade_da_minuta_segue_perfil` |
| B1 | A fila guarda processo, unidade e chat. A unidade e o processo identificam duplicatas. Análise, eventos e entrega usam o contexto do pedido, com restauração da unidade, do chat e do nome da tarefa da rotina ao sair. A escolha manual de Opus também é por unidade e processo. | `jasei/analise.py`, `jasei/roteador.py`, `jasei/rotinas.py` | `test_b1_fila_preserva_unidade_e_chat` |
| B2 | Saída zero sem gravação nova válida é erro operacional. A análise anterior e o estado da continuação são preservados. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b2_saida_zero_sem_nova_gravacao_preserva_analise_e_estado` |
| B3 | A minuciosa guarda os bytes e os metadados da análise vigente antes da chamada. Em queda, parada, corte ou limite, repõe a análise e preserva a continuação. A restauração precede as retentativas internas e também ocorre se a publicação do estado falhar. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b3_rascunhos_interrompidos_sao_descartados` |
| B4 | O motivo deve começar por `indisponível:` ou `indisponivel:`, sem distinção de maiúsculas, e ter uma causa preenchida. | `CLAUDE.md`, `jasei/rotinas.py` | `test_b4_motivo_exige_prefixo_e_causa` |
| B5 | A verificação usa os totais declarados, o intervalo do PDF ou os marcadores contra a fonte efetiva. A instrução de análise recebe a lista dos anexos que continuam com páginas faltando. | `sei_caixa.py`, `jasei/analise.py` | `test_b5_previa_cortada_pelo_total_explicito` |
| B6 | O preparo integral gera quatro quadrantes por folha grande e publica os nomes associados à vista e à folha de origem. Retoma pelos arquivos existentes e libera a memória do MuPDF a cada página. | `sei_caixa.py`, `.claude/regras/pranchas.md` | `test_b6_quadrantes_por_folha_grande` |
| B7 | O filtro reconhece formatos operacionais conhecidos. Após uma resposta legada da minuciosa, volta a exportar na próxima linha operacional do mesmo emissor. | `jasei/rotinas.py` | `test_b7_journal_preserva_evento_apos_resposta_antiga` |
| B8 | O segundo preparo reconcilia o original do cache quando ele acrescenta páginas, atualiza o inventário e renderiza a partir do original. | `sei_caixa.py` | `test_b8_segundo_preparo_usa_original_recuperado` |
| C1 | O OK agregado exige DN positivo e vazão não negativa, ambos finitos e dentro dos limites. Critérios avaliáveis e dados faltantes continuam registrados internamente. | `sei_calculos.py` | `test_c1_ok_agregado_exige_dn_e_q_validos` |
| C2 | A nota de serviço e as camadas da seção tipo usam espessura normalizada para centímetros. Número sem sufixo vale cm. | `sei_calculos.py` | `test_c2_espessuras_normalizadas_para_cm` |
| C3 | No ponto baixo, captação desconhecida pede confirmação da existente ou projetada. Captação declarada ausente mantém a exigência de locação. Captação confirmada recebe OK. | `sei_calculos.py` | `test_c3_captacao_ausente_no_inventario_pede_confirmacao` |
| Tela da sequência | A mensagem informa que a sequência respeita a pausa semanal. | `jasei/rotinas.py` | Conferência do texto com a regra de cota usada pela sequência. |

## Suíte completa

Execução com `HOME` temporário, link para a worktree, configuração fictícia e `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`. Na regressão anterior, o teste de cobertura foi atualizado para o prefixo agora exigido e o teste de preservação passou a capturar a análise pelo mesmo mecanismo usado em execução.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Executados | 1492 | 1505 |
| Aprovados | 1433 | 1446 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |
| Tempo (s) | 232.336 | 196.836 |

Nenhuma falha ou erro novo. A comparação por nome encontrou os mesmos 43 resultados e a mesma classificação antes e depois. As ocorrências de ambiente incluem restrição de sockets, arquivos que dependem da saída do LibreOffice e ausência do inventário local de tipos de documento.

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
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | Erro | Erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |

## Riscos e limites da verificação

- A restauração protege contra a interrupção da chamada ao Claude enquanto o robô continua ativo. O arquivo de saída ainda fica no caminho publicado durante a chamada. Uma leitura concorrente pode observar um rascunho antes da restauração, e encerrar o próprio robô abruptamente elimina a cópia mantida em memória.
- Cada folha grande pode acrescentar quatro PNGs. Os testes locais verificaram quantidade, associação por folha, retomada e troca de fonte com PDFs sintéticos. Pico de memória, tempo e ocupação em disco no Raspberry Pi ficaram sem medição.
- O filtro de journal legado reconhece formatos fixos. Uma linha histórica de resposta que imite exatamente um formato aceito ainda pode aparecer.
- A recuperação do PDF foi exercitada com cache local simulado. As regras de análise e minuta foram verificadas por testes de texto. A validação ocorreu em ambiente isolado com arquivos sintéticos, sem operação em produção.
