# Regra básica: ler o processo inteiro antes de qualquer conclusão (vale em toda caixa)

Nenhuma classificação definitiva, resposta sugerida, encaminhamento ou minuta sai antes de o processo ter sido lido
por inteiro. Vale para toda unidade que tenha caixa no robô, hoje ou depois, e para todo tipo de processo. Só depois
de ler tudo se sabe o que está sendo pedido.

## 1. O que é ler por inteiro
- O `para_analise.txt` inteiro: resumo, andamentos e o que a unidade já produziu nesta passagem.
- Cada documento da lista "TODOS OS DOCUMENTOS DO PROCESSO" do `para_analise.txt`, do primeiro ao último, na ordem.
  O `para_analise.txt` só traz o corpo de alguns e corta os longos ("continua em documentos/…"): o que ele não trouxe
  por inteiro, abra em `documentos/NNN_*.txt`.
- O `andamentos.txt`: por onde o processo passou e quem o mandou para cá.
- Anexo técnico longo (projeto, planilha, relatório ou laudo com dezenas de páginas): leia o bastante para saber o que
  é, de quem é, de quando é e o que ele pede ou responde (capa, sumário, quadros, conclusão). A leitura técnica
  completa dele é feita quando ele é o objeto da análise (roteiro do tipo e análise aprofundada).
- Documento que não abriu, veio ilegível, sem acesso ou cortado sem o resto: diga qual em `confianca`. A confiança não
  é "alta", e nenhuma conclusão pode depender do que ele diria.

O `processo_completo.txt` é o mesmo conteúdo num arquivo só: use-o para procurar (grep), sem ler duas vezes.

## 2. O que a leitura tem de responder, antes de pensar na resposta
1. **Pedido original:** quem abriu o processo, o que pediu e por quê (os primeiros documentos).
2. **Por que está nesta unidade agora:** quem mandou, com que documento, para fazer o quê (os últimos despachos e os
   andamentos). Entre as unidades da DIRPPO o processo pode chegar sem documento de saída, só com o andamento de
   envio, porque a conversa foi entre os servidores. Nesse caso diga isso ("remetido pela <UNIDADE> em dd/mm, sem
   despacho") e não procure nem invente o despacho: o que se espera vem do processo e da atribuição da unidade.
3. **Pedidos feitos no meio do caminho:** o que outras unidades e órgãos pediram, exigiram ou decidiram ao longo do
   processo, e se foi atendido.
4. **Pedidos paralelos:** o que corre junto (outro pedido no mesmo processo, parte que cabe a outra unidade, processo
   relacionado citado).
5. **O que exatamente a unidade tem de fazer:** o objeto e o alcance. Num pedido de aprovação de empreendimento: é só
   galeria de águas pluviais, só pavimentação, tem obra de arte, é ligação predial, é primeira análise ou reanálise?
   Num pedido de orçamento: é obra nova, remanescente (retomada), atualização, ou a peça pedida é termo de referência
   ou estudo técnico preliminar?
6. **O que a unidade já fez** neste processo, nesta passagem e nas anteriores.

O campo `pedido` conta essa história em ordem (pedido original → caminho → por que está aqui → o que fazer), com o
documento de cada passo; pode passar de quatro frases quando o processo tiver vários pedidos. O campo
`atendimento_anteriores` lista o que foi pedido antes e se foi atendido.

## 3. Depois de ler: enquadrar e tramitar
Com o processo entendido, enquadre o pedido numa atribuição da unidade (`.claude/regras/papel_da_unidade.md`), siga o
roteiro do tipo e proponha a resposta que faz o processo andar. Processo não fica parado por dúvida: se a leitura não
fechou o que se pede, a resposta é a diligência que esclarece, dizendo a quem perguntar e o quê.

## 4. Triagem, análise incremental e atualização rápida
- **Triagem** (lote grande, ou triagem inicial de processo que acabou de chegar) não lê tudo, então **não decide**: serve para ordenar a fila. A classificação e a
  prioridade são provisórias, `provavel_resposta` diz "A definir depois da leitura completa do processo." e
  `confianca` é "baixa — triagem". A análise que lê tudo vem depois.
- **Incremental e atualização rápida:** conforme `.claude/regras/incremental.md`, releia o `pedido` da análise
  rápida ou completa anterior e considere que o documento já registrado como lido por inteiro conta como lido e a
  conferência continua válida inclusive se o original faltar na coleta atual, e leia por inteiro os documentos novos,
  reabertos ou que ela não leu (se a anterior foi triagem, faça a leitura integral agora). Na continuação de minuciosa sinalizada pelo robô, use os registros da mesma coleta para acumular a leitura por inteiro de cada documento e a conferência de cada prancha. Só releia item integralmente conferido para resolver contradição. Em análise minuciosa nova, só reaproveite a leitura se a anterior for minuciosa com cobertura completa em `cobertura`, conforme a regra incremental.

## 5. Página citada: a do documento, não a do processo
Nos arquivos de `documentos/`, cada página começa com um marcador. Ao citar página (em `onde`, `pendencias`,
`fundamentacao`, na minuta e nas justificativas), use a página do **próprio documento**:
- `--- página 22 do documento (179 do PDF do processo) ---`: cite "pág. 22". O número entre parênteses conta o PDF do
  processo inteiro e não se cita; o carimbo "SEI … / pg. 179" no rodapé da página é esse mesmo número.
- `--- página 22 do PDF ---` (arquivo antigo ou documento lido do seu próprio PDF): se o primeiro marcador do arquivo
  for 1, cite o número como está; se não for, a página do documento é o número menos o primeiro marcador mais 1
  (primeiro marcador 158, trecho no 179: "pág. 22").
Quem recebe a exigência abre o documento dele, não o PDF do processo.
