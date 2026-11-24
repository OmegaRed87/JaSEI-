# Já SEI! · Entrega da 24ª revisão

Versão `2026-11-23.21`, sobre `471c8fd`, no ramo `correcoes-revisao-24`. Alterações locais para revisão.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | Na avulsa, usa a prévia DWG que já estiver na pasta. Quando ela faltar, registra a folha como “não verificada” e inclui a observação solicitada. | `.claude/commands/conferir-calculos.md` | `test_a1_folha_so_em_dwg_na_avulsa` |
| B1 | A abertura da revisão, os botões e a justificativa digitada compartilham um `threading.Lock` por unidade e processo. A validação do cartão, a gravação e o fechamento ocorrem na mesma seção crítica. | `jasei/redacao.py`, `jasei/processo_novo.py` | `test_b1_revisao_concorrente_com_botao_e_justificativa` |
| B2 | Mascara e-mail, telefone e CPF nos trechos livres de aprendizados, correções e minutas exportados para `qualidade.md`. A máscara é aplicada antes do corte de tamanho e os arquivos de origem são preservados. | `jasei/rotinas.py` | `test_b2_saneia_as_tres_fontes_de_texto_livre` |
| B3 | Inclui o `cartao_id` de 12 hexadecimais nos botões `pt:` da revisão. A geração valida a revisão concluída e vigente sob a mesma trava. O callback testado, com processo de 14 dígitos, índice 10 e `nid` de 15 caracteres, tem 49 bytes. | `jasei/redacao.py`, `jasei/processo_novo.py` | `test_b3_callback_de_dois_digitos_expira_com_a_revisao` |
| B4 | Registra a semana e a chave de renovação em `feitas` após o envio confirmado do PDF. `enviar_arquivo` devolve `True` com confirmação da API e `False` em caso de falha. | `jasei/rotinas.py`, `jasei/nucleo.py` | `test_b4_semana_feita_so_com_pdf_confirmado` |
| C1 | Sem base para calcular a vazão, a tabela deixa Q e V como `None` e a conferência acrescenta um ALERTA. Um afluente indeterminado deixa a vazão indeterminada quando o trecho depende dele e carece de base própria. Zero informado continua zero. A conferência geométrica e a capacidade plena seguem disponíveis. | `sei_calculos.py` | `test_c1_vazao_desconhecida_e_zero_conhecido` |

Os seis testes de `tests/test_revisao_codex_2026_11_23_s.py` falharam na versão original e passaram na versão corrigida. O teste B1 cobre as duas entradas e o teste B4 cobre falha na renderização, rejeição pela API simulada e envio confirmado.

## Conferência de todas as entradas reais

Executei `sei_calculos.conferir` em cada um dos 201 arquivos `calculos_entrada.json` encontrados em `/home/gustavo/sei_coleta`, incluindo uma cópia em backup, antes e depois da edição. Li as entradas em modo de leitura e comparei as saídas em memória, desconsiderando o horário de geração `gerado_em`. Um processo teve alteração de conteúdo técnico.

**26.18.000002874-2**, coleta de 23/11/2026.

| Trecho | Antes | Depois | Por que está correto |
|---|---|---|---|
| BLD-2 → PV-01 | Q norma e Q pelos parâmetros do projeto de 0,0 L/s, V de 0,0 m/s. | Q norma, Q pelos parâmetros do projeto e V como `None`. Novo ALERTA “Falta base para calcular a vazão do trecho.” | Cabeceira sem área local, área acumulada, Q declarada ou afluente. A geometria permite verificar a capacidade plena de 360,3 L/s. |
| BLD-3 → PV-02 | Q norma e Q pelos parâmetros do projeto de 0,0 L/s, V de 0,0 m/s. | Q norma, Q pelos parâmetros do projeto e V como `None`. Novo ALERTA “Falta base para calcular a vazão do trecho.” | Cabeceira sem área local, área acumulada, Q declarada ou afluente. A geometria permite verificar a capacidade plena de 219,5 L/s. |
| BLD-4 → PV-02 | Q norma e Q pelos parâmetros do projeto de 0,0 L/s, V de 0,0 m/s. | Q norma, Q pelos parâmetros do projeto e V como `None`. Novo ALERTA “Falta base para calcular a vazão do trecho.” | Cabeceira sem área local, área acumulada, Q declarada ou afluente. A geometria permite verificar a capacidade plena de 210,9 L/s. |

