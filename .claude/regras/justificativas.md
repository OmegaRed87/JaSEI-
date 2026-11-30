# Formato do campo `"justificativas"`

Material **didático só para o analista** (nunca vai ao SEI), para ele defender cada item diante do projetista.

## Regras gerais

- **Apenas dados dos arquivos:** preencha só com dados encontrados nos arquivos do processo e das normas. O que não achar fica `""` — **nunca invente página ou valor**.
- **Itens removidos pelo PADRÃO DA GEREST:** itens retirados do texto pelas regras do PADRÃO DA GEREST **não entram** em `"justificativas"` (vão em `"alertas"`).

## Esquema de cada entrada

Lista de objetos JSON com os campos abaixo:

```json
{
  "item": "2.1.1",
  "titulo": "Vertedouros das bacias",
  "exigencia": "O que o item pede, em uma frase.",
  "onde": "Prancha 3 das bacias (11301240), quadro de vazões: Qvert = 2,09 m³/s",
  "constatado": "O que o projeto apresenta, com os valores copiados.",
  "norma": "Dispositivo citado por extenso (forma de normas/_como_citar.txt) + \"trecho entre aspas copiado do arquivo da norma\"",
  "calculo": "Fórmula, valores e resultado passo a passo, quando houver (senão \"\").",
  "argumento": "Em 2 a 4 frases simples, por que a exigência procede e o que responder às objeções mais prováveis do projetista.",
  "atende_se": "O que o projetista deve entregar para o item ser dado como atendido.",
  "desenho": {
    "tipo": "perfil",
    "trechos": [
      {
        "de": "PV3",
        "para": "PV6",
        "extensao": 20.00,
        "dn": 0.60,
        "greide_mont": 818.053,
        "greide_jus": 817.350,
        "fundo_mont": 816.153,
        "fundo_jus": 815.450
      }
    ],
    "legenda": "Uma frase dizendo o que o desenho mostra."
  }
}
```

### Detalhamento dos campos

- **`"item"`**: identificador do item ou pendência conforme a instrução que chama esta regra (ex.: `"2.1.1"` na minuta ou `"D21"` na análise).
- **`"titulo"`**: título curto do item (ex.: `"Vertedouros das bacias"`).
- **`"exigencia"`**: o que o item pede, em uma frase.
- **`"onde"`**: cada lugar em que o problema aparece, para o analista abrir e mostrar — documento e número SEI, prancha, **página do próprio documento e não a do PDF do processo** (como em `.claude/regras/leitura_completa.md`, item 5), quadro, trecho ou PV (ex.: `"Prancha 3 das bacias (11301240), quadro de vazões: Qvert = 2,09 m³/s"`).
- **`"constatado"`**: o que o projeto apresenta, com os valores copiados.
- **`"norma"`**: dispositivo citado **por extenso** (forma de `normas/_como_citar.txt`) e o **trecho entre aspas copiado do arquivo da norma**, ou `"Sem dispositivo específico: exigência de compatibilidade entre peças do projeto"` quando for o caso.
- **`"calculo"`**: a conta passo a passo, com fórmula, valores e resultado, quando houver; caso contrário, `""`.
- **`"argumento"`**: em 2 a 4 frases simples, por que a exigência procede e o que responder às objeções mais prováveis do projetista (ex.: `"se alegar que a descarga de fundo dá conta: o próprio memorial supõe o orifício obstruído"`).
- **`"atende_se"`**: o que o projetista deve entregar para o item ser dado como atendido.
- **`"desenho"`** *(opcional — só quando ajuda o analista a mostrar o problema)*:
  - **Quando usar:** em item sobre **cotas ao longo da rede** (degrau ou saída acima da chegada em poço de visita, recobrimento, declividade, cotas que não fecham entre trechos).
  - **Estrutura:** `{"tipo": "perfil", "trechos": [...], "legenda": "uma frase dizendo o que o desenho mostra"}`.
  - **`"trechos"`:** de **2 a 4 trechos SEGUIDOS** em volta do problema, de **montante para jusante**, cada um com `de`, `para`, `extensao`, `dn`, `greide_mont`, `greide_jus`, `fundo_mont`, `fundo_jus`, com os números **copiados da planilha, em metros**.
  - O robô faz o desenho em escala e destaca sozinho o degrau ou a saída acima da chegada.
  - **Quando NÃO usar:** não ponha `"desenho"` em item que não é de cotas da rede, nem com número que não esteja na planilha.
