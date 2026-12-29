# Índice do servidor de arquivos (GEREST, GERCON, DTDP)

18/12/2026 (dono): o índice das pastas e arquivos do servidor `\\10.52.1.39\seinfra$` está em `normas/servidor_arquivos/<UNIDADE>/`. Use-o na resposta dos processos quando ajudar a achar onde está um projeto, levantamento, orçamento, medição ou documento antigo que não veio no SEI.

## Seção automática no para_analise.txt
A coleta já procura no índice os números SEI (deste processo e os citados), os contratos, os bairros e as ruas, e põe o resultado na seção `##### ARQUIVOS NO SERVIDOR` do `para_analise.txt`, inclusive na triagem. A seção lista no máximo 15 pastas: primeiro as que trazem o número do processo ou do contrato, depois as que combinam mais termos. As pistas são automáticas e podem trazer homônimos, por exemplo outro bairro com o mesmo nome de rua. Use as que tiverem relação clara com o pedido. Quando a seção não existir ou não bastar, procure você mesmo como abaixo (fora da triagem).

## Quando consultar
- Quando o processo pede ou cita um projeto, levantamento topográfico, as built, orçamento, medição ou estudo que não está nos autos.
- Quando a resposta depende de trabalho anterior da unidade sobre o mesmo lugar, a mesma obra ou o mesmo contrato, por exemplo uma cobrança do MP, do TCM ou da Câmara sobre uma obra antiga.
- Quando a análise vai pedir a outra unidade algo que pode já estar no servidor.

## Como procurar (só com grep, nunca leia o .tsv inteiro: eles têm até 94 MB)
1. Comece por `pastas.tsv` e depois vá para `arquivos.tsv`:
   `grep -i 'termo' normas/servidor_arquivos/*/pastas.tsv | cut -f1,3,7,11,13,14 | head -40`
2. Termos, nesta ordem:
   - o número SEI deste processo e dos processos relacionados, sem o dígito (ex.: `25.28.000002111`). Teste também só os dígitos, porque o nome da pasta às vezes não tem os pontos;
   - o número do contrato;
   - o nome do empreendimento, do bairro, da rua ou da obra. Procure com e sem acento (`petr.polis`) e com abreviações (`JD`, `RES`, `AV`).
   Bairro grande dá milhares de linhas (Jardim Petrópolis: mais de 2 mil pastas). Nesse caso, estreite com um segundo grep pela rua, pela obra ou pelo tipo (`grep -i 'petr.polis' … | grep -i 'tupinamb'`, `| grep -i 'drenagem\|pavimenta'`). Prefira as pastas mais recentes (coluna 11) e as que têm número SEI. Use também as variações do nome do bairro: `JD`/`Jardim`, `RES`/`Residencial`, `ST`/`Setor`.
   Não achar nada não prova que o material não existe: o nome da pasta pode ser outro. Diga "não localizado no índice com os termos X e Y".
3. Para ver os arquivos de uma pasta achada: `grep -F 'caminho da pasta' normas/servidor_arquivos/<U>/arquivos.tsv | cut -f3,5,6,9 | head -60`.

Colunas:
- `pastas.tsv`: unidade, caminho, caminho_relativo, nivel, nome, arquivos_diretos, arquivos_total, subpastas, tamanho_total, extensoes, modificado_mais_recente, modificado_mais_antigo, processos_sei, contratos, anos, marcas, restrito, erro.
- `arquivos.tsv`: unidade, pasta, nome, extensao, tamanho, modificado, processos_sei, contratos, revisao.

## Como usar o que achar
- O índice só tem nomes, datas e tamanhos. O conteúdo dos arquivos não foi lido. Nunca afirme o que o arquivo diz. Escreva "consta no servidor da GEREST a pasta `…` (arquivos de 2024, 12 DWG)" e deixe para o servidor abrir e conferir.
- Na `provavel_resposta` e nas `pendencias`, indique o caminho completo (o da coluna `caminho`, `\\10.52.1.39\…`) para o servidor achar rápido. Na minuta que vai para fora da SEINFRA, não cite o caminho interno: diga só que o material foi localizado nos arquivos da unidade e precisa ser juntado ao processo.
- Uma pasta com o nome do lugar não prova que a obra foi feita nem que o projeto foi aprovado. É uma pista para o servidor conferir.
- Pastas de colaboradores (`COLABORADORES/<nome>`) são trabalho pessoal em andamento. Cite-as como "pasta de trabalho de <nome>", sem tratar o conteúdo como versão oficial.
- Linha com `restrito` preenchido: não cite o caminho e diga só que há material restrito a conferir.
- Data do índice: veja `log.txt` de cada unidade (feito em 17 e 18/12/2026). O que foi criado depois disso não está no índice.

## Arquivo necessário para responder

29/12/2026 (dono). Na análise geral e na detalhada, só quando a resposta depender do **conteúdo** de um arquivo identificado nas pistas, inclua na raiz de `analise.json` o campo opcional `"arquivos_necessarios": [{"caminho": "caminho completo com nome e extensão", "motivo": "o que precisa conferir para responder"}]`. Peça no máximo três arquivos. Confira antes os autos e a pasta `arquivos_servidor/` do processo. Trate os arquivos enviados como subsídios internos, sem presumir juntada ao SEI. Omita o campo na triagem e quando já tiver o conteúdo. Não peça pastas, arquivos restritos ou nomes deduzidos.
