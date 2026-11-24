ACHADOS: 2

# Já SEI! · Revisão 33

Versão `2026-11-23.29`, `main` em `3105c33`. Usei a cópia local em `./repo`, que estava limpa no início e no fim da revisão.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | O teto geral de imagens pode interromper a extração de cálculos de uma análise completa, inclusive quando a rápida assume esse papel após triagem. | `CLAUDE.md:79`; `.claude/regras/desenhos_e_imagens.md:3,6`; `.claude/regras/pranchas.md:3`; `.claude/commands/analisar-processo.md:5`; `.claude/commands/atualizar-analise.md:5`; `.claude/commands/conferir-calculos.md:8–10,18` | O manual manda “Leia quando houver `[DESENHO]`”. A regra acionada fixa “6 na análise completa (até 8 se o documento central for digitalizado ou manuscrito)”. A regra de pranchas diz “Não vale para a triagem nem para a análise rápida ou completa” sobre a conferência geral de todas as folhas. Já o comando de extração manda “copie os números das tabelas e das figuras” e define o conjunto da completa pela instrução “abra só as pranchas e os quadros que contêm dados de cálculo necessários para preencher o JSON”. Em um projeto com nove folhas que trazem quadros distintos de PVs sem texto extraível, seguir o teto deixa pelo menos um quadro disponível fora da entrada. O esperado é extrair cada um dos nove quadros necessários à conferência da rede. A correção de 22/11 separou as folhas necessárias da cobertura integral, mas deixou em vigor um teto numérico que pode ser menor que esse conjunto. O conflito também pode ocorrer com menos folhas, pois a própria regra diz “Os recortes contam nos limites da triagem e da completa”. A correção da 32ª rodada inclui a extração no comando da rápida após triagem e passa a expor esse fluxo ao mesmo conflito. A montagem local confirma os trechos e a autorização nos quatro perfis. [Reprodução](reproducoes_2026-11-23_ab/instrucoes.py) | Em `desenhos_e_imagens.md`, explicitar que, na coleta de cálculos da completa e na rápida após triagem que adota essa coleta, a necessidade do dado determina quantas folhas abrir. Continuar registrando só as folhas abertas, com `abrangencia_pranchas: limitada`. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Sem novo defeito confirmado em fluxo normal. | — | — | — |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A saída antecipada da verificação hidráulica omite verificações geométricas que já têm dados suficientes. | `sei_calculos.py:559–582,632–656,2089–2099`; `normas/diretrizes_microdrenagem_2010.txt:219–221,258–259` | Trecho entre dois PVs, DN 300, extensão de 160 m e fundos de 20,00 m nas duas pontas. O resultado final traz uma pendência pela declividade nula. São esperadas também a pendência da extensão (160 > 150 m) e a do diâmetro (300 < 400 mm, critério já aplicado pelo programa aos trechos em que prossegue com a hidráulica). O `continue` ocorre antes dessas verificações, embora ambos os dados estejam na tabela. Na variante em memória, a saída publica as três pendências. A comparação com 202 entradas reais, incluindo 201 em `caixa/`, não encontrou trechos com essas infrações geométricas nas tabelas atuais. A mudança proposta não alterou valores nem acrescentou ou retirou pendências no acervo. [Reprodução](reproducoes_2026-11-23_ab/rede.py) | Verificar o DN informado, a distância informada e a geometria de junção com os dados próprios de cada verificação antes de encerrar a análise hidráulica do trecho. Manter o alerta de dado hidráulico ausente e o `VERIFICAR` da declividade nula ou negativa. |

## Robustez (não reabre o ciclo)

Nenhum novo item reproduzido para esta seção.

## Sugestões não obrigatórias

Sem sugestões adicionais.

## Suspeitas não confirmadas

