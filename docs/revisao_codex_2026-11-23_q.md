ACHADOS: 3

Rodada 22 do Já SEI! · versão 2026-11-23.18 · commit `eb20abe`

## A · Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
| --- | --- | --- | --- | --- |
| Média | A1 — Classificar anexos aponta para dois caminhos relativos à raiz do projeto em uma sessão iniciada na pasta da unidade. | `.claude/commands/classificar-anexos.md:3,5,8`; `jasei/processo_novo.py:34,56–57,490–491`; `jasei/nucleo.py:357–359`; `jasei/analise.py:112–120,220–221,897`; `sei_preparar.py:956` | O comando diz “Leia o novo.json” e “Se existir estado/_tipos_externo.json, escolha SÓ entre os nomes da lista”. O robô passa `novos/<id>/novo.json` relativo à raiz. A sessão do Claude começa na pasta da unidade ativa. A lista oficial está instalada apenas na raiz. A reprodução monta a instrução efetiva com um `novo.json` fictício e testa a existência da lista instalada no caminho indicado. Ambos os caminhos resolvem na GEREST e ficam ausentes na GERCON, GERAAM e DIRPPO. A raiz está autorizada por `--add-dir`; o comando deixa para o Claude descobrir onde os arquivos estão, ou usar a lista genérica quando o caminho consultado não existe. É o fluxo de anexos externos, distinto da redação corrigida na rodada 21. [Reprodução](reproducoes_2026-11-23_q/lista_tipos_externos.py) | Passar o caminho absoluto do `novo.json` e da lista global de tipos externos. O comando deve citar os caminhos recebidos e usar a lista genérica quando faltar a lista global. |

## B · Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
| --- | --- | --- | --- | --- |
| Alta | B1 — Nova pendência pode ficar fora da revisão e o robô pode sugerir aprovação quando duas análises são publicadas no mesmo minuto. | `jasei/redacao.py:1164–1174,1181–1188,1250–1255,1277–1280` | Publiquei uma análise com “Anexar documento A” no segundo 1 e descartei a pendência pelo fluxo de revisão. Publiquei outra com “Corrigir projeto B” no segundo 35 do mesmo minuto. Ao chamar novamente “Produzir análise técnica”, a revisão manteve apenas “Anexar documento A” como descartada e recomendou `at_aprovacao`. O esperado era abrir “Corrigir projeto B” como pendente e aguardar a revisão antes de recomendar um modelo. O mtime convertido para minutos é a única chave de comparação usada nesse ponto. [Reprodução](reproducoes_2026-11-23_q/pendencias_mesmo_minuto.py) | Vincular a revisão às pendências da análise que o robô leu, por exemplo com a impressão digital do conteúdo relevante, e usar o horário formatado para exibição. Para revisões legadas, comparar o texto e a ordem dos itens com a análise vigente antes de reaproveitar as decisões. |
| Média | B2 — Uma falha de redação restaura uma minuta cujo descarte já foi confirmado. | `jasei/redacao.py:229–242,546,868–870`; `jasei/roteador.py:389–390`; `jasei/rotinas.py:308–334` | Em “Ajustar minuta”, o executor simulado chamou o mesmo manipulador de “Descartar” que o roteador usa. O arquivo sumiu e o cartão confirmou “✖️ Minuta descartada.” O executor retornou código 1 e a restauração recriou a minuta vigente. O esperado era o arquivo continuar ausente após a confirmação. A captura e a trava da rodada 21 funcionam para falha sem outro escritor, mas o botão passa por fora da trava e o arquivo ausente é tratado como alteração da tentativa. [Reprodução](reproducoes_2026-11-23_q/descarte_minuta.py) | Coordenar descarte e redação para a mesma minuta. Se houver redação ativa, aplicar o descarte após o encerramento ou registrar explicitamente o descarte para que a tentativa abandone a saída e a restauração. Confirmar o descarte quando ele estiver efetivado. |

## C · Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
| --- | --- | --- | --- | --- |
| — | Nenhum defeito técnico confirmado pelos controles desta rodada. | — | — | — |

## Sugestões não obrigatórias

Nenhuma.

## Suspeitas não confirmadas

Nenhuma.

