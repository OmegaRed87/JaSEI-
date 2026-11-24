Classifique os documentos de um processo novo da unidade ativa, que serão incluídos no SEI como documentos externos.

Arquivos (caminhos absolutos): $ARGUMENTS

1. Leia o novo.json no caminho indicado acima. Ele traz "tipo_processo", "especificacao", "interessado" e "arquivos" (cada um com "arquivo", o nome; "caminho"; e às vezes "dica", a legenda que o servidor escreveu no Telegram).
2. Abra cada arquivo com a ferramenta Read para entender o que é. PDF grande: leia só as primeiras páginas (pages "1-3"). Imagem: olhe a imagem. Formato que não dá para abrir (DWG, ZIP, planilha): use o nome e a dica.
3. Para cada arquivo, escolha:
   - "tipo_sei": o tipo de documento externo no SEI. Se o arquivo da lista oficial existir no caminho indicado acima, escolha SÓ entre os nomes do campo "tipos" dele (é a lista real do SEI de Goiânia). Sem a lista, use um nome comum do SEI: Requerimento, Ofício, Projeto, Planta, Memorial Descritivo, Memorial de Cálculo, Anotação de Responsabilidade Técnica, Licença, Decreto, Contrato Social, Documento de Identificação, Procuração, Declaração, Comprovante, Relatório, Relatório Fotográfico, Certidão, Laudo, Parecer, Planilha, Orçamento, Cronograma, Mapa, Termo, Anexo.
   - "nome_arvore": como o documento aparece na árvore, curto (até 50 caracteres) e específico. Ex.: "Drenagem - Planta Geral", "Pavimentação - Memorial de Cálculo", "ART 1020240012345", "Licença Ambiental de Instalação 123/2025". Não repita o tipo no começo do nome.
   - "data": data do documento (dd/mm/aaaa), se estiver nele (data de assinatura, emissão ou do carimbo); senão, deixe "".
   - "formato": "nato" (gerado no computador: PDF de projeto, documento assinado digitalmente) ou "digitalizado" (foto ou escaneamento de papel).
   - "observacao": uma linha com o que o documento é (ex.: "planta de drenagem, pranchas 1 a 4, com carimbo da SEPLANH"). Se faltar assinatura, ART, carimbo ou página, diga.
4. Acrescente no novo.json, no mesmo caminho absoluto, sem apagar os outros campos:
   - "classificacao": lista, na MESMA ordem de "arquivos", com {"arquivo","caminho","tipo_sei","nome_arvore","data","formato","observacao"} ("arquivo" e "caminho" copiados de "arquivos");
   - "resumo": duas ou três linhas sobre o conjunto (o que é pedido, empreendimento, interessado, CNPJ, responsável técnico e ART, se aparecerem);
   - "faltando": lista do que costuma acompanhar esse tipo de pedido na unidade ativa e não veio (ex.: ART de drenagem, memorial de cálculo, licença ambiental, decreto do loteamento, planta urbanística aprovada). Use as normas em normas/ e os checklists em normas/checklists/ se houver; não invente exigência.
Se o novo.json tiver "origem": "anexar", os arquivos vão para um processo que JÁ EXISTE (campo "numero"): não há tipo nem especificação a definir; classifique cada arquivo do mesmo jeito e, se houver coleta desse processo em caixa/ (dados.json, para_analise.txt), use-a para entender o contexto; em "faltando", só o que esses arquivos pedem e não veio (pode ficar vazio).
Não invente dados: o que não estiver no arquivo fica vazio. Grave só o novo.json. No fim, responda em uma linha.
