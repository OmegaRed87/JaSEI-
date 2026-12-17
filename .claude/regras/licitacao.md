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

- `normas/` (compartilhada): `regimento/`, `_como_citar.txt` e **`gercon/`** (Lei 14.133/2021, Decreto 7.983/2013, Acórdãos TCU 2.622/2013 e 1.977/2013, Súmulas TCU 247, 253, 259 e 263, decretos municipais 963 a 967/2022, Lei 9.525/2014, Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD], INs e OT da CGM, INs e RA do TCM-GO, Manual de Despesa, INs do DNIT de reajuste e riscos, notas técnicas do IBRAOP e o manual do TCU de licitações, 5ª ed.).
- O Projeto Básico padrão da GERCON está em `modelos/gercon/`. Consulte por grep `normas/gercon/tcu_licitacoes_contratos_5a_ed.txt`, que é muito grande.

Em `fundamentacao`, `competencia`, `provavel_resposta`, `pendencias` e nas minutas, abra `normas/gercon/_como_citar.txt` (e `normas/_como_citar.txt` para o Regimento e as normas municipais gerais) e cite a norma pela forma oficial e o dispositivo exato, ex.: "Lei Federal nº 14.133, de 1º de abril de 2021 (Lei de Licitações e Contratos Administrativos), art. 69, § 4º" ou "Regimento Interno da SEINFRA, aprovado pelo Decreto nº 306, de 19 de janeiro de 2021, art. 22, inciso IX". Em `fundamentacao`, depois de cada citação, transcreva entre aspas o trecho essencial, copiado do arquivo da norma (nunca de memória). Use sempre "art. N, inciso X, § Y, alínea z".

Jurisprudência do TCU orienta. A norma municipal aplicável vem primeiro quando houver.

## Pesquisa de preços

A norma se aplica às pesquisas realizadas após a entrada em vigor em 04/12/2026, inclusive em processos em curso. Atos regularmente praticados sob a IN 001/2022, revogada, ficam preservados (arts. 33 a 35).

- JPR com os incisos I a IX, os comprovantes e a memória de cálculo. Conferir assinatura de quem elaborou e aprovação por agente distinto, chefia imediata ou autoridade que autoriza a contratação (art. 6º, §§ 1º e 2º).
- Planilha de Formação de Preço Referencial para série de preços e Planilha de Exclusão de Preços quando houver descarte, com fontes, datas-base, ajustes e arquivos editáveis, além das peças formalizadas e assinadas (art. 7º, caput e §§ 1º a 5º).
- Ordem dos parâmetros em obras (art. 15, I a IV e § 1º): SICRO ou SINAPI até a mediana, com GOINFRA ou outro sistema do art. 16 no inciso I se não houver recursos da União → mídia especializada, tabela federal ou sítios admitidos → contratações similares → base nacional de notas fiscais.
- Edição mais recente disponível e tecnicamente aplicável, com competência, data-base, acesso e ajustes, ou justificativa técnica para edição anterior (art. 18, §§ 2º e 3º).
- Unidade “verba” vedada em regra. Conferir composição dos custos ou orçamento estimado na hipótese excepcional (art. 19, §§ 1º e 2º).
- BDI e encargos compatíveis e detalhados. Conferir se o BDI não foi reduzido apenas pela variação do ISS (art. 19, §§ 3º a 5º).
- Aditivo sem preço unitário no contrato: aplicar a relação geral proposta/orçamento-base ao preço referencial ou de mercado vigente no aditamento e demonstrar que o desconto global não foi reduzido em favor do contratado (art. 23, §§ 3º e 4º).
- Prorrogação, aditivo de reequilíbrio (inclusive por materiais betuminosos), pagamento por indenização sem contrato, adesão a ata de registro de preços ou contratação direta: veja antes se há parecer referencial da PGM em `normas/pareceres_pgm/_indice.txt` (regra em `.claude/regras/biblioteca_normas.md`). Se o caso couber, o checklist do parecer guia a conferência dos documentos e a sugestão inclui a declaração de enquadramento da autoridade.
- Cotações subsidiárias apenas para itens sem referência adequada, com composição e justificativa técnica, documentos de origem e solicitação a pelo menos 3 fornecedores. Conferir o prazo de até 6 meses antes do edital ou da autorização da contratação direta (IN 004/2026-SEMAD, art. 17, I a III e §§ 1º a 3º).

## Palavras-chave

Preencha `palavras_chave` com 4 a 10 termos curtos tirados dos documentos: obra e local ("Av. João Leite", "Rua da Divisa"), contrato, ata, pregão ou concorrência ("Concorrência 12/2026", "ARP 05/2025"), empresa, tabela e data-base ("SICRO jul/2026"), assunto ("BDI", "índices econômicos", "reequilíbrio"). Termos genéricos ficam de fora.
