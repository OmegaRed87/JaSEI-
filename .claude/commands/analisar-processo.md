Faça a análise completa do processo $ARGUMENTS seguindo o CLAUDE.md, mesmo que esteja "sem mudança".

Use a coleta mais recente em caixa/ que contenha o processo. Sem análise anterior aproveitável, leia o processo inteiro antes de qualquer conclusão (`.claude/regras/leitura_completa.md`), incluindo o `para_analise.txt` e cada documento de `documentos/` que ele não trouxe por inteiro, e, na incremental (`.claude/regras/incremental.md`), considere lido o documento que a análise rápida ou completa anterior registrou como lido por inteiro, mantenha a conferência anterior mesmo se o original faltar na coleta nova e leia por inteiro os documentos novos, reabertos ou que ela não leu. Consulte os artigos do Regimento e os trechos das normas pertinentes.

Se o pedido for aprovação ou análise de projeto de drenagem (ou ligação de águas pluviais), pavimentação ou terraplenagem e o processo trouxer os cálculos (ou o dimensionamento do pavimento, ou as notas de serviço), grave também `<processo>/calculos_entrada.json` como manda `.claude/commands/conferir-calculos.md` (só os dados, sem refazer as contas). Use no passo 2 a coleta limitada da análise completa.

Olhe o processo como um todo: se a unidade ativa (ou outra unidade técnica) já pediu correções ou documentos em análises, despachos ou ofícios anteriores, confira item por item se o que veio depois atende, como manda a seção "Processo como um todo e pedidos anteriores" do CLAUDE.md, e grave `atendimento_anteriores`.

Grave ou atualize `<processo>/analise.json`, e mostre no terminal só o pedido, a situação na unidade, a sugestão de resposta e as pendências.
