# Contrato das decisões do orçamentista (etapa 2b → 2c, bot), 09/11/2026

**Itens decididos pelo robô**: `montar_orcamento(...)["decididos"]` e `revisar(...)["decididos"]` (também em
`R<n>/resultado.json`), lista de:
`{"id", "descricao", "unidade", "valor", "origem", "celulas", "parciais", "rs", "rs_linhas", "rs_desonerado",
"rs_desonerado_linhas", "decisao", "novo_valor", "justificativa", "servidor", "quando", "rev"}`
- `id` estável (aba + chave): `L. GAP:ramal_c`, `L. GAP:ramal_s`, `L. GAP:ramal_bl_avulsa`, `L. GAP:ramal_pv_ausente`,
  `L. GAP:prof_ramal`, `L. GAP:vala_ramal`, `L. GAP:vala_tronco`, `L. GAP:recomposicao_ramal`,
  `L. GAP:recomposicao_tronco`, `L. GAP:base_recomposicao`, `L. REC.:sol_<n>`, `RECUPERAÇÃO:tipo_<n>`,
  `RECUPERAÇÃO:espessura_tipo_<n>`, `RECUPERAÇÃO:calcada_bl`, `RESUMO:bocas_de_lobo`, `<aba>:item <nº>` (quantidade
  herdada do modelo); sem dado do projeto: `L. GAP:<rótulo>`, `L. REC.:segmento_<k>`, `L. PAV:<rua>`,
  `RECUPERAÇÃO:<rótulo>`.
- `valor`: quantidade do robô na `unidade` (soma das células; nas de profundidade/largura/espessura, o valor de cada
  célula; recomposição: área em m²). `origem` começa por "premissa declarada —" ou "sugestão do robô —" quando é o caso.
- `celulas`: células de entrada ("L. GAP!F41"); `parciais`: preço parcial das linhas de serviço que dependem delas.
- `rs_linhas`: soma inteira dessas parciais depois do recálculo (teto: a linha de escavação depende de cada ramal,
  mas também dos trechos). `rs`: a parte do item nelas (nas somas, pela parcela do item; em produto/IF, por inteiro)
  — é o R$ para mostrar e ordenar (decrescente). `_desonerado`: o mesmo no desonerado.
- `decisao`: "a decidir" | "manter" | "retirar" | "alterar" (com os campos da decisão aplicada).

**Decisões**: lista em `estado_obra(dig)["decisoes"]` (o bot grava com `gravar_estado_obra`), de
`{"id", "decisao": "manter"|"retirar"|"alterar", "novo_valor", "justificativa", "servidor", "quando" (ISO),
"rev", "valor_robo"}`. `valor_robo` = o `valor` do item quando o orçamentista decidiu: se o novo valor do robô
diferir mais de 2 %, a decisão não é aplicada, o item volta a "a decidir" e sai um aviso em `alertas`.
- Retirar = 0 nas células de entrada (fórmulas intactas). Alterar = `novo_valor` (número ou "1,20"): célula única
  ou de valor por célula → o valor; várias que somam → proporcional; recomposição → a largura dentro da fórmula.
- Retirar/alterar sem justificativa, decisão desconhecida ou novo valor não numérico: `ValueError` com a frase
  para o usuário; nada é gravado.

**Funções para o bot**: `montar_orcamento(numero, arquivos, modelos, obra, rev, lev=None, decisoes=None)` e
`revisar(numero, arquivos, obra=None, lev=None, decisoes=None)` (`decisoes=None` lê `estado_obra(dig)["decisoes"]`);
"🔁 Refazer com as decisões" = `revisar(numero, arquivos)` depois de gravar as decisões. Para validar a resposta do
usuário antes de gravar: `validar_decisoes([decisao])`. Frase para mostrar: `frase_decisao(decisao)`.
Planilha: aba **DECISÕES** (fora dos PDFs) com uma linha por item; a ORIGEM e a memória de cálculo das linhas que
dependem do item levam "Decisão do orçamentista em dd/mm/aaaa: retirado — <justificativa>".
`resultado.json` não tem mais `escolhas` nem `mantidas` (o cartão atual do bot usa `.get` e só deixa de mostrar).
