Pré-parecer de licitação (GERCON): antes de a instrução sair da unidade, confira o processo contra o que a PGM, a SEMAD/GERELA, o Comitê de Gastos e o TCM-GO costumam cobrar, seguindo o perfil da unidade.

Argumento: $ARGUMENTS  (número do processo e o caminho do JSON a gravar; opcionalmente, a modalidade)

1. Use a coleta mais recente do processo em caixa/: `para_analise.txt`, `analise.json` (se houver), `andamentos.txt` e os documentos necessários (grep em `processo_completo.txt` para localizar cada peça pelo nome: DFD, ETP, ECO, Termo de Referência, Projeto Básico, Matriz de Risco, Justificativa do Preço, Declaração de Compatibilidade, Declaração de Vantajosidade, orçamento, cotação, encargos, ART, licença, parecer, Comitê). Se o JSON a gravar já trouxer a lista "minutas" (peças redigidas pelo robô no 📦 pacote de instrução e ainda não juntadas ao SEI), leia também esses arquivos: valem como peças da instrução, marcadas "minuta do robô".
2. Modalidade: a informada no argumento ou no JSON; se não houver, deduza pelos documentos (obra comum, contratação integrada, semi-integrada, adesão a ata, remanescente, emergencial) e diga em "modalidade_motivo".
3. Confira, nesta ordem:
   a. a instrução contra `modelos/gercon/guias/instrucao_por_modalidade.md` (cada peça exigida para a modalidade: está no processo, na versão vigente e não "OBSOLETO"?);
   b. o processo contra `modelos/gercon/guias/banco_exigencias.md` e `estado/banco_exigencias_aprendidas.md` (o que já foi cobrado em outros processos);
   c. a coerência entre as peças: objeto, número do processo, **valor total** (anote cada valor encontrado e a peça), data-base do orçamento, prazos de execução e de vigência, regime de execução e critério de julgamento iguais em DFD, ETP, ECO/TR ou Projeto Básico, orçamento, justificativa do preço, declarações e minutas; texto herdado de outro processo (nome de outra obra) é falha;
   c2. a peça principal — ECO, Termo de Referência ou Projeto Básico — é lida INTEIRA, item por item (é nela que a SEMAD/GERELA e a PGM mais cobram; teste de 08/11/2026: sem essa leitura, o pré-parecer deixou passar três cobranças reais). Em cada item, confira: (i) nome de outro órgão, secretaria, obra ou processo herdado de modelo (ex.: "SME" como contratante numa obra do GOIANIAPREV); (ii) cada norma citada existe em `normas/` e trata do assunto do item (ex.: Decreto 966/2022 é de sanções, não de gestor e fiscal, que é o Decreto 963/2022; grep no `_como_citar.txt`); (iii) a análise de riscos da contratação (Lei 14.133, art. 18, X) está no documento, mesmo quando a matriz de alocação de riscos não é obrigatória — dizer que a matriz "não se aplica" não substitui a análise; (iv) a garantia DE PROPOSTA está definida em tópico próprio, exigida ou não, com justificativa (IN TCM-GO 9/2023, art. 7º, XVIII), além da garantia contratual (art. 96); (v) os parágrafos que remetem a instrução normativa indicam o artigo; (vi) as redações sugeridas pela SEMAD/GERELA em diligência anterior foram adotadas ou a recusa está motivada no próprio documento;
   d. contemporaneidade: cotações com mais de 6 meses, licença ambiental vencida, aprovação de projeto antiga, tabela de referência com edição mais nova (veja `tabelas/indice/`).
4. Fundamente cada exigência na norma vigente (`normas/gercon/_vigencia.md`, `normas/gercon/_como_citar.txt`), com o dispositivo exato, conferido no arquivo da norma (Lei 14.133 pelo texto compilado). Nada de Lei 8.666/1993 ou 10.520/2002 em contratação nova.
5. Grave o JSON indicado no argumento (mantenha os campos que já estiverem nele):
```json
{
  "feito_em": "AAAA-MM-DD",
  "modalidade": "obra comum | contratação integrada | semi-integrada | adesão a ata | remanescente | emergencial",
  "modalidade_motivo": "por que (se deduzida)",
  "itens": [{"exigencia": "Índices econômicos definidos e justificados", "situacao": "ok | falta | conferir",
             "onde": "ECO item 3.6 (SEI 11234567) ou minuta do robô", "fundamento": "Lei 14.133/2021, art. 69, § 5º",
             "quem_cobra": "SEMAD/GERELA (Diligência 251/2026, PEC)", "providencia": "o que fazer, em uma frase"}],
  "valores": [{"peca": "DFD (SEI 11200000)", "valor": "R$ 1.653.218,65"}],
  "resumo": "3 a 5 frases: pronta para seguir? o que é crítico?"
}
```
"ok" só com a evidência lida; "conferir" quando não deu para verificar (documento ilegível, fora da coleta). Liste primeiro os "falta", depois os "conferir"; os "ok" no fim. Não rode outros comandos. No fim, uma linha de resumo.

Pranchas: quando o pré-parecer avaliar o projeto básico ou os desenhos (e não só as peças de instrução), vale `.claude/regras/pranchas.md`: todas as pranchas abertas e conferidas, com o campo "pranchas" no JSON gravado. Para a folha disponível só em DWG, use as extrações locais já presentes na pasta (`NNN_dwg.txt` e `NNN_dwg_pN.png`) e, se não houver extração, registre a folha como "não verificada" com "indisponível: extração do DWG não disponível".
