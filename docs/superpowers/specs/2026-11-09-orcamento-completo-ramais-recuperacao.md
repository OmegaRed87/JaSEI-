# Orçamento completo: ramais e recuperação automáticos — desenho (etapa 1)

Data: 09/11/2026. Caso medido: Av. João Leite (23.18.000001744-2), projeto rev 03 × orçamento R07 (gabarito).
Regra do dono (não se discute): o robô calcula tudo, inclusive ramais e recuperação; o orçamentista decide
depois, item a item, com justificativa registrada. `mesma_obra`/ESCOLHA deixam de manter ou zerar sozinhos.

## 1. Ramais (tubo Ø0,40 da boca de lobo ao PV)

**Como o R07 lançou** (`L. GAP ` 37/38): somas digitadas `=18.57+3.51+…` — "RAMAL C/ CORTE" 71 parcelas,
1.057,48 m; "RAMAL S/ CORTE" 12 parcelas, 137,66 m; Ø0,40 PA1, profundidade 1,25/1,25 m e largura de vala
2,80 m digitadas; área de recomposição (col. R = largura × comp.) e base 0,35 m só na linha C/ CORTE.

**Onde estão no projeto:** só no DWG, camada `GAP`: polilinha aberta com uma ponta num círculo de PV
(raio 2,77 m, tolerância 0,6 m) e a outra num retângulo de BL (polilinha fechada de 4 vértices, perímetro
< 25 m, tolerância 2,5 m), ou BL↔BL encadeado a um ramal desses. Quadros GAP rev 03: sem coluna de ramal.
`COTA_DE_RAMAL` = "NC" em todos os blocos `COTAS_PV`. A nota do projetista (`…PAV_QUANTITATIVO.xlsx`, aba
NOTA) lista 57 ramais Ø40 / 987,80 m, mas casa com o R07 em 14 e com o DWG rev 03 no nível do acaso:
é de outro levantamento e não serve de fonte de ramal.

**PV do projeto:** a camada `GAP` da rede 2 mistura as redes do bairro (195 PVs, 579 BLs, 308 candidatos,
3.884,74 m). Vale só o PV ligado a um `COTAS_PV` (linha de chamada da camada `Cotas GAP`, ou círculo mais
perto do bloco a ≤ 50 m).

| medida | DWG rev 03 (regra) | R07 |
|---|---|---|
| rede 1 (avenida nova) | 14 ramais, 140,98 m | 14 parcelas (12 + 2 BL↔BL de 11,27 m) |
| rede 2 (bairro) | 59 ramais, 907,99 m (57 PV–BL + 2 BL↔BL) | ≈ 69 parcelas, ≈ 1.054 m |
| total | **73 ramais, 1.048,97 m** | 83, 1.195,14 m (−12,2 %) |

Casamento por comprimento (±5 cm) com o R07, contra o acaso (mesma lista deslocada +0,37 m e −0,29 m):
rede 1: 10 de 71 C/ (acaso 3–4) e 7 de 12 S/ (acaso 0–2) → são os mesmos ramais. Rede 2, só do projeto:
32 de 71 (acaso 14–17) → só 15 a 18 reais. Os "63 de 71" contra todos os 308 candidatos eram acaso (42–46).
Por que difere: (a) o R07 é de revisão anterior — REDE 01 com 22 trechos e 1.728,00 m; rev 03 tem 26 trechos e
2.259,12 m (PV 4.1 absorvido, PVs 23–26 novos); (b) o tronco entre PVs reconhecidos soma 2.004,95 m dos
2.259,12 m do quadro (−11 %): ramal em PV não reconhecido fica fora — a etapa 2 casa os PVs pelos nomes do
quadro (atributo `NOME_PV`) para fechar esse buraco; (c) 2 ramais da rede 1 (2,05 e 21,76 m) não estão no R07.

