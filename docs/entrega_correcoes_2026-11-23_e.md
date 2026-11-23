# Entrega das correções da 10ª revisão do Já SEI! — 23/11/2026

Versão `2026-11-23.9`, no ramo `correcoes-revisao-9` a partir de `2a1fa95`, com as correções locais da 9ª revisão.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | A conferência avulsa grava uma entrada por folha em `pranchas` de `calculos_entrada.json`. Para folha indisponível, grava o resultado “não verificada” e a causa em `observacao`. A minuciosa continua a registrar a lacuna em `cobertura`. | `jasei/analise.py`, `.claude/commands/conferir-calculos.md` | `test_a1_folha_indisponivel_na_saida_da_conferencia_avulsa` |
| A2 | O comando e a instrução gerada apontam para `analises_docs/NNN.json`. O esquema desse arquivo inclui a lista opcional de textos `alertas` para aplicar a barreira comum. | `jasei/analise.py`, `.claude/commands/analisar-documento.md` | `test_a2_alertas_no_json_do_documento` |
| B1 | A minuciosa interrompida restaura a análise vigente quando sobra um rascunho. A guarda protege publicações concorrentes com profundidade `triagem`, `completa`, `rapida` ou `rápida`, e revalida a versão antes de restaurar. | `jasei/rotinas.py` | `test_b1_restaura_rascunhos_e_preserva_publicacao_valida` |
| B2 | A tarefa manual guarda o par unidade–processo ao ocupar a vaga. O filtro já exclui o par durante a releitura, inclusive se o título mudar, e a liberação da tarefa limpa a chave. | `jasei/analise.py`, `jasei/nucleo.py` | `test_b2_exclui_pedido_manual_desde_a_releitura_e_libera_ao_final` |
| C | Bueiros, reservatórios, HUT, dissipadores e canais usam a mesma função para interpretar L/s e m³/s. Campos numéricos sem sufixo continuam em m³/s nessas seções. | `sei_calculos.py` | `test_c_vazoes_equivalentes_em_litros_e_metros_cubicos_por_segundo` |

## Suíte

Os cinco testes em `tests/test_revisao_codex_2026_11_23_e.py` detectaram os achados no código anterior e passaram com as correções. As duas execuções integrais usaram `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, cada uma com HOME temporário, link para a worktree e configuração fictícia do Telegram.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Executados | 1.529 | 1.534 |
| Aprovados | 1.470 | 1.475 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |

A comparação pelo identificador completo e pelo resultado encontrou os mesmos 43 testes com erro ou falha nas duas execuções. Foram 38 erros de socket local, três da conversão de planilhas e um do índice de tipos de documento ausente. A falha de recálculo de XLSX sem cache também apareceu nas duas execuções.

<details>
<summary>Testes com erro ou falha nas duas execuções</summary>

- `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` — erro.
- `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` — erro.
- `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` — erro.
- `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` — erro.
- `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` — erro.
- `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` — erro.
- `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` — erro.
- `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` — erro.
- `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` — erro.
- `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` — erro.
- `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` — erro.
- `test_painel_servico.TestPainelServico.test_convite_invalido_403` — erro.
- `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` — erro.
- `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` — erro.
- `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` — erro.
- `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` — erro.
- `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` — erro.
- `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` — erro.
- `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` — erro.
- `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` — erro.
- `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` — erro.
- `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` — erro.
- `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` — erro.
- `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` — erro.
- `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` — erro.
- `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` — erro.
- `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` — erro.
- `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` — erro.
- `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` — erro.
- `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` — erro.
- `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` — erro.
- `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` — erro.
- `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` — erro.
- `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` — erro.
- `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` — erro.
- `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` — erro.
- `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` — erro.
- `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` — erro.
- `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` — erro.
- `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` — erro.
- `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` — erro.
- `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` — erro.
- `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` — falha.

</details>

## Riscos

- Um escritor externo que ignore a trava por unidade e processo ainda pode publicar entre a revalidação da versão e a troca do arquivo.
- A cobertura de pranchas e os alertas de documento foram verificados no texto e no formato do comando. O preenchimento pelo Claude não foi executado.
- Os cálculos foram validados com projetos sintéticos. A conversão depende da unidade copiada do projeto quando ela difere da unidade padrão do campo.
