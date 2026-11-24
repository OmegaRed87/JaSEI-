Revisão processual (supervisão técnica) de um processo da unidade ativa, seguindo o manual comum e o perfil anexado.

Argumento: $ARGUMENTS  (número do processo e, opcionalmente, "saida" para verificar a resposta de um processo que saiu da unidade ou foi enviado mantendo-se aberto; para uma remessa selecionada, "saida" é seguido de um JSON com "chave", "destino" e "data")

1. Use a coleta mais recente do processo em caixa/ (para "saida", a pasta indicada no estado/ do processo e, se existir, o texto do documento da saída em estado/saidas/). Leia `para_analise.txt`, `analise.json` (ou `analise_anterior.json`), `correcao.json` se houver, e os documentos.
2. Escolha as listas em normas/checklists/: sempre "geral.md"; para "saida", também "saida.md"; para análise de projeto, a Parte 3 de `.claude/roteiros/empreendimento_profunda.md` (drenagem e/ou pavimentação, conforme o objeto) e os documentos de protocolo da Parte 1 de `.claude/roteiros/empreendimento.md`. Confira item por item.
3. Para cada item, um status: "conforme", "atencao", "nao_conforme" ou "nao_verificavel" (quando o dado não está legível ou não está no processo — NUNCA marque conforme o que não verificou). Cite a evidência (documento e página/trecho) e a norma.
Para uma remessa selecionada no argumento, confira o envio identificado pela data e pelo destino informados. Use os andamentos e documentos referentes àquele envio e grave a chave recebida em `remessa_chave` na raiz de `revisao.json` após conferir a remessa. Se não puder identificar a remessa nos andamentos, omita esse campo. Para os demais pedidos, omita `remessa_chave`.

3a. Para "saida", reconstrua o trâmite pelo histórico (andamentos.txt) e pelos documentos e grave o bloco "tramite" (abaixo):
   - "resumo": UMA frase curta do que aconteceu, ex.: "Recebido da DIRADM com a confirmação de pagamento da RRT; concluído na unidade, sem trâmites futuros." ou "Enviado à GERCON para dar andamento à obra; GEREST, GERCON e GERAAM são da mesma diretoria (provável acerto interno)."
   - "origem": quem fez a solicitação ORIGINAL que motivou a passagem pela unidade ativa. Volte no histórico e pule as unidades que só repassaram (despacho de mero encaminhamento, "para conhecimento", "segue para") — se a SUPOSI só repassou a demanda à unidade ativa, procure quem fez a solicitação antes dela. Formato: "UNIDADE · documento (DD/MM/AAAA)", ex.: "DIRADM · Ofício 12/2026 (01/09/2026)".
   - "de": unidade que mandou o processo à unidade ativa nesta passagem; "para": destino da saída (sigla da unidade, pelo andamento "Processo remetido pela unidade <sigla SEI da unidade ativa>" registrado na unidade de destino), ou "concluído na unidade"; se não der para saber, deixe "" (não escreva "não verificável"); "enviado_por" e "enviado_em": quem enviou ou concluiu na unidade e quando (DD/MM/AAAA).
   - "observacao" (opcional): só se o trâmite pedir explicação (ex.: envio entre gerências da mesma diretoria, devolução sem resposta).
4. Valores numéricos (coeficientes, velocidades, recobrimento, CBR, N, rampas): extraia o valor do memorial/planilha e compare com o limite; ponha os dois no comentário. Se existir `conferencia_calculos.json` na pasta do processo (conferência dos cálculos de drenagem feita pelo robô), use os resultados dele como evidência nos itens de cálculo, sem refazer as contas; os itens "INTERNO" (Apêndice 9) são só aviso ao analista e não viram "nao_conforme".
5. Grave `revisao.json` na pasta do processo:
```json
{
  "revisado_em": "AAAA-MM-DD HH:MM",
  "contexto": "processo | saida",
  "tramite": {"resumo": "…", "origem": "DIRADM · Ofício 12/2026 (01/09/2026)", "de": "DIRADM", "para": "GERCON | concluído na unidade",
              "enviado_por": "Nome Sobrenome", "enviado_em": "DD/MM/AAAA", "observacao": ""},
  "checklist": "geral + projeto_drenagem",
  "itens": [{"eixo": "Documentação | Conformidade técnica | Resposta da unidade | Competência e tramitação",
             "item": "texto do item", "status": "conforme | atencao | nao_conforme | nao_verificavel",
             "evidencia": "Memorial (11650000), p. 4", "norma": "Lei 9.511/2014, art. 15, II", "comentario": "C adotado 0,60; exigido 0,50"}],
  "conclusao": "3 a 5 frases: a resposta/projeto está tecnicamente sustentada? o que é crítico?",
  "recomendacoes": ["ações objetivas antes de assinar/aprovar ou para corrigir a saída"],
  "alertas": []
}
```
Se houver alertas, registre-os como textos na lista `alertas` da raiz do JSON.
Em "processo" (não saída), omita "tramite". Não calcule notas: o robô calcula conformidade e cobertura a partir dos itens. Não rode outros comandos. No fim, uma linha de resumo.