**Com corte × sem corte (regra proposta):** rede "sob pavimento existente" = algum trecho ou ramal dentro de
hachura de recomposição (`*Pav-Rec*`) do DWG de pavimentação, ou trecho na nota de recomposição → todos os
seus ramais com corte. Nas outras redes: com corte quando o ramal cruza a camada de pavimento existente
(`ASFALTO`). Resultado: com corte 70 ramais, 1.043,29 m (R07 1.057,48; −1,3 %); sem corte 3, 5,68 m (R07 137,66).
Evidência: rede 1 cruzando `ASFALTO`: 11 com, 3 sem; acerto 11 de 14 com o R07 (9,69, 9,93 e 21,05 m cruzam a
camada e o R07 pôs sem corte). Rede 2: 37 de 59 ramais (536,47 m) com o meio dentro de `Pav-Rec. Tipo 1`;
o cruzamento com `Meio fio` não decide (19 de 59 não cruzam nada: o BL está desenhado sobre o meio-fio).

## 2. Recuperação — três coisas diferentes no R07

**(a) `L. REC.` = restauração da pista da avenida** (alimenta `REC SANTA GENOVEVA`): 9 segmentos por lado,
2.400 m, 21.955,00 m² (B4:F6: espessuras por solução). Fonte achada: DWG `AVENIDA JOÃO LEITE_PAVIMENTAÇÃO E
RESTAURAÇÃO`, camada `0`, hachuras `_SOLID` em placas de ≈ 20 m × 9 m (uma por estaca e lado):

| solução | cor | placas | área DWG | R07 | dif. |
|---|---|---|---|---|---|
| 1 | 32 | 19 | 3.441,92 m² | 3.442,80 | −0,03 % |
| 2 | 212 | 90 | 16.344,24 m² | 16.697,80 | −2,1 % (placas de ponta parciais; R07 em estacas inteiras) |
| 3 | 152 | 8 | 1.814,58 m² | 1.814,40 | +0,01 % |

Espessuras pelas notas do mesmo DWG, iguais às da `L. REC.`: sol. 1 sub-base 20 + base 15 cm (0,35) e CBUQ
5 cm; sol. 2 fresagem 3 cm e CBUQ 3 cm; sol. 3 remoção de 20 cm, BGS 15 cm e CBUQ 5 cm. Divergência do
projetista: os PDFs PG 03 e 04 trocam o CBUQ (5 cm na sol. 2, 3 cm na sol. 3) e pedem fresagem de 1 cm na
sol. 3, que o R07 não tem. A legenda cor → solução não existe como texto nem no DWG nem nos PDFs.
**Regra:** área por cor = soma das hachuras; comprimento = nº de placas × 20 m (ou projeção no eixo, quando
houver eixo georreferenciado); largura média = área ÷ comprimento; espessuras pelas notas "SOLUÇÃO n".

**(b) Recomposição da vala** (`L. GAP ` R/S/T → GAP 4.6.5 base, 4.6.7 imprimação, 4.8.1–4.8.2 emulsões):
R07 = 2,80 m × toda a REDE 01 (1.728,00 m → 4.838,39 m²) + ramais com corte (2.960,94 m²) = 7.799,33 m²;
base 0,35 m → 2.729,76 m³; rede da avenida nova sem R. Projetista: largura do corte 1,8 × Ø (0,72/1,08/1,44 m),
na nota e no detalhe "CORTE E RECONSTRUÇÃO". Ramais pela regra × 0,72 m = 751,17 m² (R07: 2.960,94).
**Regra:** área = Σ comprimento com corte × largura do corte do projetista; sem nota, a largura de vala da
`L. GAP ` (premissa declarada); base = espessura da seção do projetista, senão 0,35 m do modelo (premissa).

**(c) Aba `RECUPERAÇÃO`** (fresagem e CBUQ sobre as valas, GAP 4.6.1–4.6.4 e 4.6.8–4.6.10): 15.712,30 m² em 7
parcelas digitadas por cor (verde 10.269,63 m² × 3,5 cm; azul 4.486,43 × 5 cm; laranja 956,24 × 7,5 cm).
Não há hachura verde, azul ou laranja nos DWG; só 2 das 7 parcelas acham hachura parecida (3.963,03 ≈ 3.971,18;
593,29 ≈ 586,17); soma de subconjuntos acha qualquer alvo, logo não prova nada. Projetista: `SEINFRA_Hach
Pav-Rec. Tipo 1/2` no DWG `SANTA GENOVEVA…`: cópia nas coordenadas da rede (x ≈ 688 km) só Tipo 1, 36
hachuras, 31.631,56 m²; cópia das pranchas (x + 23 km) Tipo 1 10.625,59 + Tipo 2 23.564,68 m². Revestimento
existente nas seções-tipo: e = 3, 5 e 7,5 cm (o R07 usa 3,5/5/7,5). Calçadas das BL (4.7.1): 383,75 m² ≈ hachura
de 385,73 m² (+0,5 %); espessura 0,05 m = premissa do modelo.
**Regra:** área por Tipo = hachuras `*Pav-Rec*` de uma cópia só (a que cai sobre a rede; cópia repetida por
área e forma é descartada); espessura pelo detalhe do Tipo; o valor e a diferença para o modelo vão para DECISÕES.

