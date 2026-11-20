# Análise aproveitada entre caixas — desenho curto

**Data:** 20/11/2026 · **Pedido do dono:** quando um processo passa de uma caixa para outra (ex.: DIRPPO → GEREST), a
nova unidade aproveita a leitura e a análise que o robô já fez na outra, sem o robô ler o processo de novo, e só
complementa o que é da função dela. **Por quê (palavras do dono):** economizar cota e a análise chegar pronta mais
rápido.

## Como é hoje
- Os **arquivos** já são aproveitados: `cache_docs/` (texto de cada documento do SEI) é um só para todas as caixas, e
  `sei_caixa.ligar_de_outra_unidade` liga por hardlink os `documentos/*.txt` da coleta de outra unidade.
- A **análise** não: o código diz que "estado, análise e minuta são de cada unidade". A nova caixa analisaria do zero.
- Na prática ainda não houve processo em duas caixas (GEREST 475, GERCON 5, DIRPPO e GERAAM 0): vale quando as outras
  caixas passarem a ser varridas.

## Abordagens
1. **Escolhida — a análise da outra caixa vira a "análise anterior" e a nova unidade faz só o complemento.** Usa a
   análise incremental que já existe (`analise_anterior.json` + `.claude/regras/incremental.md`). Custo: uma chamada
   curta (sonnet) em vez de uma análise inteira; a leitura do processo não se repete.
2. Copiar a análise pronta, sem chamar o Claude. Custo zero, mas a competência, a sugestão de resposta e a situação
   seriam as da outra unidade (a DIRPPO sugere "encaminhar à GEREST"; na GEREST isso está errado). Descartada.
3. Separar a análise em duas partes: uma "leitura do processo" comum a todas as caixas e um "parecer" por unidade.
   Mais limpo a longo prazo, mas muda o modelo do JSON, o CLAUDE.md, os cartões, o painel e os relatórios. Grande
   demais para o ganho de agora; dá para chegar nela depois a partir da 1.

## Desenho
1. **Na coleta da caixa B** (`sei_caixa`, junto de `ligar_de_outra_unidade`): se B não tem análise própria do processo
   e outra unidade tem `analise.json` de profundidade **completa ou minuciosa** (triagem não serve, porque não leu o
   processo inteiro), copia para a pasta de B:
   - `analise.json` da outra → `analise_anterior.json`, com a marca `"de_outra_unidade": {"unidade", "analisado_em",
     "profundidade"}`;
   - `correcao.json` (correção de servidor vale como fato do processo), `analises_docs/` e `calculos_entrada.json`,
     se houver.
   Se as duas unidades têm análise, vale a mais recente; a da própria caixa nunca é sobrescrita.
2. **No `para_analise.txt`** o bloco de análise incremental ganha uma linha: "A análise anterior é da <UNIDADE>, de
   dd/mm (<profundidade>). A leitura do processo vale; refaça só o que é da função desta unidade."
3. **Regra nova `.claude/regras/analise_de_outra_unidade.md`** (lida quando aparecer essa linha):
   - vale da outra: `pedido` (lado do interessado), `atendimento_anteriores`, `palavras_chave`, a leitura dos
     documentos (`arquivos_lidos`) e o histórico. Ler só os andamentos e documentos novos desde aquela análise;
   - refazer pela função desta unidade: `competencia_*`, `destino_sugerido`, `classificacao`, `prioridade`, o lado da
     chefia em `pedido` (o despacho que mandou o processo para cá), `documento_<unidade>`, `provavel_resposta`,
     `fundamentacao` e `pendencias`;
   - complementar a leitura só onde a função pede e a outra não fez. Ex.: GEREST com projeto, quando a outra unidade
     não fez a conferência técnica: abre as pranchas e os cálculos, como manda `regras/pranchas.md`;
   - a regra de leitura completa (`leitura_completa.md`) está cumprida pela análise da outra unidade, porque ela foi
     completa ou minuciosa;
   - um item em `historico`: "Partiu da análise da <UNIDADE> de dd/mm".
4. **Fila:** o complemento é análise incremental comum (sonnet, entra na varredura como as outras). A minuciosa (opus)
   não se repete se a outra unidade já fez; só roda se a função de B pedir conferência técnica que a outra não fez.
5. **No cartão:** "📎 Partiu da análise da DIRPPO de dd/mm" no rodapé da análise, para o servidor saber a origem.
6. **Acesso restrito:** nada muda; a análise só é copiada para a caixa onde o processo está agora, e quem tem essa
   caixa já pode ver o processo.

## Fora do escopo
Minutas e documentos redigidos (continuam de cada unidade); devolver o complemento para a unidade anterior; passar a
varrer a DIRPPO e a GERAAM (outra decisão); a abordagem 3.

## Testes
Cópia só de completa ou minuciosa; a própria análise nunca é sobrescrita; a mais recente vence; a linha aparece no
`para_analise.txt`; o cartão mostra a origem; a minuciosa não se repete.

## Estimativa de uso
- **Para construir:** sem subagentes, perto de 15 a 25 pontos da janela de 5 h e 2 a 4 pontos da semana (medido pelo
  fechamento da lotação de hoje, de tamanho parecido).
- **Economia por processo que muda de caixa** (consumo médio do robô desde 01/11): análise completa em sonnet 0,35 →
  complemento perto de 0,10 a 0,15; quando a outra unidade fez a minuciosa em opus (3,2 em média), a economia é de
  quase toda ela. Hoje 0 processos mudam de caixa; a economia aparece quando DIRPPO e GERAAM forem varridas.
