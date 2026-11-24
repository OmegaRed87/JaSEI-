ACHADOS: 3

# Já SEI! · 17ª revisão · 2026-11-23.13 (`7554f94`)

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — O pré-parecer de projeto e o orçamento a partir de pranchas exigem um registro imediato que o pedido do robô restringe. | `CLAUDE.md:16`, `.claude/regras/pranchas.md:3,9,11`, `.claude/commands/pre-parecer.md:14,29`, `.claude/commands/orcar-projeto.md:15,26`, `jasei/analise.py:562–569,653–656`, `jasei/unidades/gercon.py:389,608` | Com o perfil GERCON, o pré-parecer diz “Grave o JSON indicado no argumento” e “vale `.claude/regras/pranchas.md`” quando avalia o projeto. O orçamento diz “Grave o `sugestoes.json` indicado” e pede a mesma regra quando a decisão vem de prancha. O item 3 da regra manda “acrescente a linha dela em `pranchas_conferidas.md`, na pasta do processo”. Nos dois pedidos montados, o robô acrescenta “só leia os arquivos e grave o arquivo pedido”. A autorização explícita incluída na 16ª rodada cobre a avulsa. [Reprodução](reproducoes_2026-11-23_l/instrucoes.py) | Quando o serviço usa pranchas, indicar no comando e no pedido do robô se o Markdown é uma segunda saída e onde fica. No orçamento autônomo, indicar a pasta do registro mesmo quando não houver pasta de processo associada. |
| Média | A2 — A rápida da GERCON recebe duas instruções incompatíveis sobre os documentos iniciais de um orçamento já analisado. | `unidades/GERCON/perfil.md:72`, `.claude/roteiros/orcamento_gercon.md:7–12`, `.claude/commands/atualizar-analise.md:1,3,5`, `jasei/sei_chrome.py:426–429` | Processo de orçamento com análise completa, DFD inicial já lido e novo despacho que só responde ao pedido coberto. O perfil anexado diz “O primeiro passo dele vale em toda análise” e manda “ler os documentos iniciais e finais do processo”. A rápida manda ler “só os documentos que não constavam na análise anterior” e diz que o objetivo é “só registrar essa resposta, sem refazer a análise”. Nenhuma das exceções do comando se aplica ao cenário. A exceção introduzida para a triagem da GERCON em uma rodada anterior não resolve este pedido. [Reprodução](reproducoes_2026-11-23_l/instrucoes.py) | Explicitar no perfil que a rápida reaproveita a demanda já conferida e quando deve reabrir a instrução original, por exemplo se o novo documento mudar o objeto ou o escopo. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A consulta avulsa pode enviar a conferência e a planilha de uma extração anterior enquanto valida a cobertura da extração nova. | `jasei/analise.py:988–1011,1167–1183,1186–1196,1217–1227`, `jasei/rotinas.py:375–387,486–492` | Conferência guardada para CBR de 20%. A minuciosa grava extração integral com CBR de 1,5% e termina parcial por faltar a leitura de um despacho. A entrada nova fica no disco sem gerar conferência. Em seguida, `conferir_calculos` valida a entrada nova, envia “0 a verificar” e anexa o XLSX anterior. O recálculo da entrada nova produz duas verificações, incluindo a substituição de 1 m. Esperado enviar apenas relatório e planilha vinculados à entrada válida ou encaminhar a atualização da conferência. O caso não depende de concorrência nem de interação com o SEI. [Reprodução](reproducoes_2026-11-23_l/programacao.py) | Validar a origem do JSON e do XLSX antes de reutilizar o par. Se a entrada integral vigente ainda não tiver saída correspondente, gerar o par sob a trava ou encaminhar o fluxo explícito de atualização. Manter o envio de resultados guardados sem mesclar pendências em `analise.json`, inclusive após a rápida. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico atingiu o critério de evidência desta rodada. | — | — | — |

## Sugestões não obrigatórias