## 3. Premissas declaradas (o projeto não mede; nunca zero)

Profundidade do ramal: 1,25 m do modelo (COTA_DE_RAMAL = NC). Largura de vala do ramal sem nota: 1,5 × Dext
(0,72 m). Base da recomposição sem seção: 0,35 m. Cor → solução sem legenda: proposta do robô (ordem da
planilha-modelo), item obrigatório em DECISÕES. Espessura do concreto da calçada: 0,05 m. Cada premissa vai à
aba ORIGEM com "premissa declarada — <de onde>" e vira item de DECISÕES.

## 4. Decisões do orçamentista (bot e planilha)

**Itens decididos pelo robô** (`res["decididos"]`, substitui `escolhas`/`mantidas`): ramais com e sem corte,
profundidade e largura de vala do ramal, segmentos da `L. REC.` por solução, área e base da recomposição de
vala, áreas de fresagem/CBUQ por Tipo, calçada das BL, herdados do modelo, premissa de vala × projetista,
bocas de lobo (RESUMO × coluna B.L) e revisão trocada (quadro × PDF). Cada um: id estável (aba + chave, ex.
`L. GAP:ramal_c`), células de entrada, valor do robô, origem e R$ = soma das parciais das linhas de serviço que
dependem dessas células (`_precedentes`, depois do recálculo).

**Fluxo:** o cartão do orçamento ganha `🧑‍💼 Decisões do orçamentista (N itens · R$ X)` → `od:lst:<dig>:<pág>`
(8 por página, maior R$ primeiro, ✅ nos já decididos). Toque no item → `od:it:<dig>:<id>`: valor, origem,
premissa e três botões: ✅ Manter (`od:m`), ✖️ Retirar (`od:r`), ✏️ Alterar valor (`od:a`). Retirar e alterar
pedem texto por `ESPERAS[chat] = {"acao": "orc_decisao", "extra": "<dig>:<id>:<r|a>", "ate": +1800 s}`
(alterar: "novo valor; justificativa"); sem justificativa não grava. `🔁 Refazer com as decisões`
(`od:gen:<dig>`) roda `revisar()` aplicando as decisões e abre a revisão seguinte. Textos pelo docs/LINGUAGEM.md.

**Registro:** `estado_obra[dig]["decisoes"]` = lista {id, item, celulas, valor_robo, decisao, novo_valor,
justificativa, servidor, quando, rev}. Retirar = 0 nas células de entrada (fórmulas intactas); alterar = valor
novo. Aba **DECISÕES** (fora do PDF, como ORIGEM/AVISOS): Item · Células · Valor do robô (qtd e R$) · Decisão ·
Novo valor · Justificativa · Servidor · Data · Revisão. Linha na ORIGEM e frase na memória de cálculo do item:
"Decisão do orçamentista em dd/mm/aaaa: retirado — <justificativa>". Na revisão seguinte a decisão vale de
novo pelo id; se o valor do robô mudou mais de 2 %, o item volta a "a decidir" e o cartão avisa.

## 5. Testes previstos (um por regra) e cego

