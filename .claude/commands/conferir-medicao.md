Confira a medição de um processo da GERAAM e grave `medicao.json`, seguindo o perfil da unidade (seção "Conferências da unidade", parágrafo "Medição") e as regras invioláveis do CLAUDE.md.

Argumento: $ARGUMENTS  (número do processo)

Regra básica: leia o processo inteiro antes de qualquer conclusão (`.claude/regras/leitura_completa.md`). Triagem não decide; economia não dispensa a leitura.

1. Use a coleta mais recente do processo em caixa/. Em `para_analise.txt`, ache o boletim/planilha de medição do período, o contrato (e aditivos, apostilas, ordem de serviço), as medições anteriores, a memória de cálculo da fiscalização e os documentos exigidos pela CGM e pelos Tribunais de Contas (memorial fotográfico, diário de obras, certidões). Leia o texto em `documentos/NNN_*.txt`; planilhas e pranchas só em imagem, abra e leia os números na figura.
2. Confira:
   - os preços unitários da medição com os preços contratuais (item por item, com aditivos e apostilas);
   - as quantidades medidas no período e as acumuladas contra as contratadas, e o saldo (acumulado maior que o contratado diverge);
   - as quantidades da planilha com a memória de cálculo da fiscalização (os quantitativos são de responsabilidade da fiscalização e da contratada: aponte a diferença, não a corrija);
   - a soma do período com as medições anteriores e a coerência dos totais;
   - se os documentos exigidos estão no processo.
3. Não avalie preço novo nem composição: isso é da GERCON. Se faltar documento ou dado, o item é "não verificável", com o que faltou.
4. Grave `<processo>/medicao.json` na pasta da coleta, em linguagem simples:
```json
{
  "resumo": "duas ou três frases: o que confere, o que diverge, o que falta",
  "itens": [{"item": "Item 3.1 escavação", "situacao": "confere | diverge | não verificável",
             "observacao": "acumulado 120 m³ > contratado 100 m³", "onde": "Boletim de medição (SEI 123), linha 3.1"}],
  "pendencias": ["memorial fotográfico não consta no processo"],
  "alertas": []
}
```
Se houver alertas, registre-os como textos na lista `alertas` da raiz do JSON.
5. Não mexa no `analise.json`. Não rode outros comandos. No fim, uma linha: quantos itens conferem, divergem e não puderam ser verificados.
