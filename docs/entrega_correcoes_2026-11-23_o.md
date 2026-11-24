# Entrega da 20ª revisão do Já SEI!

Versão `2026-11-23.17`, ramo `correcoes-revisao-20`, base `88510a4`.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 | A regra Barreira define `alertas` como lista de textos na raiz do JSON quando o formato do comando não inclui esse campo. A classificação de anexos aceita o campo adicional. | `CLAUDE.md` | `test_a1_barreira_define_alertas_para_formatos_sem_campo` |
| B1 | A fila passa chave, destino e data da remessa selecionada ao comando. A revisão só baixa a chave se devolver o vínculo correspondente. Uma saída com outra chave é descartada, com restauração da revisão vigente e a remessa ainda pendente. | `jasei/analise.py`, `.claude/commands/revisar-processo.md` | `test_b1_fila_exige_a_chave_da_remessa_selecionada` |
| B2 | A gravação dos insumos e a execução ocorrem sob a trava do processo. `RT.SaidaVigente` restaura o pré-parecer anterior em caso de erro, interrupção ou saída inválida. Uma segunda captura em memória repõe os insumos nas retentativas do executor, usando o mesmo arquivo. A validação cobre os itens e a estrutura dos valores usados pelo cartão. | `jasei/unidades/gercon.py` | `test_b2_pre_parecer_preserva_vigente_ate_execucao_valida` |
| B3 | Cada item precisa de identificação textual com conteúdo e situação `confere`, `diverge` ou `não verificável`. A lista vazia é aceita e a conferência anterior é restaurada se um item for inválido. | `jasei/analise.py` | `test_b3_medicao_incompleta_restaura_conferencia_vigente` |

Os quatro testes estão em `tests/test_revisao_codex_2026_11_23_o.py`. Cada um falhou no código original e passou com a correção. A revisão sintética de remessa no teste da rodada anterior passou a devolver `remessa_chave`, conforme o novo contrato.

A busca em produção, em modo de leitura, encontrou zero arquivos `medicao.json`. A busca incluiu diretórios alcançados por links simbólicos. Os testes de medição usaram dados sintéticos.

## Suíte

Comando executado em ambas as rodadas com HOME temporário, link para a cópia de trabalho e configuração fictícia.

```sh
/home/gustavo/sei-venv/bin/python -m unittest discover -s tests
```

| Resultado | Linha de base | Depois |
| --- | ---: | ---: |
| Executados | 1580 | 1584 |
| Passaram | 1521 | 1525 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |

A comparação por nome confirmou os mesmos 42 erros e a mesma falha. Os erros vêm de 38 testes de socket bloqueados pelo ambiente, três testes de orçamento sem XLSX convertido e um teste que espera `estado/_tipos_documento.json`. A falha ocorre no recálculo de uma fórmula XLSX sem cache.

| Teste | Linha de base | Depois |
| --- | --- | --- |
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
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | Falha | Falha |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | Erro | Erro |

## Riscos

- A chave vincula a saída à remessa na fila. A identificação do envio no histórico e a interpretação das peças dependem da execução do comando. Os testes simularam as respostas e exercitaram a rejeição de uma chave divergente.
- Durante o pré-parecer, o arquivo indicado no comando contém os insumos e pode receber uma gravação parcial. A restauração ocorre quando a execução retorna ou lança uma exceção. O encerramento abrupto do processo do robô pode impedir a restauração em memória.
- A cobertura de formatos de medição vem de dados sintéticos, pois a busca em produção retornou zero arquivos.

## Revisão (Claude)

- A1, B2 e B3 aceitos. B1 com ajuste do revisor: revisão sem "remessa_chave" (remessa não identificada) é aceita como antes; só a que aponta outra remessa é recusada. Sem isso, a mesma remessa seria repetida toda noite, gastando cota. Suíte: só a falha conhecida (test_termo_nome_arvore).