Ramal PV–BL; BL↔BL encadeado; ramal de PV fora do quadro ignorado; PV casado pelo `NOME_PV`; com corte em
rede sob hachura Pav-Rec; com corte por cruzar `ASFALTO`; largura do projetista × premissa 1,5 × Dext;
`L. REC.` por cor de hachura, placas e espessuras das notas; recomposição sem contar a cópia da prancha;
calçada das BL; linha da nota sem logradouro conta (`ler_nota_pav` hoje perde a linha 43: 18,81 m, 2.100,60 em
vez de 2.114,15 m²); premissa vai a ORIGEM e DECISÕES; retirar zera e registra; alterar sem justificativa
recusa; decisão sobrevive à revisão e volta quando o valor muda > 2 %; `mesma_obra` não mantém nada sozinha;
callbacks `od:*` e ESPERAS. Cego da João Leite antes → depois, por aba e total; diferença que vem de revisão ou
de regra (largura 0,72 × 2,80, áreas Pav-Rec × parcelas digitadas) é listada como tal, não como erro.

## 6. Riscos

Camada de rede com outras redes misturadas (por isso o filtro por PV do quadro); cópias do desenho em outras
coordenadas (descartar repetidas); cores sem legenda; desenho grande para o Pi (`SANTA GENOVEVA…` gera 92 MB
de JSON: leitura em subprocesso, um DWG por vez, com teto de memória); o R07 não é gabarito de ramais nem de
recuperação (revisão anterior e parcelas digitadas sem rastro): o alvo de 2 % não vale para essas linhas.

## 7. Correções após a conferência independente (09/11/2026) — prevalecem sobre as seções 1 a 6

Segunda medição, feita sem ler este desenho (`.superpowers/sdd/2026-11-09-orcamento-completo/conferencia-independente.md`).
Decisões do dono no mesmo dia: `decisoes-do-dono.md` na mesma pasta.

- **Leitura do DWG é confiável:** tronco medido de centro a centro do PV, ao longo do eixo, bate com o quadro GAP
  rev 03 em 31 de 33 trechos (rede 1: 610,80 = 610,80 m; rede 2: 2.085,38 × 2.086,10 m). O "−11 %" da seção 1 era
  método (linha que para na borda do círculo do PV) mais os PVs 25 e 26, que não estão desenhados (173,02 m, 14 BL).
  **Regra:** tronco de centro a centro; PV do quadro ausente no DWG vira aviso e os ramais das suas BL viram
  premissa declarada (nº de BL do quadro × comprimento médio dos ramais da rede), item de DECISÕES.
- **PV do projeto:** tem `COTAS_PV` com `NOME_PV` que não começa por "E" (EX, E.L. = existente ou lançamento).
  A seção 1 contou como do projeto 14 ramais + 2 BL↔BL (246,33 m) de PVs existentes, azuis/cinza: são de outras redes.
- **Ramais (substitui a tabela da seção 1):** rede 1 = 14 PV–BL (140,99 m) + 2 BL↔BL (22,53 m), as mesmas 16 parcelas
  do R07; rede 2, PVs do projeto = 43 ramais, 661,64 m. Ramais na cor do projeto (vermelho/magenta) ligados a PV
  existente ("BL avulsas" do quadro): 28 ramais, 418,45 m → **item próprio** calculado e levado a DECISÕES.
  Azuis e cinza ficam fora. BL↔BL conta em todas as redes. Tolerância de encaixe não altera o resultado.
  O comprimento do ramal é o desenhado (começa na borda do símbolo do PV), como no R07: premissa declarada.
- **Pav-Rec (substitui 31.631,56 m² da seção 2c):** área real ≈ 22.775 m². O número anterior somava como área os
  contornos de texto das hachuras (6.642,89 m²) e hachuras empilhadas (≈ 2.100 m²). **Regra:** descartar anéis com
  o bit 8 (contorno de texto), área por união (sem contar duas vezes), cópia reconhecida pela transformação dos
  `COTAS_PV` (a das pranchas é a mesma girada 34,39°). A hachura cobre 58,8 % do tronco da rede 2 e nada da rede 1.
- **`sei_dwg.py` l. 201 e 330 (`flag & 17`)** deixa entrar contorno de texto em toda área de hachura: corrigir na etapa 2.
- **Calçadas das BL:** os 385,73 m² eram uma faixa de seção-tipo, não calçada. Sem fonte no DWG → premissa declarada.
- **Sem conferência:** cor → solução (sem legenda), divisão com × sem corte (a lista de ramais mudou), origem das
  parcelas verde/azul/laranja da aba RECUPERAÇÃO.
