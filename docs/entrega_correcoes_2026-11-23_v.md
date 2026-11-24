# Entrega da 27ª revisão do Já SEI! — 24/11/2026

Versão `2026-11-23.24`, no ramo `correcoes-revisao-27`, a partir de `b9c343f`.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 — Leitura na análise completa incremental | A leitura integral continua sendo condição para concluir. Na incremental, vale a conferência do documento que a análise rápida ou completa anterior registrou como lido por inteiro, mesmo se o original faltar na nova coleta. Documentos novos, reabertos e ainda não lidos exigem leitura integral. Após triagem, a leitura integral é feita agora. | `.claude/commands/analisar-processo.md`, `.claude/regras/leitura_completa.md` | `test_a1_leitura_completa_incremental` |
| A2 — Encaminhamento externo da GERCON | Guia, perfil e comando convergem para a saída pela SUPOSI, com sugestão de envio ou retorno à unidade de destino no fecho e SUPOSI em `destinatario`. A SECGER segue possível como destino interno ou final. | `modelos/gercon/guias/guia_despacho.md`, `.claude/commands/redigir-documento.md`. Perfil conferido em `unidades/GERCON/perfil.md`. | `test_a2_despacho_externo_pela_suposi` |

Os dois testes em `tests/test_revisao_codex_2026_11_23_v.py` falharam com os textos de `b9c343f` e passaram com os textos corrigidos.

## Suíte completa

As duas execuções usaram HOME temporário, vínculo `$HOME/sei_coleta` para a cópia de trabalho e configuração fictícia do Telegram. Comando em ambas as execuções:

```sh
/home/gustavo/sei-venv/bin/python -m unittest discover -s tests
```

| Resultado | Linha de base | Depois |
| --- | ---: | ---: |
| Executados | 1607 | 1609 |
| Sucessos | 1548 | 1550 |
| Falhas | 1 | 1 |
| Erros | 42 | 42 |
| Pulados | 16 | 16 |

A comparação por identificador completo encontrou zero ocorrências novas, resolvidas ou com mudança de status.

| Teste | Linha de base | Depois |
| --- | --- | --- |
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` | ERROR | ERROR |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` | ERROR | ERROR |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` | ERROR | ERROR |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | ERROR | ERROR |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | ERROR | ERROR |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | ERROR | ERROR |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` | ERROR | ERROR |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` | ERROR | ERROR |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | ERROR | ERROR |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` | ERROR | ERROR |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` | ERROR | ERROR |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | FAIL | FAIL |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | ERROR | ERROR |

## Riscos e limites da verificação

- A regressão verifica as instruções montadas e os textos referenciados. A interpretação dessas instruções em uma análise ou minuta real fica para a revisão antes da produção.
- Nas duas execuções, sockets locais bloqueados limitaram 38 testes. Três testes ficaram sem o XLSX esperado, um ficou sem `estado/_tipos_documento.json` e um falhou por falta do valor recalculado de uma fórmula.

## Revisão (Claude)
- A2: revertida a mudança no `redigir-documento.md`. Ela trocava o fecho comum às quatro unidades ("à SUPOSI, para ciência e anuência, e, em seguida, à …") pela forma da GERCON. O comando já mandava sair pela SUPOSI. A contradição estava só no "(ou SECGER)" do guia, que foi retirado. O teste confere o comando como já estava.
