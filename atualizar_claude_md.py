#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Atualiza o seu CLAUDE.md com as regras novas, sem mexer no resto (siglas e ajustes que
você ou o Claude Code já gravaram ficam). Pode rodar quantas vezes quiser."""
from pathlib import Path

arq = Path.home() / "sei_coleta" / "CLAUDE.md"
ANCORA = "## Saída por processo"

SECOES = [
    ("## Palavras-chave", '''## Palavras-chave
Preencha `palavras_chave` com 4 a 10 termos curtos que ajudem a achar o processo depois, tirados dos documentos (não invente):
- obra, local e programa: "Corredor T-7", "Av. Anhanguera", "Jardim Madri", "BRT";
- contrato e empresa: "Contrato 007/2025", "Designe";
- serviço ou assunto técnico: "reparo profundo", "compactação do subleito", "drenagem";
- norma central, se houver: "Lei 9.511/2014".
Use a grafia que aparece no documento, sem frases. Termos genéricos ("processo", "análise", "SEINFRA") não ajudam: deixe de fora. Na triagem leve, 3 a 5 termos bastam.
Consulte também `palavras_monitoradas.txt` (lista do usuário): se um desses termos for central no processo, use a mesma grafia.

'''),
    ("## Situação na GEREST e sugestão de resposta", '''## Situação na GEREST e sugestão de resposta
Antes de escrever, veja o que a GEREST já fez **nesta passagem** do processo (desde a última chegada à unidade): use a seção `DOCUMENTOS PRODUZIDOS PELA SEINFRA/GEREST NESTA PASSAGEM` do `para_analise.txt` (se não existir, deduza pelo `andamentos.txt`: "Gerado documento ..." na SEINFRA/GEREST depois da chegada; "Assinado documento ..." ou "Documento assinado eletronicamente por ..." no texto indicam assinatura). Leia esses documentos e compare com o pedido.

Registre a situação **só** em `documento_gerest` (o robô mostra numa seção própria, "Situação na GEREST"):
- "situacao": um destes valores: "nada produzido" | "em construção" (documento interno sem assinatura) | "pronto e assinado" | "pronto, assinado e enviado" | "só anexos" (a GEREST só incluiu arquivos) | "texto indisponível" (há minuta, mas o texto não veio na coleta);
- "tipo": Despacho, Nota Técnica, Parecer, Ofício, Memorando… (o documento principal);
- "documento": como em documento_pedido, ex.: "Despacho 564/2026 (11680355), de 02/10/2026";
- "atende": "sim" | "em parte" | "não" | "não avaliável";
- "observacao": em uma frase, o que falta (ajuste, anexo, quantitativo, fundamentação, assinatura, encaminhamento).

Em `provavel_resposta` (mostrado como **"Sugestão de resposta"**) escreva só a resposta sugerida: tipo de ato, destino e conteúdo essencial, sem repetir a situação da GEREST. Se já houver documento que atende, a sugestão é o próximo passo (ex.: "Assinar o Despacho 564/2026 e remeter à GERAAM para liquidação"); se atende em parte, o que acrescentar; se nada foi produzido, a resposta a elaborar.
Documentos cancelados não contam; documentos de passagens anteriores servem só como contexto. Se a GEREST já assinou um documento que atende, registre em `pendencias` que falta encaminhar ou concluir.

'''),
]
SECOES.append(("## Processo de fora da GEREST ou com acesso restrito", '''## Processo de fora da GEREST ou com acesso restrito
O `para_analise.txt` avisa no início quando o processo **não passou pela GEREST** ou tem **restrição de acesso** (restrito/sigiloso).
- Fora da GEREST: faça um resumo útil para a unidade. Em "pedido", o objeto do processo e a última movimentação (quem fez o quê, onde está agora); em "provavel_resposta", se há algo para a GEREST acompanhar ou fazer (ex.: relação com obra, contrato ou processo da unidade) ou "Nenhuma ação da GEREST: processo de outra unidade"; "competencia": de quem é e por quê; "classificacao" pela lista (em geral "Não é competência da unidade (encaminhar)" ou "Ciência / arquivamento"); "prioridade": baixa, salvo relação direta com a GEREST; `documento_gerest.situacao`: "não se aplica".
- Restrito/sigiloso: muitos documentos aparecem como `[sem acesso]`. Analise pelo histórico (`andamentos.txt`) e pelos títulos da lista de documentos, sem deduzir o conteúdo; diga em "confianca" que a análise é limitada e em "pendencias" o que precisa ser visto por quem tem acesso.

'''))
SECOES.append(("## Desenhos, digitalizados e imagens", '''## Desenhos, digitalizados e imagens
Na lista de documentos do `para_analise.txt`, `[DESENHO]` marca projetos e pranchas, e "+ imagens: documentos/NNN_img_p1.png" indica as páginas salvas como imagem (desenhos e PDFs digitalizados, que quase não têm texto).
- Se o documento for importante para o pedido e o texto não bastar, abra as imagens com a ferramenta de leitura (ela mostra a imagem). No máximo 2 imagens por processo na triagem leve, e 4 na análise completa.
- Em desenhos, leia o carimbo (título, prancha, escala, data/revisão, responsável) e o que a planta mostra; não deduza o que não estiver legível.
- Arquivos DWG/DXF: só a análise minuciosa os lê (o robô extrai camadas, textos, cotas, áreas e imagem em `documentos/NNN_dwg*`, índice em `documentos/_cad.txt`; passo 3f). Nas demais, cite-os pelo nome. Projeto para aprovação sem DWG é falta a cobrar (📐), na minuciosa.

'''))
SECOES.append(("## Redação e revisão de documentos", '''## Redação e revisão de documentos
O robô pede textos pelo comando `/redigir-documento` (arquivo de minuta em `minutas/`). Regras:
- Âmbito técnico e das competências da SEINFRA (Regimento, normas técnicas, projetos, obras). Sem opinião jurídica ou política.
- Nada inventado: o que não estiver nos arquivos vira [CONFERIR: …].
- Na revisão, preserve a decisão e o estilo do servidor; explique cada mudança em "sugestoes".
- O texto vai sem cabeçalho, número, data e assinatura (o SEI coloca). O servidor confere e assina no SEI.

'''))
SECOES.append(("## Processos relacionados", '''## Processos relacionados
Na análise profunda, procure no `caixa/_mapa.tsv` (gerado pelo robô; uma linha por processo, inclusive os que saíram) os processos ligados a este: os citados nos documentos, os que citam este, os do mesmo endereço ou bairro, do mesmo interessado e do mesmo assunto. Use Grep no mapa (não leia o arquivo inteiro) e abra só o `analise.json` de até 5 candidatos. Grave "relacionados" com {"processo", "motivo", "situacao"}; duplicidade, conflito ou dependência entre processos vão também em "pendencias". Nas análises comuns, "relacionados" pode ficar de fora.

'''))
SECOES.append(("## Rede de competências da Prefeitura", '''## Rede de competências da Prefeitura
Além do Regimento da SEINFRA (`normas/regimento/`), há os regimentos das outras secretarias e a LC 382/2024 em `normas/regimentos_prefeitura/` (índice em `_indice.txt`, com o artigo de cada unidade).
- Use-os para dizer **de quem é a competência** quando não é da GEREST e **para qual unidade encaminhar**, citando secretaria, unidade e artigo (ex.: "Regimento da Secretaria Municipal da Fazenda, art. 25").
- Vários regimentos são de 2021: a LC 382/2024 renomeou, criou e extinguiu órgãos (ex.: Planejamento Urbano e Habitação → Planejamento e Urbanismo Estratégico; Desenvolvimento Humano e Social extinta, com atribuições em Políticas para as Mulheres, Assistência Social e Direitos Humanos; criadas Habitação e Regularização Fundiária, Eficiência e Casa Civil). Confira o nome atual na LC 382 antes de indicar o destino e diga quando a competência veio de regimento anterior à LC 382.
- Abra só o trecho necessário (grep pelo nome da unidade ou pelo assunto); nunca o arquivo inteiro.

'''))
SECOES.append(("## Competência da GEREST e correções dos servidores", '''## Competência da GEREST e correções dos servidores
**Competência.** Preencha sempre `competencia_gerest` com "sim", "não" ou "em parte", com base no Regimento da SEINFRA (art. 23 para a GEREST) e nos regimentos das outras secretarias. Quando for "não" ou "em parte", preencha `destino_sugerido` com a sigla da unidade competente (ex.: "SEINFRA/GERSOV") e cite o artigo em `competencia`. O robô marca esses processos como "↪️ fora da competência" na caixa, no cartão e na planilha. Não marque "não" só porque falta documento: competência é sobre a matéria do pedido.

**Correções.** Antes de analisar:
- se a pasta do processo tiver `correcao.json`, a correção do servidor vale mais que a sua leitura: aplique-a e diga em "confianca" que a análise incorporou a correção;
- leia as últimas linhas de `aprendizados.md` (correções feitas em outros processos) e aplique o mesmo raciocínio a casos parecidos (mesma unidade de origem, mesmo assunto, mesma confusão de competência).

**Confiança.** Use "alta" só quando leu o documento do pedido e os documentos da GEREST da passagem e a competência está clara no regimento; "média" quando faltou algum documento ou a competência depende de interpretação; "baixa" na triagem leve, com documentos sem acesso ou com texto ilegível. Diga sempre o motivo.

'''))
SECOES.append(("## Análise incremental e profundidade", '''## Análise incremental e profundidade
**Incremental.** Se a pasta do processo tiver `analise_anterior.json` (o `para_analise.txt` traz a seção "ANÁLISE INCREMENTAL"), NÃO refaça tudo: parta da análise anterior, leia só os andamentos e documentos novos (e os que antes não abriam e agora foram lidos) e os trechos necessários para atualizar os campos afetados. Mantenha o que continua válido, atualize pedido, situação, sugestão, pendências e confiança se mudaram, e acrescente em `"historico"` um item {"em": "AAAA-MM-DD", "mudou": "o que a novidade alterou"}. Grave o resultado em `analise.json` (a anterior fica como está).
**Profundidade.** Preencha `"profundidade"`: "triagem" (lote grande, leitura rápida), "completa" (padrão) ou "minuciosa" (só pelo comando /analisar-minucioso). Preencha também `"analisado_em"`. Uma análise incremental mantém a profundidade da anterior.

'''))
SECOES.append(("## Biblioteca de normas e procedimento interno", '''## Biblioteca de normas e procedimento interno
Além das normas acima, há `normas/biblioteca/` (índice com a hierarquia em `_indice.txt`): Plano Diretor (LC 349/2022), Código de Obras (LC 364/2023), LC 371/2024 (vazios urbanos), LC 379/2024 (HIS), Decreto 2.845/2025 (condomínios de lotes), Portarias SEINFRA 085/2022 e 262/2020, Diretrizes AMOB de execução (2010), instruções e especificações da GOINFRA, DNIT IPR-726 e o método DNER de pavimentos flexíveis (texto aproximado + imagens). Os desenhos padrão municipais estão em imagem em `normas/desenhos_padrao/`.
**IN-01/2024 da GEREST é procedimento INTERNO, não norma oficial.** Use-a como roteiro do que conferir (documentos de protocolo, etapas, prazos internos de 60 e 45 dias), mas não a cite como fundamento normativo em documento dirigido a terceiros: fundamente nas normas oficiais. Em conflito, prevalece a norma oficial.
Referências estaduais e federais (GOINFRA, DNIT, DNER) valem quando a norma municipal for omissa ou remeter a elas; diga isso ao citá-las.

'''))
SECOES.append(("## Citação de normas por extenso", '''## Citação de normas por extenso
Em `fundamentacao`, `competencia`, `provavel_resposta`, `pendencias` e nas minutas, cite a norma pelo NOME COMPLETO (tipo, número, data e assunto) e o dispositivo exato, ex.: "Lei Municipal nº 9.511, de 15 de dezembro de 2014 (Controle de Águas Pluviais e Drenagem Urbana), art. 15, inciso II" ou "Regimento Interno da SEINFRA (2021), art. 23, inciso VIII". Em `fundamentacao`, depois de cada citação, transcreva entre aspas o trecho essencial do dispositivo, copiado do arquivo da norma (nunca de memória). Use sempre "art. N, inciso X, § Y, alínea z" ou "item N.N" — é assim que o robô reconhece a citação e mostra o texto completo do artigo no Completo.

'''))
SECOES.append(("## Orçamento fora das análises e dos documentos", '''## Orçamento fora das análises e dos documentos
Por orientação do servidor (10/10/2026), a GEREST não trata de orçamento nas análises de projeto. Não exija, não cite e não comente orçamento da obra, planilha orçamentária, composição de custos, preços ou valores de obra: nem como pendência, nem em `pedido`, `provavel_resposta`, `fundamentacao` ou nas minutas, mesmo quando as diretrizes de 2010 pedem o orçamento (microdrenagem 4.9.1 I i; pavimentação item 3). Quantitativos podem ser conferidos como parte do projeto. A frase fixa do Termo de Aprovação sobre o empreendedor "arcar integralmente com os custos" de danos à rede continua como está.

'''))
SECOES.append(("## Conferência dos cálculos de drenagem", '''## Conferência dos cálculos de drenagem
Quando o processo trouxer cálculo de drenagem (galerias, sarjetas e bocas de lobo, reservatório de detenção, vazão de bueiro ou ponte, ligação de águas pluviais), retire os dados dos PDFs (memorial descritivo, memória de cálculo, tabelas do projeto, pranchas em imagem, outros documentos) e grave `<processo>/calculos_entrada.json` no formato descrito em `.claude/commands/conferir-calculos.md`. Copie os números como estão no documento, com a fonte de cada um ("Memorial descritivo (SEI 1234567), tabela 3"); o que não achar vai em "nao_encontrado", nunca inventado nem estimado. O robô roda a conferência (`sei_calculos.py`) depois que você termina, refaz as contas pelas normas de Goiânia e põe o que não confere nas pendências com o símbolo 🧮. Você não refaz as contas: só extrai os dados com cuidado.
**Apêndice 9 (tipologias de lançamento) é REGRA INTERNA da GEREST** (`normas/internas/apendice_9_tipologias_lancamento.txt`) e vale **só para ligação predial** (águas pluviais de um lote ou edificação ligadas à rede do Município: sarjeta, boca de lobo, PV ou galeria). Não o aplique a loteamento, condomínio, rede de galerias, reservatório nem obra viária. Serve só para avisar o analista na conferência (DN e vazão máximos por tipologia, válvula de fluxo unidirecional, dados que devem aparecer no desenho). Nunca o use como fundamento, nunca o cite em `fundamentacao`, `pendencias`, `provavel_resposta` ou nas minutas, nem como motivo de exigência. Os erros de cálculo se justificam pela norma oficial (Lei 9.511/2014, Diretrizes de Microdrenagem 2010, Portaria 043/2021) ou pela bibliografia técnica (Manning, Método Racional, Aron e Kibler, SCS/DNIT).

'''))
SECOES.append(("## Processo como um todo e pedidos anteriores", '''## Processo como um todo e pedidos anteriores
Pedido do servidor (16/10/2026): toda análise de processo e todo documento redigido olham o processo **inteiro**, em todas as passagens pela GEREST, não só o último documento. Antes de concluir:
1. Procure o que a GEREST (ou outra unidade técnica) já pediu ao interessado: análises técnicas, despachos de correções, ofícios, notificações e pareceres anteriores (`para_analise.txt`, `andamentos.txt` e, com grep, `processo_completo.txt`: "Análise Técnica", "Adequações Necessárias", "Documentação Pendente", "solicita", "apresentar", "corrigir"). Esta é a exceção à regra de abrir `processo_completo.txt` só em último caso.
2. Liste cada item pedido (com o número do item e o documento de origem, ex.: "item 2.1 da Análise Técnica nº 87/2026 (SEI 11767129)") e confira, nos documentos apresentados **depois** desse pedido (plantas, memoriais, ART, licenças, respostas), se foi atendido: "atendido" (cite o documento que atende), "em parte" (diga o que falta), "não atendido" ou "não verificável" (o documento não foi lido ou não abre).
3. Itens "não atendido" e "em parte" continuam como pendência, dizendo que é reiteração (ex.: "Reitera-se o item 2.1 da Análise Técnica nº 87/2026: apresentar…"). Itens atendidos não voltam como pendência. Exigência que não estava nos pedidos anteriores e não vem de documento novo deve ser marcada como nova, para o servidor decidir se mantém.
4. Grave o resultado em `atendimento_anteriores` (lista de {"item", "origem", "situacao", "onde"}); sem pedido anterior, grave `[]`. Na análise incremental, confira os itens contra os documentos novos e atualize a situação.

'''))
CAMPOS = [
    ('"atendimento_anteriores"', '  "atendimento_anteriores": [{"item": "2.1 apresentar memória de cálculo das sarjetas", "origem": "Análise Técnica nº 87/2026 (SEI 11767129)", "situacao": "atendido | em parte | não atendido | não verificável", "onde": "Memorial 11801234, págs. 3-5"}],'),
    ('"palavras_chave"', '  "palavras_chave": ["Corredor T-7", "Contrato 007/2025", "reparo profundo"],'),
    ('"relacionados"', '  "relacionados": [{"processo": "26.18.000001234-5", "motivo": "mesma galeria da Rua X; pedido repetido", '
                       '"situacao": "na caixa | saiu"}],'),
    ('"profundidade"', '  "profundidade": "triagem | completa | minuciosa",\n  "analisado_em": "AAAA-MM-DD HH:MM",'),
    ('"competencia_gerest"', '  "competencia_gerest": "sim | não | em parte",\n  "destino_sugerido": "sigla da unidade competente, se não for da GEREST",'),
    ('"documento_gerest"', '  "documento_gerest": {"situacao": "nada produzido | em construção | pronto e assinado | '
                           'pronto, assinado e enviado | só anexos | texto indisponível | não se aplica", "tipo": "Despacho", '
                           '"documento": "Despacho 564/2026 (11680355), de 02/10/2026", '
                           '"atende": "sim | em parte | não | não avaliável", "observacao": "o que falta, em uma frase"},'),
]
REFERENCIA = '  "confianca": "alta | média | baixa — motivo",'

s = arq.read_text(encoding="utf-8")
if "<!-- Manual comum com perfis por unidade -->" in s:
    print("O CLAUDE.md já usa perfis por unidade. Nada a fazer.")
    raise SystemExit(0)
original, feito = s, []
TROCAS = [('**Apêndice 9 (tipologias de lançamento) é REGRA INTERNA da GEREST** (`normas/internas/apendice_9_tipologias_lancamento.txt`): serve só para avisar o analista na conferência (DN e vazão máximos por tipologia, válvula de fluxo unidirecional, dados que devem aparecer no desenho).', '**Apêndice 9 (tipologias de lançamento) é REGRA INTERNA da GEREST** (`normas/internas/apendice_9_tipologias_lancamento.txt`) e vale **só para ligação predial** (águas pluviais de um lote ou edificação ligadas à rede do Município: sarjeta, boca de lobo, PV ou galeria). Não o aplique a loteamento, condomínio, rede de galerias, reservatório nem obra viária. Serve só para avisar o analista na conferência (DN e vazão máximos por tipologia, válvula de fluxo unidirecional, dados que devem aparecer no desenho).'),   # 12.1: Apêndice 9 só para ligação predial
          ("- Planilha orçamentária / composição de custos\n", ""),     # 10.10.8: orçamento fora das análises
          ("(Regimento, normas técnicas, projetos, obras, custos)", "(Regimento, normas técnicas, projetos, obras)"),
          ('Para outras siglas, deduza pelo cabeçalho dos documentos e diga que é dedução. Se descobrir uma sigla com segurança, acrescente-a nesta tabela.',
           'Para outras siglas, consulte também `siglas.md` (siglas descobertas em análises anteriores); se não estiver lá, deduza pelo cabeçalho dos documentos e diga que é dedução. Se descobrir uma sigla com segurança, acrescente uma linha em `siglas.md` (no formato da tabela acima). Não tente alterar este CLAUDE.md: ele é protegido e a gravação será negada.')]
TROCAS.append(('- Arquivos DWG/DXF não têm texto: cite-os pelo nome e diga que precisam ser abertos num programa de CAD.', '- Arquivos DWG/DXF: só a análise minuciosa os lê (o robô extrai camadas, textos, cotas, áreas e imagem em `documentos/NNN_dwg*`, índice em `documentos/_cad.txt`; passo 3f). Nas demais, cite-os pelo nome. Projeto para aprovação sem DWG é falta a cobrar (📐), na minuciosa.'))     # 2026-10-25.1: DWG lido na profunda
for velho_txt, novo_txt in TROCAS:                         # frases de versões anteriores, reescritas
    if velho_txt in s:
        s = s.replace(velho_txt, novo_txt)
        msg = ("siglas novas passam a ir para siglas.md" if "siglas.md" in novo_txt else
               "Apêndice 9 só para ligação predial" if "ligação predial" in novo_txt else
               "DWG/DXF lidos na análise profunda" if "_cad.txt" in novo_txt else "orçamento retirado")
        if msg not in feito:
            feito.append(msg)
SUBSTITUIDAS = ["## O que a GEREST já produziu"]          # seções de versões anteriores, trocadas pela nova
for velho in SUBSTITUIDAS:
    if velho in s:
        ini = s.index(velho)
        fim = s.find("\n## ", ini + 3)
        s = s[:ini] + (s[fim + 1:] if fim >= 0 else "")
        feito.append(f"removida a seção antiga '{velho.strip('# ')}'")
import re as _re
if '"documento_gerest"' in s and '"tipo": "Despacho"' not in s:   # modelo antigo do campo
    s = _re.sub(r'^\s*"documento_gerest": \{.*\},\s*$\n?', "", s, count=1, flags=_re.M)
for titulo, texto in SECOES:
    if titulo not in s:
        s = s.replace(ANCORA, texto + ANCORA, 1) if ANCORA in s else s.rstrip() + "\n\n" + texto
        feito.append(titulo.strip("# "))
for marca, linha in CAMPOS:
    if marca not in s:
        if REFERENCIA in s:
            s = s.replace(REFERENCIA, REFERENCIA + "\n" + linha, 1)
        else:
            s += f"\nNo analise.json, inclua também: {linha.strip().rstrip(',')}\n"
        feito.append(f"campo {marca}")
if s == original:
    print("O CLAUDE.md já está atualizado. Nada a fazer.")
else:
    arq.with_name("CLAUDE.md.antes-atualizacao").write_text(original, encoding="utf-8")
    arq.write_text(s, encoding="utf-8")
    print("CLAUDE.md atualizado: " + "; ".join(feito) + " (cópia anterior em CLAUDE.md.antes-atualizacao).")
