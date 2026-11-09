Analise a caixa do SEI seguindo o CLAUDE.md.

Argumento: $ARGUMENTS

**Se o argumento começar com "pendentes"** (ex.: "pendentes 20"): faça a triagem leve dos N primeiros processos listados em `_sem_analise.txt` da pasta mais recente em caixa/ (N = número do argumento; se faltar, 20). Cada linha tem o número e a pasta do processo; grave o `analise.json` nessa pasta, com `"confianca": "baixa — triagem"`. Pule os que já tiverem analise.json.

**Caso contrário**, o argumento é a data da coleta (AAAA-MM-DD). Se vier vazio, use a pasta mais recente em caixa/ **que tenha `_novidades.txt`** (uma pasta com poucos processos e sem esse arquivo é de uma varredura de processo único).

1. Leia `_novidades.txt` dessa data e diga em uma linha quantos processos vai analisar (novos na caixa + com andamento novo).
2. Para cada um, grave `<processo>/analise.json` no formato do CLAUDE.md, respeitando as regras de economia.
3. Não reanalise processos "sem andamento": a planilha reaproveita a análise anterior.

No fim (nos dois casos), rode `~/sei-venv/bin/python sei_planilha.py` e mostre um resumo curto: quantos por prioridade e os de confiança baixa. Se você estiver sem acesso ao terminal (pedido pelo robô do Telegram), não rode a planilha: o robô cuida disso.
