# Entrega da 33ª revisão

Versão 2026-11-23.30. Correção feita diretamente pelo revisor (Claude), só em .md.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | As folhas e os quadros necessários para o `calculos_entrada.json` da completa, ou da rápida que vira completa, ficam fora do limite de 6 imagens. | `.claude/regras/desenhos_e_imagens.md` | `test_a1_quadros_de_calculo_fora_do_limite_de_imagens` |
| C1 | Não reabre o ciclo. O trecho com declividade nula já recebe VERIFICAR e o acervo real não tem o caso (202 entradas). Pelo critério da rodada, é um refinamento de cálculo que já aponta problema. Fica para a rodada final: conferir DN e extensão antes do `continue`. | — | — |
