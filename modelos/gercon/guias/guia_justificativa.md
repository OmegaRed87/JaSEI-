# Guia de estilo — JUSTIFICATIVA (GERCON / SEINFRA)

**Base lida:** pasta `04-Justificativas`: 2026: 0; 2025: 3 (duas versões da Justificativa Técnica 001/2025 – PTS Cascavel/Decreto 30 e a resposta ao Ofício CE GIGOV/GO 4912/2025); 2024: 6 (todas). **Complemento:** 3 Justificativas do Preço Referencial (JPR) lidas nas pastas de processo (Av. João Leite R07/2026; PECs R01/R02) e 2 Justificativas Técnicas da GEREST (EIV/IPHAN) para comparar; JPR e justificativas de dispensa aparecem como anexos em ≈ 35 despachos 2025–2026.

## 1. Subtipos

| Subtipo | Quem assina | Freq. |
|---|---|---|
| **Justificativa do Preço Referencial (JPR)** — exigida em todo orçamento de licitação | orçamentista (CREA) | em todo pacote (≈ 25–30/ano) |
| **Justificativa técnica de atualização de orçamento** (nova data-base/BDI) enviada à Caixa | gerente + diretora | 2–3/ano |
| **Justificativa técnica de prosseguimento de licitação/contrato** (Decreto municipal 30/2025 – reavaliação) | gerente + diretora | pontual (2025) |
| **Resposta a apontamentos da Caixa** (reprogramação, suspensiva) | gerente/engenheiro | 2–4/ano |
| Justificativas técnicas de dispensa de EIV / IPHAN / desapropriação | engenheiro/arquiteto (às vezes GEREST/GERAAM) | em todo pacote de CMEI/escola |
| Justificativa de preço fora do SINAPI/SICRO ("AS – atribuído São Paulo", cotação) | orçamentista | sob diligência |
| Justificativa administrativa (horas extras para a CGM) | gerente | 1–2/ano |

## 2. Estruturas

### 2.1 JPR — roteiro obrigatório da IN SEMAD 001/2022 (sete incisos, títulos transcritos)
```
JUSTIFICATIVA DO PREÇO REFERENCIAL
(Instrução Normativa nº 001/2022 da Secretaria Municipal de Administração)
I – Da descrição sintética do objeto … e do orçamento disponível …
II – Os parâmetros de pesquisa utilizados.        → projeto executivo; tabelas DNIT/SINAPI/GOINFRA; cotações para insumos fora das tabelas; ANP para betuminosos (+ICMS 17%, PIS 0,65%, COFINS 3%); BDI pela IN TCM-GO 09/2023 e Acórdão TCU 2.622/2013 com ISS municipal (art. 9º §3º IN SEMAD 01/2022)
III – O critério de julgamento utilizado.          → "maior desconto" (concorrência de obra)
IV – O método estatístico aplicado …              → "não foi elaborada por método estatístico, sendo realizada conforme Projeto Executivo"
V – Motivação da metodologia …                    → levantamento de quantitativos do projeto
VI – Motivação da escolha dos fornecedores (art. 23 §1º IV Lei 14.133) → "Não se aplica…" (obras seguem o §2º)
VII – Conclusão apontando o preço referencial.    → valor em algarismos e por extenso
Goiânia aos DD dias do mês de MMMM do ano de AAAA. + nome + CREA
```
Diligências da PGM/GERELA exigem a JPR "elaborada e assinada por profissional registrado no CREA" e com "sucinto relatório descritivo da via percorrida na busca por uma cesta de preços" (IN SEMAD 001/2022 arts. 5º, 8º e 9º).

### 2.2 Justificativa técnica (Caixa / atualização de orçamento)
Título "JUSTIFICATIVA". Parágrafo de contexto ("Informamos que a Concorrência Eletrônica nº 0012/2023 … restou fracassada."), motivo, providência ("promovemos a atualização da data base da planilha orçamentária e do BDI utilizado, considerando o tempo decorrido desde sua aprovação nessa Caixa Econômica Federal"), detalhe técnico (de SINAPI ABRIL/2023 para SINAPI MARÇO/2024; BDI GOINFRA 05/2024; substituição de código excluído), pedido ("encaminhamos a Planilha Orçamentária atualizada para nova análise e aprovação"). Fecho com local/data por extenso + gerente + diretora.

### 2.3 Justificativa técnica de prosseguimento (modelo Decreto 30/2025)
Tópicos numerados seguindo os requisitos do decreto: 1. Mérito e oportunidade; 2. Ação pretendida e benefícios de interesse público; 3. Natureza dos serviços e justificativas técnicas; 4. Valor total com data-base e critério, compatibilidade com mercado (IN SEMAD 001/2022); 5. Prazo de vigência e valor por exercício; 6. Fontes de recursos (contrato de repasse, sem contrapartida); 7. Importância e economicidade (risco de devolução de recursos federais, dano ao erário); 8. Conclusão ("Concluímos, portanto, pelo prosseguimento da presente licitação.").

### 2.4 Resposta a apontamentos (Caixa / órgão de controle)
"Em resposta a CE GIGOV/GO Nº …, no que compete a esta diretoria temos a informar:" + "Item 2.1 (transcreve-se): “…”" + resposta + "Concluímos informando que foram sanados todos os apontamentos …".

## 3. Base legal usada
IN SEMAD 001/2022 (pesquisa de preços sob a Lei 14.133); IN TCM-GO 09/2023 (art. 23 §2º da Lei 14.133 — ordem de prioridade das tabelas; priorizar preços com origem GO, não "AS – atribuído São Paulo"); Acórdão TCU 2.622/2013; Portaria DNIT 1977/2017 (betuminosos); Decreto municipal 30/2025; Portaria MCID 75/2025 (trabalho social).

## 4. Evitar
- Deixar marcas de rascunho ("(MANTÉM?)" aparece três vezes na Justificativa 001/2025) e rodapé de outro órgão ("semob.gabinete@hotmail.com", "Página 7 de 8").
- Citar IN TCM 10/2015 ou IN CGM 01/2018 (8.666) na JPR — já gerou diligência (PECs, 2024).
- No inciso VI, afirmar só "não se aplica" sem dizer que obras seguem o art. 23, §2º (ordem SINAPI/SICRO → tabelas oficiais/mídia especializada → contratações similares → base nacional de notas fiscais).
- Data-base não declarada.

## 5. Exemplos
- `justificativa_preco_referencial-2026.txt` — JPR (Av. João Leite, R07, out/2026).
- `justificativa_003-2024.txt` — atualização de orçamento enviada à Caixa (data-base/BDI).
- `justificativa_tecnica_001-2025.txt` — prosseguimento de licitação (Decreto 30/2025; recurso federal).
