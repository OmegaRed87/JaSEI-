Analise a caixa do SEI seguindo o CLAUDE.md.

Argumento: $ARGUMENTS

Em todo `analise.json`, inclusive nas duas modalidades de triagem abaixo, grave `pedido_curto` conforme o CLAUDE.md (3 a 8 palavras, com o objeto do pedido).

**Se o argumento começar com "pendentes"** (ex.: "pendentes 20"): faça a triagem leve dos N primeiros processos listados em `_sem_analise.txt` da pasta mais recente em caixa/ (N = número do argumento; se faltar, 20). Cada linha tem o número e a pasta do processo; grave o `analise.json` nessa pasta, com `"profundidade": "triagem"` e `"confianca": "baixa — triagem"` (triagem não decide: `provavel_resposta` diz "A definir depois da leitura completa do processo."). Pule os que já tiverem análise. Se o arquivo tiver só os registros do robô descritos no CLAUDE.md, faça a triagem e preserve-os.

**Se o argumento começar com "triagem"** (triagem inicial dos processos que acabaram de chegar): cada linha depois da primeira tem o número e a pasta de um processo. Faça a triagem leve só desses processos, rápida: diga do que o processo trata e quais são os pedidos (o do interessado e o da chefia), de forma superficial, pelo RESUMO, pelos últimos andamentos e pelo documento do pedido. Grave o `analise.json` na pasta de cada um, com `"profundidade": "triagem"` e `"confianca": "baixa — triagem inicial: falta o estudo completo do processo"` (triagem não decide: `provavel_resposta` diz "A definir depois da leitura completa do processo."). Pule os que já tiverem análise. Se o arquivo tiver só os registros do robô descritos no CLAUDE.md, faça a triagem e preserve-os. O robô faz a leitura completa depois.

Nos dois ramos de triagem, na GERCON, quando se aplicar o roteiro de orçamento e contratação, siga também o passo 1 de `.claude/roteiros/orcamento_gercon.md`: leia os textos dos documentos iniciais (DFD, ofício ou memorando de origem, ETP e despacho que abriu a demanda), dos despachos finais e do projeto, conforme o roteiro.

**Caso contrário**, o argumento é a data da coleta (AAAA-MM-DD). Se vier vazio, use a pasta mais recente em caixa/ **que tenha `_novidades.txt`** (uma pasta com poucos processos e sem esse arquivo é de uma varredura de processo único).

1. Leia `_novidades.txt` dessa data e diga em uma linha quantos processos vai analisar (novos na caixa + com andamento novo).
2. Para cada um, leia o processo inteiro antes de qualquer conclusão (`.claude/regras/leitura_completa.md`) e grave `<processo>/analise.json` no formato do CLAUDE.md, respeitando as regras de economia.
3. Não reanalise processos "sem andamento": a planilha reaproveita a análise anterior.

No fim (nos dois casos), rode `~/sei-venv/bin/python sei_planilha.py` e mostre um resumo curto: quantos por prioridade e os de confiança baixa. Se você estiver sem acesso ao terminal (pedido pelo robô do Telegram), não rode a planilha: o robô cuida disso.
