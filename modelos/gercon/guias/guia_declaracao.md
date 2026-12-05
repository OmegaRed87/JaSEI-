# Guia de estilo — DECLARAÇÃO (GERCON / SEINFRA)

**Base lida:** pasta `03-Declarações`: 2026: 0 legível (1 arquivo de bloqueio); 2025: 4 (2 versões da Declaração Caixa Cascavel em PDF + docx, Declaração de Licença Prêmio); 2024: 8 (declarações de atividades/experiência de servidores; 4 em .doc antigo com extração parcial); 2023: 5 (titularidade). **Complemento (as declarações técnicas não ficam nessa pasta, ficam no processo):** 7 declarações de compatibilidade/vantajosidade lidas nas pastas de processo `GERCON/23.18.000001744-2_Av. João Leite` (R07, out/2026) e `GERCON/23.18.000001318-8_Licitação Conclusão PECs` (2023), e citadas em ≈ 40 despachos 2025–2026 como anexos do pacote de licitação.

## 1. Dois grupos

### A) Declarações técnicas do orçamento (as que importam para o bot)
Assinadas **pelo responsável técnico do orçamento** (engenheiro, com CREA), não pela chefia. Sem número. Integram todo pacote de licitação de obra junto com a ART do orçamento e a Justificativa do Preço Referencial.

1. **Declaração de Compatibilidade de Preços** — texto fixo:
   "Declaro para os devidos fins e em cumprimento ao estabelecido na Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD], art. 6º, inciso IX, que os preços referenciais constantes das Planilhas de Formação de Preços visando subsidiar a Contratação de Empresa para <OBJETO>, estão de acordo com os fornecidos pelas Tabelas Referenciais (DNIT/SINAPI/GOINFRA/ANP) ou averiguados por ocasião da Pesquisa de Preços realizada com o fim de alcançar os valores praticados no mercado local/regional atualmente. / Por ser verdade assino a presente declaração." + nome, "ENGENHEIRO CIVIL CREA …", matrícula, "Goiânia aos DD dias do mês de MMMM do ano de AAAA."
   - Variante de **reprogramação/aditivo**: "Declaração de Compatibilidade de Preços e Manutenção do Desconto Global" — declara compatibilidade dos preços unitários da planilha de reprogramação com referenciais de mercado e tabelas oficiais **e** manutenção do desconto global ofertado (art. 128 da Lei 14.133) — pedida em parecer jurídico (Despacho 030/2026).
2. **Declaração de Vantajosidade** (onerada × desonerada) — texto fixo:
   "Com relação ao orçamento visando subsidiar a contratação de <OBJETO>, informamos que após verificação das planilhas com encargos desonerados e onerados referência <TABELA MÊS/ANO> e <TABELA MÊS/ANO>, foi constatado que a tabela mais vantajosa ao município é a <onerada|desonerada> conforme demonstrado no quadro abaixo:" + quadro Tabela | BDI Normal | BDI Reduzido | Valor Final do Orçamento (duas linhas). A planilha escolhida aparece nos anexos como "Planilha Orçamentária Onerada – Vantajosa".
3. **Declaração de que o orçamento foi revisado em seus aspectos orçamentários** (exigência da Caixa em convênio — CE GIGOV item 1.4): explica origem das quantidades, ARTs dos projetos e do orçamento original, tabelas usadas (SINAPI/CAIXA, SICRO/DNIT) e conclui "Dessa forma, o orçamento foi devidamente revisado em seus aspectos orçamentários."
4. Citadas, mas como **Justificativa Técnica** (ver guia_justificativa): dispensa de EIV (art. 45, IV, Lei 14.133 e IN TCM-GO 09/2023 art. 7º VII), dispensa de aprovação no IPHAN (art. 45, V; art. 7º VIII), dispensa de desapropriação (art. 7º VI). Outras declarações pedidas em diligência: Declaração de ISSQN, Declaração de Consulta à Ata de Registro de Preços, declaração de observância da Lei municipal 9.645/2015 (licitação sustentável).
   - "Declaração de **disponibilidade** orçamentária" **não é emitida pela GERCON**: a adequação orçamentária, pré-empenho e solicitação financeira são pedidos à Diretoria Administrativa (Despacho 019/2025, art. 6º, XXIII, "j", Lei 14.133).

### B) Declarações administrativas de pessoal
Licença-prêmio sem substituição, atividades exercidas pelo servidor, experiência profissional, titularidade. Fórmula: "A Gerência de Contratos e Convênios, por meio do presente instrumento, vem declarar que o servidor <NOME> - Matrícula …, …" + "GERÊNCIA DE CONTRATOS E CONVÊNIOS, aos DD dias do mês de MMMM do ano de AAAA." + gerente + diretora.

## 2. Cabeçalho e assinatura
Cabeçalho de 3 linhas (Secretaria / Diretoria / Gerência). Título centralizado em caixa alta. Data em "Goiânia aos DD dias do mês de MMMM do ano de AAAA" (técnicas) ou "GERÊNCIA DE CONTRATOS E CONVÊNIOS, aos …" (administrativas). Assinatura com nome em caixa alta + "Eng. Civil CREA-GO …".

## 3. Base legal
IN 004/2026-SEMAD, art. 6º, IX (compatibilidade com o mercado); IN TCM-GO 09/2023; Lei 14.133/2021, art. 23 §2º (parâmetros) e art. 128 (desconto). **Desatualizado:** declarar "em cumprimento à Instrução Normativa CGM nº 001/2018" — essa IN servia à Lei 8.666; a GERCON já foi diligenciada por isso (CMEI Criança Feliz, 2024) e passou a adotar modelos sob a IN 001/2022, revogada.

## 4. Evitar
- Declarar tabela sem mês/ano de referência; quadro com números quebrados (o PDF da vantajosidade de 2026 tem "R$ 13.1 24.51 9,22" por erro de digitação/espaço).
- Data do documento diferente da data-base atualizada (sempre refazer a declaração quando o orçamento é atualizado — os despachos de atualização sempre reanexam as duas declarações).
- Letra "A" solta antes de "Em atenção…" (Declaração Caixa 2025).

## 5. Exemplos
- `declaracao_compatibilidade_precos-2026.txt`
- `declaracao_vantajosidade-2026.txt`
- `declaracao_orcamento_revisado-2025.txt` (Caixa / convênio)
- `declaracao_licenca_premio-2025.txt` (administrativa)
