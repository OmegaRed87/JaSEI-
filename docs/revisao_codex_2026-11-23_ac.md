ACHADOS: 3

# Já SEI! · Revisão 34

Versão `2026-11-23.30`, `main` em `227f135`.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — Os recortes necessários à extração de cálculos ainda têm uma ordem expressa para contar no teto da completa. | `CLAUDE.md:79`; `.claude/regras/desenhos_e_imagens.md:3,6`; `.claude/commands/analisar-processo.md:5`; `.claude/commands/atualizar-analise.md:5`; `.claude/commands/conferir-calculos.md:8–10` | A 33ª entrega acrescentou “as folhas e quadros necessários para preencher `calculos_entrada.json` (…) não entram nesse limite”. Na mesma regra, a linha 6 continua dizendo “Os recortes contam nos limites da triagem e da completa.” O comando manda “copie os números das tabelas e das figuras” e “abra só as pranchas e os quadros que contêm dados de cálculo necessários”. Nos contextos das quatro unidades, considere dois anexos de prancha vetorial, cada um com um quadro que só se lê nos quatro recortes disponíveis. Com documento central que não é digitalizado nem manuscrito, aplicar a ordem expressa sobre os recortes permite ler 6 de 8, deixando dados para trás. A exceção dos quadros e a extração exigem os 8. A reprodução monta as instruções locais, sem executar o Claude. [Reprodução](reproducoes_2026-11-23_ac/instrucoes.py) | Na regra dos recortes, estender expressamente a exceção aos quadrantes necessários à entrada de cálculo, tanto na completa como na rápida que vira completa. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | B1 — A coleta que alimenta a completa omite páginas e recortes de que a extração pode precisar. | `sei_caixa.py:144,2208–2216,2256–2278,2321–2325,2840`; `jasei/analise.py:609–613,965–983`; `.claude/commands/conferir-calculos.md:7–10,18` | PDF fictício com nove folhas grandes e quadros sem camada de texto. A coleta comum produz oito vistas e só os quadrantes da primeira folha. A montagem da completa e da rápida após triagem pede a extração e não chama o preparo complementar. Na fonte de imagens indicada ao Claude, falta a folha 9 e os dados miúdos das folhas seguintes podem ficar ilegíveis. O renderizador em modo integral produz as nove vistas e os 36 quadrantes do mesmo PDF. Em amostra de formato, 95 de 203 PDFs de desenho locais tinham mais de oito folhas e 141 tinham folha maior que A3 depois da primeira. A inspeção do acervo verificou a estrutura dos arquivos, sem determinar quais folhas alterariam um cálculo real. [Reprodução](reproducoes_2026-11-23_ac/coleta_imagens.py) · [Contagem de formatos](reproducoes_2026-11-23_ac/formatos_pdf.py) | Quando for preciso preencher a entrada de cálculos pela completa ou pela rápida após triagem, permitir obter localmente a vista e os quadrantes de qualquer folha necessária, inclusive além da oitava. Preservar `abrangencia_pranchas: limitada` e registrar as folhas efetivamente lidas. |
| Média | B2 — O Diário tenta usar o plano após o administrador registrar que a janela de 5 h ou a semana chegou a 100%. | `jasei/dom.py:69–81,94–97,118–122`; `jasei/cota_claude.py:226–254,994–1028,1593–1602,1623–1641` | Às 14h, `/cota 16:00 100%` grava a leitura de 100% com reinício às 16h, mas sem `bloqueado_ate`. O modo `ignorar_janela=True` inicia o subprocesso simulado, que devolve a recusa do provedor. O mesmo ocorre depois de `/cota semana 100%` com o controle semanal ativo e a hora de reinício conhecida. Esperado nos dois casos: adiar a leitura antes de iniciar o subprocesso. Com 80% na janela, o Diário inicia normalmente, como manda a regra do dono. O teste de controle também confirmou a recusa com bloqueio explícito e com pausa semanal. [Reprodução](reproducoes_2026-11-23_ac/diario_limite_real.py) | Na admissão do Diário, aplicar os limites efetivos também a partir das leituras manuais vigentes e de seus reinícios. Aplicar a dispensa de 70% somente ao teto da janela administrado pelo robô. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum novo defeito técnico confirmado em fluxo normal. | — | — | — |

