# Análise anterior feita por outra unidade (lido quando o bloco "ANÁLISE INCREMENTAL" disser que a anterior é de outra unidade)
O processo chegou a esta caixa e outra unidade da SEINFRA já o leu por inteiro e analisou (completa ou minuciosa). Aproveite a leitura dela; o parecer é desta unidade.
- **Vale da outra:** o lado do interessado em `pedido`, `atendimento_anteriores`, `palavras_chave`, a leitura dos documentos (`arquivos_lidos`) e o `historico`. Leia por inteiro só os andamentos e documentos novos desde aquela análise (listados no bloco).
- **Refaça pela função desta unidade:** `competencia_*`, `destino_sugerido`, `classificacao`, `prioridade`, o lado da chefia em `pedido` (o despacho que mandou o processo para cá), `documento_<unidade>`, `provavel_resposta`, `fundamentacao` e `pendencias`. A sugestão de resposta da outra (ex.: "encaminhar à GEREST") não vale aqui.
- **Complemente a leitura só onde a função desta unidade pede e a outra não fez.** Ex.: GEREST com projeto, quando a outra não fez a conferência técnica: abra as pranchas e os cálculos (`.claude/regras/pranchas.md`, `.claude/regras/conferencia_tecnica.md`).
- A leitura completa do processo (`.claude/regras/leitura_completa.md`) está cumprida pela análise da outra unidade. Se ela disser que não leu algum documento, leia-o agora.
- Mantenha a profundidade da anterior e acrescente em `historico` o item {"em": "AAAA-MM-DD", "mudou": "Partiu da análise da <UNIDADE> de dd/mm; refeito pela função da unidade"}.
- Em `confianca`, diga que a leitura veio da análise da outra unidade.
