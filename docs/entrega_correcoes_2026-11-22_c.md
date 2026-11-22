# Entrega da terceira revisão do Já SEI! — 2026-11-22.5

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | O padrão do perfil prevalece para o ato. O Despacho da GEREST vale para a unidade ativa GEREST ou quando o perfil não tem padrão de Despacho. O comando conserva os exemplos 591/593, o tom e o fecho, e explicita a regra de encaminhamento à SUPOSI para todos os atos. | `.claude/commands/redigir-documento.md`, `unidades/{DIRPPO,GERCON,GERAAM}/perfil.md` | `test_a1_despacho` |
| A2 | A resposta por incompetência integral é o encaminhamento. Na competência parcial, a unidade responde o que lhe cabe e encaminha o restante ao `destino_sugerido`. | `CLAUDE.md` | `test_a2_competencia_parcial` |
| A3 | Os dois caminhos de triagem da GERCON incluem as leituras textuais do passo 1 do roteiro de orçamento e contratação quando aplicável. | `.claude/commands/analisar-caixa.md`, `CLAUDE.md` | `test_a3_leitura_gercon` |
| A4 | A triagem de pendentes também grava `"profundidade": "triagem"`. | `.claude/commands/analisar-caixa.md` | `test_a4_profundidade_pendentes` |
| A5 | O esquema de `analise.json` inclui `alertas` como lista opcional de textos para tentativas de dar ordens e divergências que o servidor deve ver. | `CLAUDE.md`, `tests/test_instrucoes_por_unidade.py` | `test_a5_alertas`, `test_manual_comum_tem_classificacoes_e_modelo` |
| A6 | O comando aponta para o parágrafo “Medição” da seção “Conferências da unidade” da GERAAM. | `.claude/commands/conferir-medicao.md` | `test_a6_referencia_medicao` |
| A7 | As três referências do inventário à situação da passagem apontam para a seção do manual comum. | `docs/inventario_instrucoes.md` | `test_a7_inventario` |
| A8 | O cabeçalho do perfil-modelo passa a ser “Contexto”. | `unidades/_modelo_perfil.md` | `test_a8_contexto_modelo` |
| A9 | O campo `pessoal` remete diretamente ao parágrafo “Processo de pessoal”. | `CLAUDE.md` | `test_a9_referencia_pessoal` |
| B1 | A virada devolve `(False, motivo)` ao bater o teto. O teste do chamador confirma que a rotina para antes da segunda trava. | `jasei/cota_claude.py` | `test_b1_virada_no_teto` |
| B2 | O dossiê omite todos os detalhes de linhas de ação, com exceção do detalhe de `botão`. O registrador põe cada ação em uma só linha no journal, inclusive quando a entrada contém quebras de linha. | `jasei/rotinas.py`, `jasei/nucleo.py` | `test_b2_journal` |
| B3 | `gravar_cota` devolve um booleano e registra o erro de I/O sem relançar. A retomada, os comandos de cota, a leitura automática, o aviso de pausa e a troca de conta aguardam gravação bem-sucedida para confirmar o estado. | `jasei/cota_claude.py` | `test_b3_retomada_e_comandos_com_erro_de_gravacao`, `test_b3_leitura_e_troca_de_conta_com_erro_de_gravacao` |
| C1 | Tempo de concentração informado e inválido gera alerta específico e interrompe a conferência do reservatório antes da IDF. | `sei_calculos.py` | `test_c1_tc_invalido` |
| C2 | Vazão, velocidade, lâmina e diâmetro informados são validados antes do cálculo de Froude e da classificação do dissipador. | `sei_calculos.py` | `test_c2_dissipador_parametros_invalidos` |
| C3 | O DXF conserva a origem e o bulge de `POLYLINE` 2D. A medição ignora segmentos com vértices ausentes ou não finitos, sem ligar os pontos de lados opostos da lacuna. | `sei_dwg.py` | `test_c3_polilinha_classica` |
| C4 | A limpeza adia a seleção de anexos compartilhados quando um estado está ilegível ou um processo potencialmente em caixa não tem lista de IDs verificável. | `sei_manutencao.py` | `test_c4_anexo_preservado_com_estado_ilegivel` |
| C5 | A vazão de lançamento predial usa a conversão para L/s. As duas formas de declarar 30 L/s produzem o mesmo aviso interno. | `sei_calculos.py` | `test_c5_unidade_lancamento_predial` |

## Suíte

Execução com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, HOME temporário, symlink `~/sei_coleta` para o worktree e configuração fictícia.

| Execução | Testes | Aprovados | Falhas | Erros | Pulados | Tempo |
|---|---:|---:|---:|---:|---:|---:|
| Linha de base, `3a4fb38` | 1.441 | 1.382 | 1 | 42 | 16 | 220,386 s |
| Após as correções | 1.459 | 1.400 | 1 | 42 | 16 | 212,630 s |

A comparação por nome confirmou os mesmos 43 testes com problemas nas duas execuções. Os 42 erros são 38 de abertura de sockets locais bloqueada pelo sandbox, três de planilhas que o LibreOffice não gerou e um de ausência de `estado/_tipos_documento.json`. A falha de recálculo de fórmulas sem cache (`test_formulas_sem_resultado_gravado_sao_recalculadas`) também já ocorria na linha de base.

Os testes dos 17 achados estão em `tests/test_revisao_codex_2026_11_22_c.py`. Os 18 testes reproduzem os defeitos em uma cópia temporária de `3a4fb38` e passam com as correções. Há dois testes para B3. A asserção anterior da lista exata de chaves do modelo foi atualizada para exigir a presença de `alertas` no exemplo.

## Riscos e pontos para o revisor

- Confira a precedência do perfil nos despachos das três unidades, inclusive a forma Da/Para e o fecho próprio, e a regra de encaminhamento para fora da SEINFRA. As verificações dos comandos foram feitas por conteúdo.
- O código não exibe `alertas` do `analise.json` ao servidor. O campo fica disponível para consulta no JSON. As exibições de alertas de minutas, revisão de atos e orçamento são de outros fluxos.
- Linhas históricas do journal que ficaram separadas da linha de ação por quebras de linha não são identificáveis pelo formato de ação. A gravação nova as mantém na mesma linha.
- Um estado problemático pode adiar a limpeza de todo o cache de anexos compartilhados. Confira o efeito operacional caso haja estados legados sem `ids`. Em DXF com vértices inválidos, a extensão considera apenas os segmentos medidos.
- Confira os avisos de cota diante de falha de disco e o diagnóstico técnico dos dissipadores com dados inválidos. Esses casos foram verificados com entradas locais e falha de I/O simulada.
- Os critérios do dono foram preservados, incluindo substituição obrigatória de 1 m na DNER 667, tetos de 70% no dia e 90% na rotina noturna e os campos `competencia_gerest` e `documento_gerest`.

## Revisão (Claude, 22/11/2026)
- Conferidos o diff inteiro, os textos (redigir-documento: nenhuma regra perdida ao dividir a linha) e as reproduções.
- Limpeza de anexos: ao adiar por estado sem `ids`, agora imprime o motivo no log (como já fazia com os PDFs). Na produção, 0 de 480 estados estão nessa situação.
- Suíte: 1459 testes, só o erro de ambiente conhecido (test_termo_nome_arvore).
