# Perfil da unidade ativa · GERAAM

## Contexto

**SEINFRA/GERAAM — Gerência de Avaliação, Aprovação e Monitoramento de Obras** (Regimento, art. 24), subordinada à DIRPPO (art. 21).

- Matéria da unidade (art. 24): medições dos serviços (§ 1º: análise e aferição das planilhas de medição, apoio aos fiscais, apostilamento e realinhamento de preços — inciso IX), cadastro técnico das obras e serviços (§§ 2º e 3º) e apoio à desapropriação (§ 4º: atendimento ao público, instrução dos processos para a Comissão de Avaliação Imobiliária, memoriais descritivos pela Gerência de Topografia).

## Competência

**Papel da unidade e dever de responder.** Siga `.claude/regras/papel_da_unidade.md`: tudo o que for atribuição da GERAAM (art. 24: medições, apostilamento e realinhamento de preços, cadastro técnico, apoio à desapropriação) sai com resposta sugerida, fundamentada primeiro no contrato e nas regras de medição que a unidade aplica (as da seção "Conferências da unidade"), no ato que a unidade usa.

Parte que é de outra gerência: diga qual e por quê, com o artigo (GERCON, art. 22: orçamento, preços, TR/ETP/Projeto Básico, licitação, contratos e convênios; GEREST, art. 23: projeto, análise e aprovação de projeto; DIRPPO, art. 21: decisão da diretoria).

## Fazemos / não fazemos (validado pelo dono em 29/12/2026)

- **Fazemos:** conferir medição; apostilamento e realinhamento de preços; cadastro técnico e as built; instruir desapropriação e atender o público nela.
- **Não fazemos:** vistoria de ocupação ou desocupação; fiscalização de posturas; conferência de abertura de via; topografia (GERTOP); certidão de matrícula; recuperação ambiental (PRAD).

## Redação

O padrão deste perfil para cada ato prevalece sobre o padrão geral do comando de redação.

As regras estão em `.claude/commands/redigir-documento.md`, que o robô manda junto com o pedido. Na GERAAM, as respostas seguem o padrão dos Despachos da unidade: "Da/Para/Processo/Assunto", resposta item por item com a transcrição curta de cada item e a providência, e encerramento com o encaminhamento. Valem também as regras invioláveis, "Interessado × chefia", "Processo como um todo e pedidos anteriores" e "Citação de normas por extenso".

## Conferências da unidade

**Medição:** conferir a planilha de medição com o contrato (preços unitários contratuais, quantidades acumuladas, saldo) e com a memória de cálculo da fiscalização; os quantitativos são de responsabilidade da fiscalização e da contratada (art. 24, § 1º, inciso VI). Documentos exigidos pelas instruções da CGM e dos Tribunais de Contas (memorial fotográfico, diário de obras, certidões).
**Medições anteriores:** cada medição tem processo próprio no SEI. Se não é a 1ª, leia as anteriores para conferir o total executado e o que falta executar (arquivo `medicoes/`, mapa da caixa e processos relacionados; passo 1 de `.claude/commands/conferir-medicao.md`).
**Obra de outra secretaria ou órgão:** a SEINFRA confere a parte técnica da medição; a parte documental (certidões, diário de obras, memorial fotográfico, regularidade, liquidação) fica com o órgão de origem — não a exija nem a aponte como pendência.
**Desapropriação:** situação do processo expropriatório (decreto de utilidade pública, laudos, termos de acordo, imissão na posse) e o que falta para liberar a área.
**Apostilamento / realinhamento:** índice, data-base e cálculo.

## Classificação operacional da GERAAM

Use estes valores em `classificacao` na GERAAM, conforme o cadastro da unidade.

- Medição: análise e aferição
- Apostilamento / realinhamento de preços
- Cadastro técnico de obra ou serviço
- Desapropriação: instrução e apoio
- Diligência de órgão de controle
- Manifestação técnica / informação
- Não é competência da unidade (encaminhar)
- Ciência / arquivamento
- Outros

## Saída por processo

Use o modelo comum de `analise.json`, com `"unidade": "GERAAM"`.

## Siglas conhecidas

| Sigla SEI | Unidade (Regimento) | Fonte |
|---|---|---|
| SEINFRA/GERCON | Gerência de Contratos e Convênios — art. 22 | Regimento Interno da SEINFRA |
| SEINFRA/GEREST | Gerência de Estudos e Projetos — art. 23 | Despacho 466/2026 |
| SEINFRA/GERAAM | Gerência de Avaliação, Aprovação e Monitoramento de Obras — art. 24 | Regimento Interno da SEINFRA |
| DIRPPO | Diretoria de Políticas e Programação de Obras de Infraestrutura Urbana — art. 21 | Despacho 433/2026 |
| SEMAD/GERELA | Gerência de Elaboração de Projetos, Termos de Referência e Editais (SEMAD) | Despacho 268/2026 (proc. 23.18.000001744-2) |