## Robustez (não reabre o ciclo)

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Baixa | Uma inclusão concorrente se perde no ramo que remove a fila noturna sem pendências. | `jasei/analise.py:1550–1558,1578–1582,1635–1642,1658–1662` | A rotina consulta uma fila sem pendências. Uma thread chama `guardar_para_a_noite`, grava um processo fictício e termina. A rotina usa o resultado anterior da consulta e remove o arquivo. Obtido: fila vazia. Esperado: processo novo conservado. A reprodução usa o escritor real da fila em um diretório temporário e força a ordem dos eventos. [Reprodução](reproducoes_2026-11-23_ac/fila_noturna.py) | No ramo sem pendências, reconciliar as entradas já examinadas com a fila atual sob a mesma trava do escritor. |

## Sugestões não obrigatórias

Nenhuma adicional.

## Suspeitas não confirmadas

- A inferência de área própria pode receber uma área acumulada declarada menor que a soma de montante. As entradas disponíveis não demonstram como a vazão se divide nas ramificações relevantes. Mantive a classificação dada na revisão anterior.
- A leitura das células dos três modelos de orçamento GERCON em XLS ficou sem validação. São arquivos OLE e a conversão do leitor atual, chamada com saída em diretório temporário, não produziu XLSX no sandbox. Nenhuma correção sugerida nesta rodada altera o leitor de XLS, DWG/DXF ou BDI.

## O que conferiu

- **Versão e histórico.** Usei o clone já presente em `./repo` e conferi o commit, a versão e a árvore limpa. Cruzei as revisões e as entregas de 22/11 e das rodadas 6–33, incluindo as seções de revisão do Claude. Mantive as decisões explícitas do dono e os itens reservados para a rodada final fora da contagem.
- **Instruções.** Montei os contextos de DIRPPO, GERAAM, GERCON e GEREST com o manual, perfil e comandos de completa e rápida após triagem. As 96 referências literais a regras, roteiros e comandos têm destino nos 40 arquivos verificados, incluindo o perfil-modelo. Cruzei o contrato de `analise.json`, a seleção de comandos, a barreira que trata documentos como dados e as regras geradas de `deny Edit`. O teste da 33ª entrega passa e confirma a frase nova sobre folhas e quadros. A reprodução A1 verifica também a regra específica dos recortes.
- **Programação.** Examinei a propagação da unidade em threads, o isolamento das filas e do estado, a publicação e restauração das análises, a limpeza de cache compartilhado, a seleção de campos de logs e dossiê, o painel e o portal. Os controles de cota passaram para admissão abaixo de 70% em horário diurno e 90% na rotina noturna, recusa no teto e projeção que excederia o teto. Exercitei o Diário com lançador simulado.
- **Técnica.** Rodei a conferência atual sobre 202 arquivos reais de entrada, sem falha de seção, e usei saídas agregadas. Os controles aritméticos deram 208,257 L/s pela fórmula de Manning em seção plena, 394,507 L/s para a sarjeta, 0,2640 m³/s no orifício, 122,5 m³ por semi-distância, 25,8539 kN/m de carga de terra e 60 kN/m de carga de roda no controle raso ABTC. Com CBR menor que 2%, 99 cm geram `VERIFICAR` e 100 cm atendem. O desenho reproduziu declividade de 1,50%. O orçamento sintético deu R$ 8,97 por unidade com BDI, parcial de R$ 112,13 e detectou a diferença inserida de R$ 1. A suíte também cobriu montagem, tabelas, composições e manutenção.
- **Acervo de orçamento e CAD.** O leitor de BDI encontrou 33 quadros em 27 arquivos de `40_Tabelas Atuais`, sem alertas. Dois DWG reais foram lidos. A amostra do cache não continha DXF elegível pelo filtro de formato e tamanho usado. A inspeção estrutural de PDFs reais aparece em B1.
- **Suíte.** Foram 1.618 testes, com 1.559 aprovados e 16 pulados. Das 43 ocorrências restantes, 38 foram erros de socket, três foram erros de conversão sem XLSX, uma foi falha de asserção por recálculo sem valor gravado pelo LibreOffice e uma foi erro em `test_termo_nome_arvore` por ausência de `estado/_tipos_documento.json`. Executei com o Python indicado, HOME temporário e configuração fictícia.

### Como reproduzir

A partir do diretório desta revisão, com o HOME temporário configurado conforme o pedido:

```bash
PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1 HOME="$HOME_TMP" \
  /home/gustavo/sei-venv/bin/python reproducoes/coleta_imagens.py
```

Use a mesma linha para os demais scripts em `reproducoes/`. O teste de imagens executa só as funções locais de renderização extraídas do código, sem iniciar o coletor. A contagem de formatos lê o acervo original e emite apenas totais.
