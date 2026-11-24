# Entrega da 22ª revisão do Já SEI!

Versão `2026-11-23.19`. Base `eb20abe`, ramo `correcoes-revisao-22`.

| Achado | O que foi feito | Arquivos | Teste |
| --- | --- | --- | --- |
| A1 | A instrução de classificação recebe os caminhos absolutos do `novo.json` e da lista global de tipos externos. O comando mantém a lista genérica para quando o arquivo oficial estiver ausente. | `jasei/processo_novo.py`, `.claude/commands/classificar-anexos.md` | `test_a1_classificacao_recebe_dois_caminhos_absolutos` verifica a instrução montada na GERCON. |
| B1 | A revisão nova grava o SHA-256 do JSON da lista ordenada de pendências normalizadas. Mudanças de conteúdo abrem nova revisão mesmo no mesmo minuto. O horário serve para exibição nas revisões com hash. Revisões legadas sem hash continuam usando a comparação anterior pelo horário. | `jasei/redacao.py` | `test_b1_nova_pendencia_no_mesmo_minuto_abre_revisao` exige a nova pendência em aberto e nenhuma oferta de modelo. |
| B2 | O descarte registra a decisão na tentativa de redação ativa e apaga a minuta imediatamente. As restaurações seguintes respeitam a decisão e, ao sair da tentativa, o fluxo remove qualquer saída tardia. O botão segue sem adquirir a trava do processo. | `jasei/redacao.py` | `test_b2_falha_na_redacao_preserva_descarte_confirmado` chama o manipulador de descarte durante a redação e simula a restauração interna do executor. |

## Suíte

Os três casos de `tests/test_revisao_codex_2026_11_23_q.py` falharam no código original pelos defeitos esperados e passaram com as correções.

A execução inicial de `unittest discover -s tests` no código original parou no teste `test_orcamento_quantidades.TestDefeitos.test_1_joao_leite_rev04`. A linha de base foi concluída em uma cópia limpa de `eb20abe` em `/tmp`, com o PDF executado à parte e aprovado. A suíte completa na versão final também aprovou o teste do PDF. As execuções usaram HOME temporário e configuração fictícia.

| Execução | Total | Sucessos | Falhas | Erros | Pulados |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linha de base, suíte sem o PDF + PDF isolado | 1.588 | 1.529 | 1 | 42 | 16 |
| Depois sem o PDF | 1.590 | 1.531 | 1 | 42 | 16 |
| Depois, suíte completa | 1.591 | 1.532 | 1 | 42 | 16 |

Nenhuma falha ou erro novo por nome. Os resultados abaixo se repetiram na linha de base e na suíte final.

```text
ERROR × ERROR test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie
ERROR × ERROR test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele
ERROR × ERROR test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria
ERROR × ERROR test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado
ERROR × ERROR test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro
ERROR × ERROR test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade
ERROR × ERROR test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes
ERROR × ERROR test_painel_servico.TestPainelServico.test_apresentacao_so_administrador
ERROR × ERROR test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado
ERROR × ERROR test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401
ERROR × ERROR test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra
ERROR × ERROR test_painel_servico.TestPainelServico.test_convite_invalido_403
ERROR × ERROR test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos
ERROR × ERROR test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400
ERROR × ERROR test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas
ERROR × ERROR test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade
ERROR × ERROR test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500
ERROR × ERROR test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes
ERROR × ERROR test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento
ERROR × ERROR test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza
ERROR × ERROR test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos
ERROR × ERROR test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff
ERROR × ERROR test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera
ERROR × ERROR test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413
ERROR × ERROR test_painel_servico.TestPainelServico.test_link_direto_get_escapa
ERROR × ERROR test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra
ERROR × ERROR test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido
ERROR × ERROR test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado
ERROR × ERROR test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503
ERROR × ERROR test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo
ERROR × ERROR test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade
ERROR × ERROR test_painel_servico.TestPainelServico.test_sair_encerra_sessao
ERROR × ERROR test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401
ERROR × ERROR test_painel_servico.TestPainelServico.test_servidor_sem_pessoas
ERROR × ERROR test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo
ERROR × ERROR test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista
ERROR × ERROR test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem
ERROR × ERROR test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados
ERROR × ERROR test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado
ERROR × ERROR test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida
ERROR × ERROR test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista
FAIL × FAIL test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas
ERROR × ERROR test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo
```

## Riscos

- Revisões legadas sem hash podem reutilizar decisões para uma análise publicada no mesmo minuto, conforme a regra de compatibilidade.
- O descarte é efetivado no botão e a redação ativa ainda pode gravar uma saída tardia antes de terminar. O fluxo remove essa saída ao encerrar a tentativa, inclusive se ela falhar.
- Os testes dos achados usam arquivos fictícios e executores simulados. A classificação depende da disponibilidade da lista oficial indicada na instalação.

Os arquivos `sei_calculos.py`, `sei_caixa.py` e `sei_unidades.py` e as travas existentes ficaram intactos.

## Revisão (Claude)

- A1, B1 e B2 aceitos sem mudança. Revisões antigas sem pendencias_hash continuam comparadas pelo minuto. sei_calculos.py não mudou. Suíte: só a falha conhecida (test_termo_nome_arvore).
