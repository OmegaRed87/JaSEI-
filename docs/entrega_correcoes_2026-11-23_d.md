# Já SEI! · Entrega da 9ª revisão

Versão `2026-11-23.9` no ramo `correcoes-revisao-9`, a partir de `2a1fa95`. As duas reproduções do relatório foram executadas antes da edição. Os dez achados continuavam presentes. Os dez testes de regressão falharam no código original e passaram com as correções.

| Achado | O que foi feito | Arquivos | Teste em `tests/test_revisao_codex_2026_11_23_d.py` |
|---|---|---|---|
| A1 | Comando documenta `true` fora da via, `false` sob o pavimento e ausência da chave quando a posição é desconhecida. O exemplo deixou de presumir posição. | `.claude/commands/conferir-calculos.md` | `test_a1_comando_explica_os_tres_estados_da_posicao` |
| A2 | Conferência avulsa pede `--integral`, inclusive nas novas tentativas. A análise completa continua com o preparo limitado. | `jasei/analise.py` | `test_a2_comando_avulso_pede_imagens_integrais` |
| B1 | Recupera os bytes da análise anterior se o arquivo desapareceu ou a raiz deixou de ser um objeto. A revalidação dentro da trava preserva publicação concorrente válida. | `jasei/rotinas.py` | `test_b1_restaura_ausente_ou_raiz_invalida_e_revalida` |
| B2 | A identidade inclui o tipo da fonte. A transição de prévia para original invalida vistas e quadrantes. Caminhos alternativos para a mesma fonte por hardlink reaproveitam as imagens. | `sei_caixa.py` | `test_b2_troca_fonte_refaz_vista_e_quadrantes` e regressão existente `test_hardlink_da_fonte_nao_refaz_imagens` |
| B3 | A última leitura válida da janela continua valendo após 30 min. O fim da janela ou uma leitura nova abaixo do teto libera a chamada pelo critério de 5 h. A sonda continua disponível. O aviso de leitura antiga ou ausente é emitido uma vez por janela ativa na execução do robô. | `jasei/cota_claude.py`, `tests/test_revisao_codex_2026_11_22_b.py` | `test_b3_teto_persiste_na_janela_e_sonda_pode_renovar` |
| B4 | Candidatas são filtradas pelo par unidade e número normalizado da análise ativa, no fundo e em primeiro plano. O fundo guarda o par durante a execução, inclusive na espera por conexão. | `jasei/rotinas.py`, `jasei/nucleo.py` | `test_b4_candidatas_por_unidade_e_numero_em_ambos_os_planos` |
| C1 | DN exige comprimento positivo e finito. Unidade incompatível ou valor inválido gera diagnóstico interno, com DN sem verificação e sem OK agregado do lançamento. | `sei_calculos.py` | `test_c1_dn_incompativel_ou_nao_positivo_sem_ok` |
| C2 | Percorre as cotas iguais até localizar as bordas do patamar. Um cruzamento no patamar mínimo entra na verificação de captação. Borda sem cota válida gera alerta de inconclusão. | `sei_calculos.py` | `test_c2_cruzamento_em_patamar_minimo_e_bordas` |
| C3 | Espessura exige comprimento positivo e finito. A conferência e os SVGs sinalizam o dado inválido. A espessura inválida impede o OK das inequações agregadas e o cálculo de subleito quando a espessura da nota de serviço é inválida. | `sei_calculos.py`, `sei_desenho.py`, `tests/test_calculos_pavimento.py` | `test_c3_espessura_invalida_sem_ok_agregado_e_sem_escala` |
| C4 | Converte L/s para m³/s antes da conta. Vazão inválida interrompe o cálculo da capacidade do bueiro e gera aviso ao analista. | `sei_calculos.py` | `test_c4_litros_por_segundo_e_entrada_invalida` |

## GEREST em 23/11

No código anterior, `teto_janela_sem_leitura_recente` era emitido quando a janela estava ausente ou vencida, ou quando faltava uma leitura válida de até 30 minutos. O próprio ramo do aviso retornava sem bloqueio pelo teto de 5 h. As duas ocorrências de 04h40 coincidem com o fim da janela anterior. As 12 restantes aparecem aos pares em seis ciclos de 5 minutos, de 06h10 a 06h35, compatíveis com as verificações de triagem e minuciosa do laço de fundo. A leitura de 05h39, de 64%, já tinha passado dos 30 minutos.

A sonda registrou novamente às 06h40, com 80%, e voltou a registrar às 07h40 e 08h40. Esse intervalo bate com a cadência ociosa de 60 minutos de `plano_precisa_ler` quando o robô não registra consumo próprio após a leitura. A validade de 30 minutos usada no aviso era menor que essa cadência. Os registros não mostram falha da sonda nesse intervalo.

O aviso não impediu chamadas de análise durante o dia. No recorte da GEREST até 10h51, as leituras diurnas confirmam chamadas da sonda, e os registros não mostram análise diurna concluída. O fundo ordinário é noturno. A virada diurna é uma exceção sujeita a horário e cota. Na reta final da janela que terminava às 09h40, a leitura das 08h40 foi de 81%, acima do teto diurno de 70%. Às 09h53 a sonda já registrou 1% na janela seguinte. As regras de reserva da manhã, pausa semanal e bloqueio do plano continuam aplicáveis.

## Suíte

Comando `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, com HOME temporário, link para a worktree e configuração fictícia do Telegram. A rodada focada com as regressões desta revisão e as baterias relacionadas passou em 87 testes. Duas expectativas antigas foram adequadas às decisões da revisão. O teto continua valendo com a leitura envelhecida e o teste do corte no subleito usa 20 cm de pavimento para exercitar o limite de 50 cm.

| Resultado | Linha de base | Depois |
|---|---:|---:|
| Executados | 1.519 | 1.529 |
| Aprovados | 1.460 | 1.470 |
| Pulados | 16 | 16 |
| Erros | 42 | 42 |
| Falhas | 1 | 1 |

A comparação pelo identificador completo e pelo resultado encontrou os mesmos 43 nomes nas duas rodadas. Os 38 erros de sockets locais, os três erros de conversão de planilha e o erro de índice ausente já estavam na linha de base. A falha de recálculo de XLSX sem cache também já existia.

<details>
<summary>43 testes com erro ou falha na linha de base e na rodada final</summary>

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

- A primeira geração que encontrar um registro de imagens no formato anterior pode refazer vistas e quadrantes daquele documento. A identificação por tipo de fonte preserva o reaproveitamento entre hardlinks. Uma substituição de conteúdo com o mesmo tipo, ID e número de folhas continua fora desta correção.
- A deduplicação do aviso de cota é mantida durante a execução do robô. Um reinício dentro da janela pode registrar novamente o aviso. Uma leitura acima do teto pode continuar segurando análises até o reinício da janela se a sonda estiver indisponível.
- A restauração revalida a versão imediatamente antes da troca, sob a trava do processo. Um escritor externo que ignore a trava ainda pode concorrer entre a revalidação e a troca.
- A posição do trecho, a unidade declarada e as cotas das bordas dependem da leitura do projeto. Os testes usaram dados sintéticos e a investigação operacional consultou os registros existentes em leitura.