Recalculei as três capacidades à seção plena pela fórmula de Manning com a geometria, a declividade e o coeficiente de rugosidade de cada trecho. Os três itens elevam a contagem de ALERTA de 10 para 13. As outras 200 entradas tiveram resultados técnicos idênticos.

## Suíte completa

Comando executado antes e depois com o mesmo HOME de teste:

```sh
/home/gustavo/sei-venv/bin/python -m unittest discover -s tests
```

| Resultado | Linha de base | Após as correções |
|---|---:|---:|
| Executados | 1596 | 1602 |
| Passaram | 1537 | 1543 |
| Falhas | 1 | 1 |
| Erros | 42 | 42 |
| Ignorados | 16 | 16 |

A comparação pelo nome completo e pelo tipo de resultado encontrou os mesmos 43 problemas nas duas execuções. Os erros já existentes se devem a 38 sockets bloqueados pelo ambiente, três conversões de planilha sem o arquivo esperado e uma lista de tipos ausente. A falha existente é do recálculo de XLSX sem cache.

| Teste | Linha de base | Após as correções |
|---|---|---|
| `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie` | erro | erro |
| `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele` | erro | erro |
| `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria` | erro | erro |
| `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado` | erro | erro |
| `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro` | erro | erro |
| `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade` | erro | erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes` | erro | erro |
| `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador` | erro | erro |
| `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado` | erro | erro |
| `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401` | erro | erro |
| `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra` | erro | erro |
| `test_painel_servico.TestPainelServico.test_convite_invalido_403` | erro | erro |
| `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos` | erro | erro |
| `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400` | erro | erro |
| `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas` | erro | erro |
| `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade` | erro | erro |
| `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500` | erro | erro |
| `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes` | erro | erro |
| `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento` | erro | erro |
| `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza` | erro | erro |
| `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos` | erro | erro |
| `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff` | erro | erro |
| `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_escapa` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra` | erro | erro |
| `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido` | erro | erro |
| `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado` | erro | erro |
| `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503` | erro | erro |
| `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo` | erro | erro |
| `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sair_encerra_sessao` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401` | erro | erro |
| `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo` | erro | erro |
| `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista` | erro | erro |
| `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem` | erro | erro |
| `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados` | erro | erro |
| `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado` | erro | erro |
| `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida` | erro | erro |
| `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista` | erro | erro |
| `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas` | falha | falha |
| `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo` | erro | erro |

## Riscos e limites

- B1 usa uma trava em memória, com alcance às threads do mesmo processo Python.
- B2 cobre formatos usuais. Números técnicos com o mesmo formato de um telefone ou CPF podem ser mascarados.
- B3 aplica a validação aos botões de revisão gerados pela versão corrigida. Os callbacks emitidos pela versão anterior têm o mesmo formato dos botões genéricos e são tratados como legados.
- B4 pode repetir a avaliação ou o resumo em nova tentativa. Uma interrupção entre o envio confirmado e a gravação de `feitas` pode repetir a entrega.
- A suíte usa HOME temporário, com vínculo para o worktree e configuração fictícia. Para as regressões de atendimento e PDF, os testes simulam usuários, mensagens, executor e API.

## Revisão (Claude)

- Os 6 achados aceitos. Nome do arquivo de teste corrigido (test_revisao_codex_2026_11_23_s.py; o prompt do revisor gerou "sevisao" por engano).
- Cálculos reais (401 entradas): muda só 26.18.000002874-2, com +3 ALERTA "falta base para calcular a vazão" nos trechos de cabeceira sem área, sem Q declarada e sem afluente; nenhuma seção com erro. Suíte: 1602 testes, só a falha conhecida (test_termo_nome_arvore).
