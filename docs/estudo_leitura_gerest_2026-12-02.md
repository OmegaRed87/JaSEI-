# Estudo: por que a leitura da caixa da GEREST demora mais (02/12/2026)

Pedido do dono: a leitura rápida do dia a dia e a profunda da GEREST pareciam mais lentas que as da DIRPPO, que tem
mais processos. Fontes: `logs/varreduras.jsonl`, `logs/processos.jsonl`, `logs/eventos.jsonl` (20/11 a 02/12) e o
journal do sei-bot.

## 1. O que os números mostram

| Caixa | Tipo | Varreduras | Abertos | Reaproveitados | Minutos | s por aberto |
|---|---|---|---|---|---|---|
| DIRPPO | completa | 4 | 680 | 1.778 | 790 | 70 |
| GEREST | completa | 7 | 1.323 | 1.548 | 1.016 | 46 |
| DIRPPO | leve | 12 | 25 | 0 | 29 | 69 |
| GEREST | leve | 24 | 242 | 0 | 173 | 43 |

- **Por processo a GEREST é mais rápida** (≈45 s contra ≈70 s). Ela demora porque **abre processos demais**.
- Completa da noite (desde 27/11): a DIRPPO abre 3 ou 4 e reaproveita ~611 (4–5 min). A GEREST abre **23 a 28** e
  reaproveita ~385 (38–56 min).
- Leve de 02/12 às 13:08: a GEREST abriu **100** processos parados (53 min).
- Profunda: por processo a GEREST também **não** é mais lenta. A mediana da minuciosa é de 233 s na GEREST e de 365 s
  na DIRPPO. A espera vem da fila: a profunda só começa depois da leitura.

## 2. Causa 1: 24 processos reabertos em toda varredura (só na GEREST)

Esses processos têm um documento que o robô não consegue ler. Pode ser documento sem assinatura gerado em outra
unidade, que só a unidade que o gerou vê, ou processo com acesso restrito. A regra é tentar de novo **uma vez por
semana** (`RELER_PENDENTES_HORAS = 168`, marcada em `releitura_em`).

- Dentro de `coletar_processo`, o robô já sabe que não adianta tentar: a árvore não mudou (`pular`) ou o processo é
  restrito. Por isso não tenta, mas também **não atualizava `releitura_em`**.
- Antes de abrir, `pular_pela_ordem` (completa) e `pode_pular` (rápida) viam a `releitura_em` velha (de 03/10 ou
  11/10) e mandavam abrir de novo, em toda varredura.
- Contagem em 02/12: **24 processos presos no laço na GEREST e 0 nas outras caixas.** São quase todos coletas
  antigas da GEREST (03/10 e 11/10).
- Custo: ~20–25 min por noite, mais os mesmos processos nas rápidas.

**Correção (2026-12-02.5):** quando os pendentes são descartados por restrição ou pela árvore sem mudança, a coleta
grava `releitura_em` junto com `verificado_em`. A nova tentativa passa a ser semanal, como a regra manda.

## 3. Causa 2: página da caixa fora de ordem depois de uma queda

Às 13:06 a listagem dos Recebidos deu erro de tempo. A aba foi recuperada, mas **ficou na página 3**. A função
`listar_caixa` junta "página atual primeiro, depois as outras" e montou a lista [p3, p1, p2, p4, p5]. A comparação
da ordem concluiu que a página 3 inteira (100 processos) tinha subido, e a leve abriu os 100. Pior: essa ordem errada
foi gravada como referência às 14:02, e a leve das 15:00 abriria mais ~100.

- **Ajuste de dados feito às 14:3x:** a referência `estado/_ordem_conferida.json` foi reordenada (páginas 1–3 de
  volta ao lugar, conferido pela data dos processos). A cópia anterior está em
  `estado/_ordem_conferida.json.antes-reordenar-20261202`.
- **Conferido na leve das 15:00:** com a referência reordenada, a GEREST abriu 5 processos (2 novos, 2 que subiram,
  1 que saiu). Os outros 400 ficaram iguais até o fim, o que confirma a reordenação.
- **Correção (2026-12-02.5):** `listar_caixa` guarda cada página pelo número e junta na ordem 1, 2, 3…, seja qual for
  a página em que a aba estava.

## 4. O que mais pesa e pode melhorar depois (estudo do Codex, só leitura)

O Codex procurou esperas evitáveis em `sei_caixa.py`. Todas são pausas fixas (`PAUSA = 1,2 s`, `sleep(2)`) que
poderiam virar "esperar o elemento certo aparecer":

| # | Onde | Ganho estimado | Risco |
|---|---|---|---|
| 1 | `trocar_pagina` (lista da caixa) | até ~12 s por listagem | repetir ou perder linhas da página anterior |
| 2 | `esperar_troca` / `ler_documento` | ~2,4 s por documento aberto | gravar HTML pela metade, PDF trocado |
| 3 | histórico (`ler_andamentos`) | 2,4–4,8 s por processo | aceitar o resumo de 15 andamentos como completo |
| 4 | `abrir_processo` | ~2,4 s por processo | ler a árvore do processo anterior |
| 5 | pastas da árvore | ~1,2 s por pasta | pasta visível, mas ainda carregando |

Descartados pelo Codex: parar a paginação quando a cauda bate (não dá para provar o resto da lista) e forçar a 1ª
página do histórico pela ordem da caixa (o robô já para na 1ª página quando reconhece a sequência).

**Recomendação:** primeiro medir uma semana com as duas correções. Os itens 1 a 5 rendem ~5–10 s por processo, mas
mexem com o ponto mais frágil do robô (o SEI lento). Se forem feitos, cada um precisa de teste com a tela real e de um
dia de observação antes do próximo.

## 5. Outros achados menores

- 👁️ Acompanhamento (07:15, 13:00, 18:00) abre sempre os mesmos 2 processos da GEREST (~1,5 min por vez). Um deles,
  o 25.18.000003075-0, tem 241 documentos e às vezes gasta 33 s em imagens. Custo pequeno.

## 6. Como conferir o efeito

Na próxima completa da GEREST, o esperado é abrir só o que se mexeu, mais os presos no laço uma última vez (eles
ganham a marca nova). Nas noites seguintes, menos de 10 abertos e cerca de 10 min. Conferir em
`logs/varreduras.jsonl` (`"unidade": "GEREST", "completa": true`).
