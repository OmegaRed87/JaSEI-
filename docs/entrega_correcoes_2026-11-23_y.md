# Entrega da 30ª revisão

Versão 2026-11-23.27. Correção feita diretamente pelo revisor (Claude), só em .md.

| Achado | O que foi feito | Arquivos | Teste |
|---|---|---|---|
| A1 | Depois de uma triagem, a incremental grava "completa" e conclui. A obrigação da `cobertura` passou a valer só para o serviço minuciosa, e a rápida ou completa feita sobre uma minuciosa segue a regra incremental. A profundidade "minuciosa" continua herdada nesse caso: decisão do revisor, porque a fila noturna de aprofundadas (rotinas.py) depende dela e rebaixá-la reabriria minuciosas automaticamente. | `CLAUDE.md`, `.claude/regras/incremental.md` | `test_a1_profundidade_e_cobertura_na_incremental` |
| Robustez | O botão de rápida continua disponível quando a coleta pós-criação falha. Fica para a rodada final. | — | — |
