# Entrega da 8ª revisão do Já SEI!

Versão `2026-11-23.3`, ramo `correcoes-revisao-8`, base `ba2cb4a`.

| Achado | O que foi feito | Arquivos | Teste em `test_revisao_codex_2026_11_23_c.py` |
|---|---|---|---|
| A1 | Lista os tipos da GERCON e seus nomes equivalentes. A leitura de exemplos depende da disponibilidade. Comunicação Interna e outros atos sem acervo seguem o padrão geral. | `unidades/GERCON/perfil.md` | `test_a1_gercon_redige_tipo_sem_acervo_pelo_padrao_geral` |
| B1 | Restaura a cópia diante de rascunho vazio, ilegível ou com profundidade iniciada por `minuc`. Reconfere a versão do rascunho antes de substituir ou remover o arquivo. Publicações de triagem, completa e rápida são preservadas, assim como o estado da continuação. | `jasei/rotinas.py` | `test_b1_preserva_publicacao_concorrente_e_continuacao` |
| B2 | Tarefa, rotina e minuciosa de fundo usam uma trava por unidade e processo. A de fundo também conserva a trava que serializa as execuções de fundo. O teste bloqueia uma minuciosa na espera de rede e executa pedidos no mesmo processo de outra unidade e em outro processo da mesma unidade. | `jasei/analise.py`, `jasei/rotinas.py` | `test_b2_pedido_em_outro_processo_ou_unidade_avanca_durante_espera` |
| B3 | Vista e quadrantes recebem o número da folha no documento, independentemente da ordem de OCR. O registro vincula as imagens ao documento, à versão da fonte e ao intervalo usado. O primeiro preparo com fonte disponível regenera o cache legado sem essa identificação. | `sei_caixa.py`, `.claude/regras/pranchas.md`, `.claude/regras/desenhos_e_imagens.md` | `test_b3_vista_e_recortes_da_mesma_folha_com_cache` |
| B4 | A contagem da fonte anterior retorna zero se ela estiver ilegível. O original recuperado é aberto separadamente e adotado se tiver mais folhas. | `sei_caixa.py` | `test_b4_original_valido_substitui_previa_corrompida` |
| B5 | Após um cabeçalho legado, o dossiê omite a resposta daquele emissor até um evento estruturado de minuciosa, a mudança de dia ou um intervalo superior a um minuto. Outros emissores seguem o filtro normal. | `jasei/rotinas.py` | `test_b5_journal_omite_aviso_ate_evento_estruturado` |
| C1 | Normaliza espessuras no greide, na escala e nos rótulos das camadas com a conversão usada no cálculo. | `sei_desenho.py` | `test_c1_desenho_normaliza_espessura_no_greide_e_nas_camadas` |
| C2 | Aceita vazão numérica em L/s ou com unidade explícita de L/s ou m³/s. Um valor dimensionalmente incompatível deixa Q sem verificação, com diagnóstico interno, e impede o OK agregado. | `sei_calculos.py` | `test_c2_volume_nao_comprova_vazao` |
| C3 | Exige cotas de greide válidas no cruzamento e nas estacas vizinhas disponíveis. Um cruzamento interno com greide faltante recebe alerta de ponto baixo inconclusivo. | `sei_calculos.py` | `test_c3_cruzamento_interno_exige_greide_nos_dois_lados` |

Foram ajustadas expectativas de testes anteriores em `tests/test_rev2_caixa_correcoes.py` e `tests/test_revisao_codex_2026_11_23_a.py` para a migração do cache, o escopo por processo da trava e a supressão do prefixo genérico após cabeçalho legado.

## Suíte

Executada com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário em cada execução, link para o worktree e configuração fictícia. Os nove testes da tabela foram executados sobre o código original e reproduziram os nove achados. A execução focada após as correções passou em 55 testes.

| Execução | Testes | Aprovados | Falhas | Erros | Pulados | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base | 1.505 | 1.446 | 1 | 42 | 16 | 204,367 s |
| Após as correções | 1.514 | 1.455 | 1 | 42 | 16 | 208,042 s |

As 43 ocorrências coincidem por nome e classificação. Foram 38 erros de permissão de socket, três erros em testes com planilhas sem o arquivo de saída do recálculo, um erro por ausência do inventário de tipos de documento e uma falha de recálculo de XLSX sem cache.

<details>
<summary>Ocorrências nas duas execuções</summary>

| Resultado | Teste |
|---|---|
| ERROR | `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` |
| ERROR | `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` |
| ERROR | `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` |
| ERROR | `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` |
| ERROR | `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` |
| ERROR | `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` |
| ERROR | `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` |
| ERROR | `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` |
| ERROR | `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` |
| ERROR | `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` |
| ERROR | `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` |
| ERROR | `test_painel_servico.TestPainelServico.test_convite_invalido_403` |
| ERROR | `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` |
| ERROR | `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` |
| ERROR | `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` |
| ERROR | `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` |
| ERROR | `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` |
| ERROR | `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` |
| ERROR | `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` |
| ERROR | `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` |
| ERROR | `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` |
| ERROR | `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` |
| ERROR | `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` |
| ERROR | `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` |
| ERROR | `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` |
| ERROR | `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` |
| ERROR | `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` |
| ERROR | `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` |
| ERROR | `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` |
| ERROR | `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` |
| ERROR | `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` |
| ERROR | `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` |
| ERROR | `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` |
| ERROR | `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` |
| ERROR | `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` |
| ERROR | `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` |
| ERROR | `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` |
| ERROR | `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` |
| ERROR | `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` |
| ERROR | `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` |
| ERROR | `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` |
| ERROR | `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` |
| FAIL | `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` |

</details>

## Riscos

- Durante uma minuciosa, os leitores existentes ainda podem ler o rascunho em `analise.json`. A verificação de versão reduz a janela de concorrência na restauração, mas um gravador externo à trava pode publicar entre a última conferência e a substituição.
- A minuciosa de fundo mantém a serialização entre execuções de fundo, inclusive durante suas esperas. As travas por unidade e processo são locais ao robô.
- O primeiro preparo de imagens após a atualização pode exigir renderização adicional quando o registro antigo não identifica a fonte. O custo dessa migração no Raspberry Pi ficou sem medição.
