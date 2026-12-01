# Rede de competências da Prefeitura (lido quando a competência não é, ou é só em parte, da unidade)
Além do Regimento da SEINFRA, há os regimentos das outras secretarias e a LC 382/2024 em `normas/regimentos_prefeitura/` (índice em `_indice.txt`, com o artigo de cada unidade; grep no trecho, nunca o arquivo todo).
- Use-os para dizer **de quem é a competência** e **para onde encaminhar**, citando secretaria, unidade e artigo (ex.: "Regimento da Secretaria Municipal da Fazenda, art. 25").
- Vários são anteriores à LC 382/2024, que renomeou, criou e extinguiu órgãos (exemplos no `_indice.txt`). Confira o nome atual na LC 382 e diga quando a competência vem de regimento anterior a ela.
- Dentro da SEINFRA, a competência de cada unidade está no Regimento da SEINFRA (`normas/regimento/_indice.txt`); as diretrizes de 2010 citam a antiga AMOB: para competência, vale o Regimento.

## Busca no Regimento antes de nomear a unidade (2026-12-01.2)
O `_indice.txt` mostra só o começo de cada artigo e não basta para achar o dono de uma providência. Para cada providência que caberia a outra unidade (corrigir dado em sistema, cadastrar, empenhar, pagar, publicar, juntar certidão, homologar no TCM etc.):
1. Faça Grep em `normas/regimento/regimento_completo.txt` pelas palavras do próprio ato (ex.: "sistemas informatizados", "Tribunal de Contas", "empenho", "publica", "certid", "contratos e convênios") e abra o artigo achado; nas outras secretarias, o mesmo em `normas/regimentos_prefeitura/`.
2. Confira nos `andamentos.txt` qual unidade já praticou esse mesmo ato no processo (ex.: quem anexou o espelho do SCC ou a nota de empenho): é a sigla real usada no SEI. Se o nome no Regimento e a sigla do SEI não coincidirem, diga as duas e que a ligação é pelo ato praticado.
3. Cite o artigo e o inciso com o trecho entre aspas. Nunca nomeie a unidade sem um dos dois apoios (artigo ou ato anterior nos autos).
4. Sem nada na busca: escreva "não localizado no Regimento (buscado: termos usados)" e, se houver, a unidade que praticou o ato nos autos. Não chute uma unidade.
