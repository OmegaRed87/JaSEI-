# Diligências e instrução de licitação

Leia quando houver pedido de licitação, instrução contratual ou diligência sobre essas matérias.

## Documento do pedido

Em diligência de licitação, o interessado é o órgão que diligencia (ex.: SEMAD/GERELA, PGM) e o pedido é a lista de itens.

## Processo como um todo

1. Ache as diligências e pedidos anteriores sobre a instrução (PGM, SEMAD/GERELA, CGM, TCM, SEFAZ, Comitê de Gastos) com grep em `para_analise.txt`, `andamentos.txt` e `processo_completo.txt` ("Diligência", "Parecer Jurídico", "recomenda", "solicita", "condicionante", "conclusão").
2. Para cada item pedido (número e origem, ex.: "conclusão 'e' do Parecer Jurídico nº 4734/2026 (SEI 11201582)"), confira nas respostas e revisões apresentadas depois, seguindo a regra comum.

## Sugestão de resposta

Em diligência, responda **item por item**, na ordem do documento que diligencia, e diga quais peças precisam de nova revisão (orçamento onerado/desonerado, memória de cálculo, justificativa do preço referencial, encargos, cotações, declarações, matriz de riscos, Projeto Básico, minuta do edital). Parte que cabe a outra gerência: diga qual e o que ela precisa informar.

## Acervo e citação por extenso

- `normas/` (compartilhada): `regimento/`, `_como_citar.txt` e **`gercon/`** (Lei 14.133/2021, Decreto 7.983/2013, Acórdãos TCU 2.622/2013 e 1.977/2013, Súmulas TCU 247, 253, 259 e 263, decretos municipais 963 a 967/2022, Lei 9.525/2014, IN 001/2022-SEMAD, INs e OT da CGM, INs e RA do TCM-GO, Manual de Despesa, INs do DNIT de reajuste e riscos, notas técnicas do IBRAOP e o manual do TCU de licitações, 5ª ed.).
- O Projeto Básico padrão da GERCON está em `modelos/gercon/`. Consulte por grep `normas/gercon/tcu_licitacoes_contratos_5a_ed.txt`, que é muito grande.

Em `fundamentacao`, `competencia`, `provavel_resposta`, `pendencias` e nas minutas, abra `normas/gercon/_como_citar.txt` (e `normas/_como_citar.txt` para o Regimento e as normas municipais gerais) e cite a norma pela forma oficial e o dispositivo exato, ex.: "Lei Federal nº 14.133, de 1º de abril de 2021 (Lei de Licitações e Contratos Administrativos), art. 69, § 4º" ou "Regimento Interno da SEINFRA, aprovado pelo Decreto nº 306, de 19 de janeiro de 2021, art. 22, inciso IX". Em `fundamentacao`, depois de cada citação, transcreva entre aspas o trecho essencial, copiado do arquivo da norma (nunca de memória). Use sempre "art. N, inciso X, § Y, alínea z".

Jurisprudência do TCU orienta. A norma municipal aplicável vem primeiro quando houver.

## Palavras-chave

Preencha `palavras_chave` com 4 a 10 termos curtos tirados dos documentos: obra e local ("Av. João Leite", "Rua da Divisa"), contrato, ata, pregão ou concorrência ("Concorrência 12/2026", "ARP 05/2025"), empresa, tabela e data-base ("SICRO jul/2026"), assunto ("BDI", "índices econômicos", "reequilíbrio"). Termos genéricos ficam de fora.
