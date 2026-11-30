Confira a medição de um processo da GERAAM e grave `medicao.json`, seguindo o perfil da unidade (seção "Conferências da unidade", parágrafo "Medição") e as regras invioláveis do CLAUDE.md.

Argumento: $ARGUMENTS  (número do processo)

Regra básica: leia o processo inteiro antes de qualquer conclusão (`.claude/regras/leitura_completa.md`). Triagem não decide; economia não dispensa a leitura.

0. **Órgão da obra.** Veja de quem é o contrato. Obra da SEINFRA: confira tudo (parte técnica e documental). Obra ou contrato de outra secretaria ou órgão (a SEINFRA só dá apoio técnico): confira só a parte técnica (preços × contrato, quantidades, acumulado, saldo, memória de cálculo); a parte documental (certidões, diário de obras, memorial fotográfico, garantias, regularidade fiscal, liquidação) é do órgão de origem — não a exija, não a liste em "pendencias" e diga no resumo que ela fica com o órgão de origem.
1. **Medições anteriores.** Se esta não é a 1ª medição do contrato, leia as anteriores antes de concluir (cada medição tem processo próprio no SEI). Procure, nesta ordem, parando quando tiver todas:
   a. `medicoes/` (arquivo das medições já conferidas pelo robô, um JSON por processo): Grep pelo número do contrato e pelo nome da contratada;
   b. `caixa/_mapa.tsv` (Grep pelo contrato, pela contratada e pelo objeto) e os `medicao.json`/`analise.json` das pastas desses processos em `caixa/`;
   c. os processos citados neste processo: andamentos ("Relacionado ao processo…"), ofícios, despachos e o boletim que remetem à medição anterior.
   Processo de medição anterior que você identificou mas cuja pasta não existe em `caixa/`: ponha o número em `"buscar"` (lista no JSON). O robô lê esses processos no SEI e pede a conferência de novo, uma vez. Na 2ª vez, o que ainda faltar vira "não verificável" no acumulado, com o número do processo que faltou.
2. Use a coleta mais recente do processo em caixa/. Em `para_analise.txt`, ache o boletim/planilha de medição do período, o contrato (e aditivos, apostilas, ordem de serviço), as medições anteriores, a memória de cálculo da fiscalização e os documentos exigidos pela CGM e pelos Tribunais de Contas (memorial fotográfico, diário de obras, certidões). Leia o texto em `documentos/NNN_*.txt`; planilhas e pranchas só em imagem, abra e leia os números na figura.
3. Confira:
   - os preços unitários da medição com os preços contratuais (item por item, com aditivos e apostilas);
   - as quantidades medidas no período e as acumuladas contra as contratadas, e o saldo (acumulado maior que o contratado diverge);
   - as quantidades da planilha com a memória de cálculo da fiscalização (os quantitativos são de responsabilidade da fiscalização e da contratada: aponte a diferença, não a corrija);
   - a soma do período com as medições anteriores e a coerência dos totais;
   - o total executado (acumulado das anteriores + este período) e o que falta executar, por item e no valor do contrato (com aditivos);
   - se os documentos exigidos estão no processo (só em obra da SEINFRA; ver passo 0).
4. Não avalie preço novo nem composição: isso é da GERCON. Se faltar documento ou dado, o item é "não verificável", com o que faltou.
5. Grave `<processo>/medicao.json` na pasta da coleta, em linguagem simples:
```json
{
  "resumo": "duas ou três frases: o que confere, o que diverge, o que falta",
  "contrato": "nº do contrato e contratada (ex.: 045/2025 - Construtora X)",
  "medicao": "nº desta medição e período (ex.: 4ª medição, 01/09 a 30/09/2026)",
  "orgao": "SEINFRA, ou o órgão de origem da obra",
  "anteriores": [{"medicao": "3ª", "processo": "26.18.000001234-5", "valor": "R$ 120.000,00", "onde": "medicoes/ | caixa/ | não encontrada"}],
  "totais": {"contratado": "R$ ...", "acumulado_anterior": "R$ ...", "periodo": "R$ ...", "executado": "R$ ...", "a_executar": "R$ ...", "executado_pct": "62 %"},
  "buscar": [],
  "itens": [{"item": "Item 3.1 escavação", "situacao": "confere | diverge | não verificável",
             "observacao": "acumulado 120 m³ > contratado 100 m³", "onde": "Boletim de medição (SEI 123), linha 3.1"}],
  "pendencias": ["memorial fotográfico não consta no processo"],
  "alertas": []
}
```
Se houver alertas, registre-os como textos na lista `alertas` da raiz do JSON.
6. Não mexa no `analise.json`. Não rode outros comandos. No fim, uma linha: quantos itens conferem, divergem e não puderam ser verificados.