- Incluir na regressão da consulta guardada a sequência minuciosa parcial → consulta avulsa. O caso já coberto na suíte é rápida → consulta guardada.

## Suspeitas não confirmadas

- A leitura de células dos três modelos reais `.xls` ficou sem verificação. O conversor usado pelo projeto falhou com os três arquivos, usando perfil e saída temporários. Os achados de A sobre pranchas tratam das ordens de gravação e os de B tratam da versão do resultado entregue. Nenhuma correção proposta muda a leitura de planilha, CAD ou BDI.

## O que conferiu

- **Versão e histórico.** Usei a cópia existente em `./repo`, com HEAD `7554f94` e versão `2026-11-23.13`, indicada para a 17ª rodada. Consultei as revisões e entregas indicadas, inclusive as seções “Revisão (Claude)”. O projeto permaneceu sem alterações rastreadas.
- **A.** Cruzei manual, perfis de DIRPPO, GERAAM, GERCON e GEREST, modelo de perfil, comandos, regras e roteiros. Conferi referências no clone e por existência na instalação, a correspondência dos campos da análise com a publicação, o papel da unidade ativa, a barreira contra ordens em documentos e a geração das regras `deny` para edição. A avulsa autoriza expressamente `pranchas_conferidas.md` e `calculos_entrada.json` nos quatro perfis.
- **B.** Examinei os caminhos de admissão por cota de 70%/90%, uso previsto, pausa e virada, contexto de unidade em filas e threads, publicação e restauração, saneamento do dossiê, limpeza, painel e portal. O teste da 16ª rodada confirmou que `enviar_conferencia` só envia o guardado após uma rápida. A extração nova aceita chama `aplicar_calculos(extracao_nova=True)` antes do envio. Confirmei também a exclusão de `tipo: texto` no resumo, a restauração de análise e insumos após minuciosa rejeitada com `pedido` vazio e a condição de `pedido` textual preenchido para preservar publicação simples concorrente.
- **Suíte.** Em HOME temporário, 1.568 testes em 225,942 s, com 1.509 aprovados, 16 pulados, 42 erros e uma falha. Os 43 testes com erro ou falha coincidiram por nome e tipo com a lista do sandbox da 16ª entrega, incluindo `test_termo_nome_arvore` e a falha de recálculo XLSX. Os cinco testes específicos da 16ª rodada passaram.
- **C.** Reexecutei a conferência atual em memória nas 179 entradas reais localizadas em `caixa/` e `unidades/`, com 4.039 trechos e zero falhas de seção. As contas independentes coincidiram para Manning em PEAD DN 600 (0,798215 m³/s), sarjeta triangular (408,571 L/s), volume por semi-distância (210 m³), H20 (aproximadamente 25 cm), carga rodoviária ABTC (60,0 kN/m) e preço após BDI (R$ 154,93). Cruzei também a suíte de drenagem, pavimento, desenho, tubos, DWG/DXF, limpeza e orçamento. Nenhum achado altera fórmula ou exige reclassificação dos resultados técnicos reais. [Controles](reproducoes_2026-11-23_l/controles.py)
- **Acervo de orçamento.** O leitor atual encontrou 29 quadros em 25 arquivos civis e quatro quadros em dois arquivos de infraestrutura de BDI, sem alertas. Para novembro de 2026, selecionou julho de 2026 e abril de 2026, respectivamente. As propostas no relatório mantêm esses resultados. Os três modelos reais `.xls` foram submetidos à conversão local, que falhou antes da leitura de células.

### Como executar as reproduções

A partir da pasta deste relatório, com o clone em `./repo`:

```bash
home_tmp=$(mktemp -d)
mkdir -p "$home_tmp/.config/sei_coleta"
ln -s "$PWD/repo" "$home_tmp/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$home_tmp/.config/sei_coleta/telegram.json"
for script in reproducoes/*.py; do
    HOME="$home_tmp" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1 \
        /home/gustavo/sei-venv/bin/python "$script" || exit
done
```
