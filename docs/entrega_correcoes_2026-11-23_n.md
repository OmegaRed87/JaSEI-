# Entrega da 19ª revisão do Já SEI! · 23/11/2026

Versão `2026-11-23.16`, na cópia de trabalho `correcoes-revisao-19` sobre `1bc47ad`. Entrega sem commit e sem alteração em produção.

## Correções

Os testes citados na tabela ficam em `tests/test_revisao_codex_2026_11_23_n.py`.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | Os comandos de medição e de revisão incluem `alertas` como lista de textos na raiz da saída JSON. | `.claude/commands/conferir-medicao.md`, `.claude/commands/revisar-processo.md` | `test_a1_comandos_pedem_lista_de_alertas_na_raiz` |
| B1 | A fila usa a trava por processo e o mesmo caminho de execução e validação da revisão manual. `SaidaVigente` permite restaurar o arquivo inclusive entre tentativas. A rotina grava `saida_revisada` ou `remessas_revisadas` somente depois de validar a nova revisão. | `jasei/analise.py`, `tests/test_rev_bot_correcoes.py` | `test_b1_fila_preserva_revisao_e_marcador_em_execucao_invalida`, `test_b1_fila_publica_revisao_valida_sob_trava_com_restauracao` |
| B2 | A medição exige `resumo` em texto, `itens` e `pendencias` em listas. A revisão exige o contexto solicitado, data, checklist, conclusão, recomendações e itens com eixo, descrição e status reconhecido. A revisão de saída também exige o objeto `tramite`. Uma saída inválida restaura a vigente. | `jasei/analise.py`, `tests/test_revisao_codex_2026_11_23_m.py` | `test_b2_medicao_e_revisao_manuais_validam_antes_de_publicar` |
| B3 | O aviso compara as notas presentes com os limites de 85% de conformidade e 60% de cobertura. Zero entra na comparação e `None` representa nota ausente. | `jasei/analise.py` | `test_b3_zero_por_cento_gera_aviso_e_nota_ausente_nao` |

Os cinco testes novos falharam no código original, com 21 subcasos reprovados. Os dez testes focados passaram após a correção. O teste legado que exigia retirar da fila uma saída sem revisão agora confere que ela permanece pendente. Os exemplos de saída nova do teste da rodada 18 foram atualizados para o formato exigido por B2, com as mesmas assertions de publicação e restauração.

## Riscos

- A validação se aplica às novas gravações. Se o modelo omitir um campo exigido, o resultado vigente é restaurado e a saída automática permanece na fila.
- A execução do modelo e as notificações foram simuladas nos testes de regressão. A suíte completa tem limitações de sockets e da conversão de planilhas no sandbox.
- As correções se concentram nas instruções e na publicação. Não houve alteração em `sei_calculos.py`, nos outros módulos protegidos ou nas travas existentes.

## Suíte completa

Comando `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, em cada rodada com HOME temporário, link para a cópia de trabalho e configuração fictícia.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Total | 1575 | 1580 |
| Aprovados | 1516 | 1521 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |

A comparação por nome e tipo encontrou **0 ocorrências novas** e **0 resolvidas**.

### Ocorrências presentes nas duas execuções

**Erros** em `test_baixar_direto.BaixarDiretoTests`.

- `test_baixa_com_cookie`
- `test_teto_pelo_cabecalho_e_sem_ele`

**Erros** em `test_orcamento_conferencia.ConferenciaTests`.

- `test_acha_bdi_errado_e_item_sem_memoria`
- `test_preco_diferente_da_tabela_oficial_do_mes_declarado`
- `test_resumo_diferente_da_soma_vira_erro`

**Erros** em `test_painel_servico.TestPainelServico`.

- `test_acesso_registrado_com_camada_e_unidade`
- `test_apresentacao_arquivo_unico_sem_nomes`
- `test_apresentacao_so_administrador`
- `test_caminho_sem_prefixo_painel_e_tolerado`
- `test_codigo_certo_da_cookie_e_errado_401`
- `test_convite_get_nao_consome_e_post_entra`
- `test_convite_invalido_403`
- `test_cookie_e_cabecalhos`
- `test_corpo_grande_413_e_json_invalido_400`
- `test_dados_usam_cache_com_siglas`
- `test_diretor_so_a_propria_unidade`
- `test_erro_ao_montar_dados_500`
- `test_eu_devolve_nome_e_permissoes`
- `test_eu_do_convidado_traz_o_papel_com_acento`
- `test_get_autorizar_nao_autoriza_e_post_autoriza`
- `test_head_e_503_trazem_cabecalhos`
- `test_ip_ignora_cf_e_usa_ultimo_do_xff`
- `test_limite_do_pedir_nao_espera`
- `test_link_direto_corpo_grande_413`
- `test_link_direto_get_escapa`
- `test_link_direto_get_nao_consome_e_post_entra`
- `test_link_direto_usado_ou_invalido`
- `test_matricula_desconhecida_mesma_resposta_nada_enviado`
- `test_nona_conexao_recebe_503`
- `test_pedir_espera_o_tempo_minimo`
- `test_prefeito_recusado_em_comparativo_e_unidade`
- `test_sair_encerra_sessao`
- `test_sem_sessao_ou_vencida_401`
- `test_servidor_sem_pessoas`
- `test_sessao_de_9_horas_atras_401_e_cookie_limpo`
- `test_sigla_desconhecida_404_e_estatico_fora_da_lista`

**Erros** em `test_portal.PortalTests`.

- `test_arquivo_falso_token_errado_e_fora_de_ordem`
- `test_documentos_seguem_os_projetos_marcados`
- `test_envio_so_passa_completo_e_guarda_com_nome_padronizado`
- `test_limite_por_endereco_e_origem_permitida`
- `test_requerimento_incompleto_e_recusado_com_a_lista`

**Erros** em `test_termo_nome_arvore.TermoNomeArvoreTests`.

- `test_modelo_usa_o_tipo_termo`

**Falha** em `test_revisao_codex_2026_11_22.TestXlsxSemCache`.

- `test_formulas_sem_resultado_gravado_sao_recalculadas`


## Revisão (Claude)

- A1, B1, B2 e B3 aceitos. Ajuste do revisor: na validação da revisão, "tramite" ficou opcional (12 de 192 revisões reais de saída não o trazem; a regra do Codex as descartaria e deixaria o processo preso na fila). Com o ajuste, as 192 revisões reais passam. Suíte: só a falha conhecida (test_termo_nome_arvore).
