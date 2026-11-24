# Entrega da 28ª revisão

Versão 2026-11-23.25. Correção feita diretamente pelo revisor (Claude), só em .md.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | A regra incremental e a atualização rápida passaram a aplicar a condição a cada documento: o que a anterior leu por inteiro conta como lido, e só o documento não lido é lido agora. Antes, a não leitura de um documento obrigava a ler o processo inteiro de novo. A leitura integral do processo ficou reservada para quando a anterior foi triagem. | `.claude/regras/incremental.md`, `.claude/commands/atualizar-analise.md` | `test_a1_incremental_le_por_documento` |