- Quando a área acumulada declarada é menor que a soma obtida de montante, o código força a área própria inferida a zero. Um aviso direto baseado apenas nessa desigualdade também disparou em oito entradas reais. A comparação não demonstrou que todas as parcelas de montante seguiam o mesmo caminho nas redes em questão. Descartei a regra de aviso proposta sem essa confirmação.
- Os três modelos reais de orçamento GERCON em `.xls` são arquivos OLE. A conversão do leitor atual não produziu XLSX no sandbox, então as células desses modelos ficaram sem validação. Dois DWG do cache foram lidos para a conferência do leitor. A amostra não tinha DXF elegível. Nenhum achado envolve o leitor de planilha, CAD ou BDI.

## O que conferiu

- **Histórico.** Consultei as revisões e entregas de 22 e 23/11, incluindo as observações do revisor das rodadas anteriores. Usei as decisões da 33ª rodada para classificar impactos e excluir os casos reservados para a rodada final.
- **Instruções.** A montagem local verificou GEREST, DIRPPO, GERAAM e GERCON com o manual, seus perfis e os comandos, e conferiu 95 referências literais em 40 arquivos, incluindo o perfil-modelo. Examinei o contrato do `analise.json`, a escolha dos comandos, a barreira que trata documentos como dados e as negações de Edit geradas para manual, perfis e dados. A verificação das permissões foi feita pelo código e pela composição local, sem sessão do Claude.
- **Correções da 32ª rodada.** Os dois testes dirigidos passaram. A rápida após triagem pede a extração com coleta limitada e autoriza a gravação de `calculos_entrada.json` nas quatro unidades. Na rede em cadeia, um afluente sem base deixa Q normativa e recalculada, lâmina e velocidade inconclusivas nos dois trechos a jusante, gera `ALERTA` e preserva a Q declarada e a capacidade plena. Área ou vazão explicitamente zero servem como controles de contribuição conhecida.
- **Programação.** Revisei os caminhos de fila e unidade ativa, publicação e restauração de arquivos, limpeza noturna, logs e dossiê, painel e portal. Os controles de cota admitem uso abaixo de 70% durante o dia e de 90% na rotina noturna e recusam no teto ou quando a previsão o excede. A entrada do Diário, com subprocesso simulado, aceita 80% de janela, recusa quando o limite real de 5 h ou semanal está bloqueado até o reinício e respeita a pausa semanal.
- **Técnica.** Rodei a conferência atual sobre 202 entradas reais sem falha de seção. Controles aritméticos independentes deram 208,257 L/s para Manning à seção plena, 394,507 L/s para a sarjeta, 0,2640 m³/s para o orifício, 122,5 m³ para a semi-distância, 25,8539 kN/m de carga de terra e 60 kN/m de roda ABTC no caso raso. Com CBR menor que 2%, 99 cm geram `VERIFICAR` e 100 cm atendem. O desenho reproduziu 1,50% para 0,36 m em 24 m. O orçamento sintético deu R$ 8,97 por unidade com BDI de 22% e R$ 112,13 de parcial, e apontou o erro inserido de R$ 1. A suíte também exerceu montagem, tabelas, composições, BDI e manutenção. No acervo de BDI, o leitor encontrou 33 quadros em 27 planilhas, sem alertas.
- **Suíte.** Executei 1.617 testes com o Python indicado, HOME temporário e configuração fictícia. Passaram 1.558 e foram pulados 16. Houve 38 erros de socket, três erros de conversão sem XLSX produzido e um erro por ausência de `estado/_tipos_documento.json` em `test_termo_nome_arvore`. A falha de asserção foi a de recálculo sem valor gravado pelo LibreOffice. As 43 ocorrências coincidem por nome e tipo com a entrega anterior.

### Reproduções

A partir do diretório da revisão, com o HOME temporário configurado conforme o pedido, execute `PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1 HOME="$HOME_TMP" /home/gustavo/sei-venv/bin/python reproducoes/<script>.py`. Os scripts usam dados fictícios e, no controle de rede, leem o acervo real apenas para a comparação em memória. O diretório do acervo de cálculos pode ser indicado com `JASEI_ACERVO`.

- [Instruções e perfis](reproducoes_2026-11-23_ab/instrucoes.py)
- [Cota do Diário Oficial](reproducoes_2026-11-23_ab/diario_cota.py)
- [Verificações geométricas da rede](reproducoes_2026-11-23_ab/rede.py)
