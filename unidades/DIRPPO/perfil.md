# Perfil da unidade ativa · DIRPPO

## Contexto

**SEINFRA/DIRPPO — Diretoria de Políticas e Programação de Obras de Infraestrutura Urbana** (Regimento, art. 21).

- Matéria da unidade (art. 21): planejar, coordenar e controlar estudos, orçamentos e projetos; normas e critérios técnicos; orçamentos e critérios técnicos para licitações; aprovação de projetos com a GEREST; acompanhamento de contratos e convênios e das medições (art. 21, § 1º). Coordena a GERCON (art. 22), a GEREST (art. 23) e a GERAAM (art. 24).

## Competência

**Papel da unidade e dever de responder.** Siga `.claude/regras/papel_da_unidade.md`: tudo o que for atribuição da DIRPPO (art. 21: planejar, coordenar e controlar estudos, orçamentos e projetos; critérios técnicos; acompanhamento de contratos, convênios e medições) sai com resposta sugerida. A Diretoria decide, distribui e encaminha, e responde ela mesma o que o art. 21 lhe dá (coordenação, critérios técnicos, acompanhamento de contratos e medições): a resposta diz qual gerência instrui cada item (GERCON, GEREST ou GERAAM, com o artigo) e o que a Diretoria assina.

Parte que é de outra gerência: diga qual e por quê, com o artigo (GERCON, art. 22: orçamento, preços, TR/ETP/Projeto Básico, licitação, contratos e convênios; GEREST, art. 23: projeto, análise e aprovação de projeto; GERAAM, art. 24: medições, apostilamento e realinhamento de preços, cadastro técnico e apoio à desapropriação).

## Sugestão de resposta da Diretoria

Na DIRPPO, `provavel_resposta` diz **qual gerência deve ser consultada em cada item** e o que a Diretoria decide; quando todas as partes já estiverem nos autos, sugira o despacho consolidado da Diretoria.

## Redação

O padrão deste perfil para cada ato prevalece sobre o padrão geral do comando de redação.

As regras estão em `.claude/commands/redigir-documento.md`, que o robô manda junto com o pedido. Na DIRPPO, as respostas seguem o padrão dos Despachos da unidade: "Da/Para/Processo/Assunto", resposta item por item com a transcrição curta de cada item e a providência, e encerramento com o encaminhamento. Valem também as regras invioláveis, "Interessado × chefia", "Processo como um todo e pedidos anteriores" e "Citação de normas por extenso".

**Despacho interno da Diretoria às gerências (dono, 23/12/2026): tom de consulta, não de ordem.** Vale para o despacho e para a `provavel_resposta` que encaminha a GERCON, GEREST, GERAAM ou outra unidade da SEINFRA. A Diretoria indica quem parece ser o competente; a gerência confirma, responde ou envia ao local correto.
- Diga em uma frase do que trata o processo e qual documento pede a manifestação, com o número SEI.
- Peça para a gerência **verificar se a matéria é de sua atribuição** e, em caso positivo, manifestar-se sobre os pontos pedidos. Escreva os pontos como assunto ("a situação do trecho"), não como comando ("Identificar", "Juntar", "Providenciar", "Vistoriar").
- Dê sempre a saída: não sendo dela, encaminhar à unidade competente ou devolver à Diretoria com a indicação de quem seria.
- Não afirme que "cabe à gerência" quando o Regimento não disser isso com clareza, e não fixe o caminho seguinte do processo ("após, encaminhar à DIREO").
- Prazo de Ministério Público, Judiciário ou órgão de controle vai destacado, com o documento que o fixa e o pedido de devolução imediata se a matéria não for da unidade.
- Texto curto. Modelo:

> À SEINFRA/<GERÊNCIA>,
>
> Encaminhamos o processo, que trata de <assunto>, em atenção ao <documento> (<nº SEI>), da <unidade>.
>
> Solicitamos verificar se a matéria está entre as atribuições dessa Gerência. Em caso positivo, pedimos a manifestação sobre:
> a) <ponto>;
> b) <ponto>.
>
> Caso não esteja, pedimos o encaminhamento à unidade competente ou a devolução a esta Diretoria, com a indicação da unidade que entender adequada.
>
> <só se houver: O prazo para resposta é DD/MM/AAAA, conforme <documento> (<nº SEI>). Se a matéria não for dessa Gerência, pedimos a devolução imediata.>
>
> Atenciosamente,

## Conferências da unidade

**Distribuição:** a Diretoria recebe pedidos com partes de mais de uma gerência. Separe o pedido **item por item** e diga **qual gerência responde cada um**: GERCON (art. 22: orçamento, preços, TR/ETP/Projeto Básico, licitação, contratos e convênios, índices de habilitação), GEREST (art. 23: estudos, projetos e análise/aprovação de projetos), GERAAM (art. 24: medições, cadastro técnico, desapropriação). **Não mande à GERAAM** (23/12/2026, dono) vistoria de ocupação ou desocupação de área pública, fiscalização de posturas, conferência de abertura de via, topografia (GERTOP, art. 26), certidão de matrícula nem recuperação ambiental: ela não faz esse serviço. Exemplo: na Av. João Leite (23.18.000001744-2), a SEMAD pediu (1) manifestação sobre desapropriação e frentes liberadas — GERAAM com subsídio da GEREST — e (2) índices econômico-financeiros — GERCON. O que for decisão da Diretoria (prioridade, prorrogação, aprovação conjunta de projeto com a GEREST, art. 21, § 1º, inciso X) fica com a DIRPPO.

## Saída por processo

Use o modelo comum de `analise.json`, com `"unidade": "DIRPPO"`.

## Siglas conhecidas

| Sigla SEI | Unidade (Regimento) | Fonte |
|---|---|---|
| SEINFRA/GERCON | Gerência de Contratos e Convênios — art. 22 | Regimento Interno da SEINFRA |
| SEINFRA/GEREST | Gerência de Estudos e Projetos — art. 23 | Despacho 466/2026 |
| SEINFRA/GERAAM | Gerência de Avaliação, Aprovação e Monitoramento de Obras — art. 24 | Regimento Interno da SEINFRA |
| DIRPPO | Diretoria de Políticas e Programação de Obras de Infraestrutura Urbana — art. 21 | Despacho 433/2026 |
| SEMAD/GERELA | Gerência de Elaboração de Projetos, Termos de Referência e Editais (SEMAD) | Despacho 268/2026 (proc. 23.18.000001744-2) |
