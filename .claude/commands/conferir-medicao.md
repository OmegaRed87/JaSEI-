Confira a medição de um processo da GERAAM e grave `medicao.json`, seguindo o perfil da unidade (seção "Conferências da unidade", parágrafo "Medição") e as regras invioláveis do CLAUDE.md.

Argumento: $ARGUMENTS  (número do processo)

Regra básica: leia o processo inteiro antes de qualquer conclusão (`.claude/regras/leitura_completa.md`). Triagem não decide; economia não dispensa a leitura.

0. **Órgão da obra.** Veja de quem é o contrato. Obra da SEINFRA: confira tudo (parte técnica e documental). Obra ou contrato de outra secretaria ou órgão (a SEINFRA só dá apoio técnico): confira só a parte técnica (preços × contrato, quantidades, acumulado, saldo, memória de cálculo); a parte documental (certidões, diário de obras, memorial fotográfico, garantias, regularidade fiscal, liquidação) é do órgão de origem — não a exija, não a liste em "pendencias" e diga no resumo que ela fica com o órgão de origem.
1. **Medições anteriores.** Se esta não é a 1ª medição do contrato, leia as anteriores antes de concluir (cada medição tem processo próprio no SEI). Procure, nesta ordem, parando quando tiver todas:
   a. `medicoes/` (arquivo das medições já conferidas pelo robô, um JSON por processo): Grep pelo número do contrato e pelo nome da contratada;
   b. `caixa/_mapa.tsv` (Grep pelo contrato, pela contratada e pelo objeto) e os `medicao.json`/`analise.json` das pastas desses processos em `caixa/`;
   c. os processos citados neste processo: andamentos ("Relacionado ao processo…"), ofícios, despachos e o boletim que remetem à medição anterior.
   Processo de medição anterior que você identificou mas cuja pasta não existe em `caixa/`: ponha o número em `"buscar"` (lista no JSON). O robô lê esses processos no SEI e pede a conferência de novo, uma vez. Na 2ª vez, o que ainda faltar vira "não verificável" no acumulado, com o número do processo que faltou.
   Se o robô fornecer `medicao.parcial.json` na raiz do recorte, leia e incorpore essa primeira passada validada. Use as medições anteriores lidas que o robô incluiu no recorte para completar a conferência do acumulado e do saldo. Registre o que depende de uma medição indisponível como "não verificável", com o número do processo. Grave `"buscar": []` na segunda passada.