## O que conferiu

- **Base e histórico.** Usei o clone existente em `./repo` no commit destacado `eb20abe`. Consultei o histórico de achados e entregas de 22 e 23/11, com as decisões das seções de revisão. Os scripts escrevem em áreas temporárias. O projeto instalado foi usado em somente leitura.
- **Instruções.** Cruzei o manual comum, os quatro perfis, o modelo de perfil e os comandos com as saídas pedidas pelo robô. Chequei 102 referências literais a Markdown em 40 arquivos, considerando também o acervo instalado. Verifiquei a composição do comando de classificação nos quatro contextos de unidade, a barreira documental e as regras estáticas de proteção geradas para a raiz e para outras unidades. A confirmação do caminho absoluto de `tipos_sei` da redação veio da regressão da rodada 21.
- **Programação.** Examinei a seleção dos tetos de 70% e 90%, o custo previsto, a propagação do contexto da unidade para threads e a trava por processo. As 103 regressões de 23/11 passaram, incluindo as quatro da rodada 21. Redação e classificação já usam captura, restauração e validação do retorno. O B2 acima reproduz a interação com outro caminho de escrita. Conferi a geração do dossiê e as condições da limpeza de PDF, documentos e anexos compartilhados. Rodei também 177 testes focados de perfis, cota, BDI, CAD, desenho, tubos, pavimento, tabelas, composições e montagem, com 169 aprovados e 8 pulados.
- **Suíte completa.** A execução em processo único foi interrompida no sandbox. Dos 1.588 casos descobertos, 1.587 terminaram em lotes, com 1.528 aprovados, 16 pulados, 42 erros e uma falha. Apareceram as restrições de socket do painel e do portal, a falta do índice usado por `test_termo_nome_arvore` e o recálculo XLSX indisponível. O caso que lê o PDF real da Av. João Leite ficou sem conclusão, inclusive em execução separada. Os lotes de recuperação de planilhas usaram um executável temporário que retorna falha imediatamente no lugar do LibreOffice, após a conversão real falhar.
- **Técnica.** Recalculei em memória 199 entradas reais acessíveis pela árvore percorrida sem seguir diretórios simbólicos, sem falha de leitura do JSON. Houve 152 seções de rede, 76 de reservatório, 37 de HUT, 34 de sarjetas, 24 de lançamentos, 17 de pavimento, 10 de terraplenagem e 2 de dissipadores. Em entradas controladas, obtive 228,134 L/s pela fórmula de Manning para DN 400 e 320 m³ por semi-distâncias. No controle do reservatório, a vazão declarada de 2,950 m³/s supera o limite de cerca de 1,867 m³/s e a descarga calculada pelo orifício é de cerca de 0,694 m³/s. O resultado atual sinaliza `VERIFICAR`, assim como nas dez entradas reais em que a vazão declarada excedia o limite e a descarga usada no cálculo ficava abaixo dele. Li os quadros de BDI instalados em modo somente leitura, com 29 quadros em 25 arquivos civis e quatro quadros em dois arquivos de infraestrutura, sem alertas. A conversão dos três XLS reais instalados em `modelos/gercon/orcamento/` não produziu XLSX no sandbox. A conferência dos itens, títulos de grupos e fórmulas desses arquivos ficou pendente. Os três achados tratam de caminhos e estado do fluxo de trabalho, sem efeito sobre os resultados dos leitores de planilha, CAD e BDI. [Controles](reproducoes_2026-11-23_q/controles_tecnicos.py) · [Conferência em memória](reproducoes_2026-11-23_q/conferencia_real.py)

### Como executar as reproduções

A partir do diretório desta revisão, com o clone em `./repo`:

```bash
review_home=$(mktemp -d)
mkdir -p "$review_home/.config/sei_coleta"
ln -s "$PWD/repo" "$review_home/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$review_home/.config/sei_coleta/telegram.json"
export HOME="$review_home" PYTHONPATH=./repo
for caso in lista_tipos_externos pendencias_mesmo_minuto descarte_minuta; do
  /home/gustavo/sei-venv/bin/python "reproducoes/$caso.py"
done
```

As asserções dos três scripts verificam a ocorrência dos defeitos na versão revisada.
