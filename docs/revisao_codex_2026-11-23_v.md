ACHADOS: 2

# Já SEI! — revisão 27

Versão 2026-11-23.23, commit `b9c343f`. A revisão foi feita sobre o clone limpo já disponível em `./repo`. As reproduções e este relatório ficam fora do repositório.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A análise completa de uma coleta incremental recebe ordens incompatíveis sobre quais documentos usar para concluir. | `.claude/commands/analisar-processo.md:1,3`, `CLAUDE.md:70`, `.claude/regras/incremental.md:2`, `.claude/regras/leitura_completa.md:16–17,50–52`, `jasei/processo_novo.py:775–777`, `sei_caixa.py:2364–2374` | O botão de análise completa chama o comando que manda “leia o processo inteiro antes de qualquer conclusão” e inclui “cada documento de `documentos/` que ele não trouxe por inteiro”. Com análise completa anterior e novo memorial, o manual diz “não refaça tudo: siga `.claude/regras/incremental.md`” e a regra diz “leia só os andamentos e documentos novos (e os que antes não abriam), mais os trechos necessários”. A montagem mantém as duas instruções nas quatro unidades. A diferença afeta a base da conclusão: se o original de um documento já conferido estiver indisponível na coleta nova, a leitura integral manda baixar a confiança e impede conclusão que dependa do documento, enquanto a incremental permite conservar a conferência válida da análise anterior. A decisão da 6ª rodada era sobre a leitura **minuciosa**. [Simulação dos contextos](reproducoes_2026-11-23_v/contextos.py) | Condicionar a leitura integral no comando ao caso sem análise anterior aproveitável. Na coleta incremental, remeter à regra já existente e conservar a exceção de leitura integral quando a anterior for triagem ou registrar documento sem leitura. |
| Média | A2 — O despacho da GERCON para encaminhamento externo tem duas regras para a unidade intermediária. | `unidades/GERCON/perfil.md:35–41,58`, `.claude/commands/redigir-documento.md:50,59`, `modelos/gercon/guias/guia_despacho.md:62`, `jasei/redacao.py:256` | O perfil exige ler `guia_despacho.md` e diz “para fora da SEINFRA, ‘Encaminhamos à SUPOSI com sugestão de retorno/envio à <SIGLA> …’”. O comando determina que o documento “vai primeiro à SUPOSI, via obrigatória para fora da pasta”, inclusive no campo `destinatario`. O guia obrigatório diz “para fora da SEINFRA o processo sai pela SUPOSI (ou SECGER)”. Em um despacho de resposta a outro órgão cujo trâmite instrua passar pela SECGER, seguir o guia produz fecho e destinatário SECGER. Seguir o comando produz SUPOSI. O servidor recebe destinos diferentes para o mesmo ato. [Simulação do contexto GERCON](reproducoes_2026-11-23_v/contextos.py) | Unificar o comando, o perfil e o guia na regra de trâmite validada pelo dono. Se houver casos em que a SECGER é a intermediária, indicar o critério e aplicá-lo tanto ao fecho quanto a `destinatario`. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito novo confirmado no fluxo normal. | — | — | — |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito novo confirmado no fluxo normal. | — | — | — |

## Robustez (não reabre o ciclo)

Nenhum item novo reproduzido nesta revisão.

## Sugestões não obrigatórias

Nenhuma.

## Suspeitas não confirmadas

O texto do cartão do orçamento em `jasei/unidades/gercon.py:814–820` condiciona a impressão dos dois regimes à existência de preço onerado. Nos oito índices reais disponíveis, a comparação dos conjuntos de códigos dos dois regimes encontrou zero códigos exclusivos do desonerado. O ramo merece verificação se chegar uma edição com essa característica.

## O que conferiu

- **Histórico e instruções.** Comparei os achados anteriores de 22/11 e das rodadas 6–26, incluindo as seções de revisão do Claude. Cruzei o manual e os comandos com os perfis das quatro unidades e o modelo de perfil. Simulei a instrução compilada da completa e da rápida em cada unidade. Conferi a presença dos bloqueios `Edit` sobre manual, perfis e dados da coleta, além da regra que trata texto de documentos e anexos como dado e manda registrar `alertas`. A simulação monta o texto localmente.
- **Correções da 26ª rodada.** Manual e atualização rápida agora aceitam `aguardando reapresentação` e descrevem a mudança de situação quando chegar resposta. O registro da categoria SINAPI na validação entrega R$ 12,34 no onerado e R$ 11,11 no desonerado para o insumo de controle. No índice real SINAPI 2026-09, o código 45333 entrega R$ 178,46 em ambos. Os dois testes da revisão 26 passaram. [Contextos](reproducoes_2026-11-23_v/contextos.py) · [Preços](reproducoes_2026-11-23_v/preco_sinapi.py)
- **Programação.** Examinei o transporte de contexto da unidade para análise, estruturas de admissão e execução, gravação e restauração de saídas, limpeza e filtros do dossiê. O controle de admissão bloqueou no limite de 70% no dia e fora das duas rotinas e em 90% na rotina noturna. Nos três períodos, também bloqueou a chamada com custo previsto acima do teto, partindo de uma janela abaixo dele. [Controle de cota](reproducoes_2026-11-23_v/cota.py)
- **Técnica.** Em memória, 201 entradas reais de `calculos_entrada.json` produziram zero falhas de seção e três alertas de vazão de cabeceira sem base. Nos controles, Manning deu 208,257 L/s de capacidade plena e distinguiu vazão desconhecida de zero declarado. A semi-distância deu 122,5 m³, a integração da carga de terra deu 25,8539 kN/m e a descarga pelo orifício deu 0,2640 m³/s. Sem o diâmetro do orifício a verificação de volume ficou inconclusiva. O controle de sarjeta reproduziu 394,507 L/s. [Acervo](reproducoes_2026-11-23_v/conferencia_acervo.py) · [Controles técnicos](reproducoes_2026-11-23_v/controles_tecnicos.py)
- **Orçamento, BDI e CAD.** O leitor atual examinou 27 arquivos reais reconhecidos pelo BDI e extraiu 33 quadros, sem alertas. Os três modelos reais de orçamento têm formato binário OLE. A leitura de suas células e a validação geométrica sobre CAD real ficaram sem confirmação nesta rodada. A verificação de DWG/DXF, desenho, composições, montagem e tabelas usou os casos da suíte. Os achados A1 e A2 alteram instruções e não propõem mudanças nos leitores, nos valores de BDI ou nos cálculos do acervo.
- **Suíte.** `unittest discover -s tests` executou 1.607 testes com HOME temporário e configuração fictícia. Registrou 1.548 sucessos, 16 pulados, 42 erros e uma falha. Dos erros, 38 vieram de socket bloqueado, três de XLSX de teste que o LibreOffice não produziu e um de `test_termo_nome_arvore` por falta do estado em disco. A falha restante foi de fórmula sem valor gravado, também no recálculo pelo LibreOffice. Painel e portal ficaram limitados aos testes que não dependem de socket. `git status --short` ficou vazio no clone.