2. Use a coleta mais recente do processo em caixa/. Em `para_analise.txt`, ache o boletim/planilha de medição do período, o contrato (e aditivos, apostilas, ordem de serviço), as medições anteriores, a memória de cálculo da fiscalização e os documentos exigidos pela CGM e pelos Tribunais de Contas (memorial fotográfico, diário de obras, certidões). Leia o texto em `documentos/NNN_*.txt`; planilhas e pranchas só em imagem, abra e leia os números na figura.
3. Confira:
   - os preços unitários da medição com os preços contratuais (item por item, com aditivos e apostilas);
   - as quantidades medidas no período e as acumuladas contra as contratadas, e o saldo (acumulado maior que o contratado diverge);
   - as quantidades da planilha com a memória de cálculo da fiscalização (os quantitativos são de responsabilidade da fiscalização e da contratada: aponte a diferença, não a corrija);
   - a soma do período com as medições anteriores e a coerência dos totais;
   - o total executado (acumulado das anteriores + este período) e o que falta executar, por item e no valor do contrato (com aditivos);
   - se os documentos exigidos estão no processo (só em obra da SEINFRA; ver passo 0).
   - Cruze o valor do contrato, proposta, boletim, demonstrativo, NF, empenho e liquidação, inclusive extenso × numeral, reajuste e glosa. Mostre os números de cada lado e o documento de origem.
   - Cruze o número da NF em todos os lugares, inclusive nos títulos dos documentos. Compare números do contrato, portaria, pregão, empenho, CNPJ e dados bancários entre as peças correspondentes.
   - Cruze as datas de assinatura do contrato, vigência, OS/OF, entrega, NF, atesto e recebimentos. Verifique cada certidão tanto na data da NF quanto na data da conferência. Distinga falta de cobertura de vencimento posterior.
   - Compare a portaria de designação com os signatários de cada peça. Distinga nome escrito de assinatura de fato.
   - Leia o art. 19 em `normas/gercon/in_cgm_002_2016_obras.txt` e confira as alíneas aplicáveis. Identifique o processo da contratação (por exemplo, “Processo-base:” nos documentos) e leia o contrato e o Termo de Referência na pasta local mais recente dele, se houver. Confira as exigências próprias e registre cláusula ou item. Se a pasta ou as peças faltarem, diga o que ficou sem verificação.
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
  "alertas": [],
  "processo_base": "25.18.000003075-0 ou null",
  "numero_contrato": "número/ano",
  "sei_contrato": "número do documento",
  "contratada": "razão social",
  "cnpj": "CNPJ da contratada",
  "modalidade_licitacao": "modalidade e número",
  "objeto": "objeto resumido",
  "unidade_destino": "nome da unidade",
  "situacao": "CONFORME | CONFORME COM RESSALVAS | PENDENTE DE SANEAMENTO | NÃO CONFORME",
  "valor_pi": "R$ ...",
  "reajuste": "R$ ...",
  "glosa": "R$ ...",
  "valor_bruto": "R$ ...",
  "valor_por_extenso": "valor bruto por extenso",
  "observacao_valor_bruto": "condições à liquidação ou retenções a conferir, com itens 5.x",
  "calculo_medicao": "quantidade × preço unitário = valor, quando houver uma conta sintética",
  "valores": [{"documento": "tipo e número", "sei": "número do documento", "valor": "valor", "conferencia": "resultado do cruzamento"}],
  "vigencia": "início a fim, base da contagem e situação",
  "cronologia": [{"etapa": "ato", "data": "data ou período", "sei": "número do documento", "verificacao": "resultado"}],
  "ato_designacao": "portaria e número/ano",
  "sei_designacao": "número do documento",
  "signatarios": [{"funcao": "função", "responsavel": "nome e matrícula ou registro", "pecas": "peças assinadas", "situacao": "resultado"}],
  "data_nf": "dd/mm/aaaa",
  "data_conferencia": "dd/mm/aaaa",
  "certidoes": [{"certidao": "tipo", "sei": "número do documento", "validade": "início a fim", "na_nf": "situação", "na_conferencia": "situação"}],
  "art19": [{"alinea": "letra(s)", "documento": "peça exigida", "sei": "número do documento", "situacao": "resultado e item 5.x se houver"}],
  "pecas_contrato": [{"documento": "peça e cláusula ou item do TR", "sei": "número do documento", "situacao": "resultado e item 5.x se houver"}],
  "achados": [{"tipo": "Pendência | Ressalva", "titulo": "título curto", "sei": "número do documento",
               "descricao": "divergência e evidências", "providencia": "o que fazer", "responsavel": "quem deve fazer"}],
  "conclusao": "síntese do que confere e do que condiciona o prosseguimento, com valor e fundamento nos autos",
  "encaminhamento_sintese": "uma frase para o quadro inicial",
  "encaminhamento": "parágrafo final com unidade de destino, diligências e condições de prosseguimento"
}
```
Use texto simples nos campos do despacho e números SEI sem prefixo. Preencha com null o que não for conhecido
e use listas vazias quando não houver itens. Ordene os achados com pendências primeiro e use a mesma
numeração (5.1, 5.2...) em todas as referências. Para obra de outro órgão, mantenha o escopo do passo 0
e identifique o que cabe ao órgão de origem. Use [CONFERIR] quando o servidor precisar completar informação
essencial para a minuta. Se houver alertas, registre-os como textos na lista `alertas` da raiz do JSON.
6. Não mexa no `analise.json`. Não rode outros comandos. No fim, uma linha: quantos itens conferem, divergem e não puderam ser verificados.
