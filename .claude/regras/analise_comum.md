# Regras comuns de análise

<!-- 2026-12-08 (dono): regras de análise compartilhadas por todos os motores. -->

1. Processos relacionados: o `caixa/_mapa.tsv` é só o índice. Para cada processo relacionado que importar (mesmo endereço, bairro, setor, empreendimento, convênio, ou ação judicial/órgão de controle sobre o mesmo assunto), abra a pasta dele em `caixa/AAAA-MM-DD/<numero_com_underscores>/` (resumo.txt, analise.json, para_analise.txt) e use os dados concretos (números SEI, datas, valores, situação). Ações judiciais e de órgãos de controle sobre o mesmo local SEMPRE entram em "relacionados" e numa pendência "Para o servidor".
2. Cobranças e reiterações: monte a cadeia completa (cada ofício/e-mail com número e data) e conte as reiterações por ela, sem estimar.
3. Diligência de órgão de controle ou judicial (MP, TCM, CGM, Justiça): calcule o prazo do órgão e o prazo interno em dias úteis a partir dos documentos; diga a consequência legal de não responder quando houver norma que a preveja; e, em "provavel_resposta", traga o texto sugerido item por item, com os dados encontrados nos autos e nos relacionados, e o que ainda falta para cada item.
4. Pranchas: só marque como conferida a prancha cuja imagem (`documentos/NNN_img_pN.png` ou `NNN_dwg_pN.png`) você abriu. Ler o texto extraído do PDF não é conferir a prancha; sem a imagem, escreva "não verificada" e não a conte em `pranchas_conferidas`.
5. Antes de gravar, releia o pedido do processo e confira se cada pergunta feita foi respondida em "provavel_resposta".
