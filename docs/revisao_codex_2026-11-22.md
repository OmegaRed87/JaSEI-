# Revisão do Já SEI! — 22/11/2026

`main` em `726611b`, versão `2026-11-22.2`. O Git em produção estava limpo na consulta inicial. As reproduções foram executadas no clone ou em diretórios temporários. A gravidade considera o efeito possível na conferência ou na operação. As entradas das tabelas são sintéticas.

## Parte técnica

| Prioridade | Achado em uma frase | Arquivo:linha | Como reproduzi (entrada → saída obtida × esperada) | Correção sugerida |
|---|---|---|---|---|
| alta | Uma fórmula sem cache pode tirar um item inteiro da conferência se outra fórmula tiver cache. | `sei_orcamento.py:75–80,348–351` | Planilha GERCON mínima com quantidade 2, unitário R$ 100, unitário com BDI sem cache e parcial de R$ 240 com cache → zero itens, sem aviso na aba × um item de R$ 240 após recálculo ou aviso em I9. O teste chama `conferir` com arquivo XLSX real gerado para o caso. | Detectar fórmulas sem valor nas células necessárias à conferência e reportar as que continuarem sem valor ou com erro depois do recálculo. |
| alta | A vazão declarada de um trecho sem área substitui as contribuições externas que já chegaram a ele. | `sei_calculos.py:419–431` | Dois ramos sem área descarregam 100 e 200 L/s em C, e C→D declara 100 L/s sem retirada ou desvio → 100 L/s dimensionados em C→D × 300 L/s pela continuidade e uma divergência de 200 L/s. | Usar a declaração como origem apenas quando o trecho efetivamente introduz uma contribuição externa. Em trechos de passagem, comparar a declaração à soma das origens. |
| alta | Um sufixo explícito de m³/s é descartado quando a vazão declarada entra por um campo em L/s. | `sei_calculos.py:80–110,361–363,421–424` | Trecho sem área com `q_proj_ls: "0,10 m³/s"` → 0,1 L/s na tabela e na conta × 100 L/s, ou rejeição explícita da unidade incompatível. | Preservar o sufixo até o ponto de conversão e normalizar para a unidade do campo. |
| média | A leitura de data-base ignora as declarações textuais das abas seguintes à primeira encontrada. | `sei_orcamento.py:200–230,256–265` | Primeira aba com data-base SINAPI agosto/2026 em célula mesclada, segunda com SICRO julho/2026 → só SINAPI 2026-08 × guardar também SICRO 2026-07 para comparar os preços do mês correto. | Ler as declarações de todas as abas, preservar o mês por fonte e sinalizar conflito para a mesma fonte. |
| média | O reservatório recebe OK na vazão de saída mesmo com descarga declarada negativa. | `sei_calculos.py:848–862` | Bacia de 20 ha, C pós de 0,60, tc de 15 min, Kc de 1,1 e `qs_proj: -1` → descarga de −1 m³/s com OK × dado inválido e descarga sem conferência. | Validar o domínio físico da descarga e dos parâmetros do orifício antes de usar a saída para o volume ou emitir OK. |
| média | A conferência do DXF mede um segmento curvo de polilinha leve como sua corda. | `sei_dwg.py:386–387,568–576` | DXF em milímetros com `LWPOLYLINE` de corda de 2.000 mm e bulge de 1 → 2,000 m × 3,142 m de extensão para um semicírculo. | Preservar o bulge ao ler os vértices e calcular o arco, inclusive o segmento de fechamento quando aplicável. |
| média | Pontas igualmente rasas em trecho sob a via recebem só alerta quando o destino tem nome de lançamento. | `sei_calculos.py:315–326,526–551` | DN 600, ambas as pontas a 1,00 m de profundidade, destino LANÇAMENTO e `fora_da_via: false` → ALERTA com 0,34 m de recobrimento × VERIFICAR. A comparação estrita entre as duas profundidades não entra no ramo que respeita o campo explícito. | Fazer a declaração explícita prevalecer sobre a heurística de nome também na verificação geral do trecho. |
| média | Nota de serviço decrescente fica sem figura de greide apesar de o cálculo de volume funcionar. | `sei_desenho.py:238–249,396–400,423–432` | Mesmas cotas válidas e duas estacas a 0 e 20 m, em ordem invertida → conta de 60 m³ nas duas ordens, figura vazia apenas em 20→0 × mesmo perfil esquemático nas duas ordens. | Ordenar as estacas válidas pela distância no caminho de renderização. |
| média | O volume por semi-distância muda com a ordem de seções conflitantes na mesma posição. | `sei_calculos.py:1640–1642,1656–1658,1761–1765` | Distâncias 0, 20, 20 e 60 m com áreas de corte 0, 2, 8 e 0 m² → 180 m³, ou 120 m³ com a entrada invertida × sinalização das áreas conflitantes a 20 m antes de totalizar. | Agrupar por distância, tratar duplicatas equivalentes e sinalizar divergências de área ou cota. |
| média | O leitor aceita JSON de DWG interrompido no meio da lista de objetos. | `sei_dwg.py:182–200` | JSON termina depois de uma entidade completa, antes de fechar `OBJECTS` e o documento → uma entidade aceita × erro de leitura. | Exigir que a lista e o objeto raiz sejam encerrados antes de aceitar os resultados. |
| média | Um Cd vazio é tratado como declarado na classificação da divergência. | `sei_calculos.py:836–847,863–869` | Orifício de 300 mm, profundidade de 2 m, saída declarada de 0,50 m³/s e `cd_orificio: ""` → usa Cd 0,62, calcula 0,2640 m³/s e emite VERIFICAR × ALERTA, conforme a regra para Cd ausente. | Distinguir valor informado e válido, campo vazio e campo inválido. Aplicar a mesma regra à saída de fundo e à soleira. |
| baixa | A verificação do dissipador SAF emite OK sem os dados necessários para calcular Froude. | `sei_calculos.py:1214–1220,1227–1258` | Bacia SAF e velocidade de 3 m/s, sem lâmina, diâmetro e vazão → Fr vazio e “dentro da faixa” × faixa de Fr e vazão não verificadas. | Identificar os critérios que ficaram sem dados e reservar OK para os que foram verificados. Manter o resultado para uso do analista. |
| baixa | Recobrimento igual a zero some da tabela. | `sei_calculos.py:524–540,668` | Ponta com profundidade igual ao DN mais parede → alerta na chegada ao lançamento e célula vazia × alerta e recobrimento de 0,00 m. | Usar o teste explícito de `None` também para formatar a tabela. |
| baixa | A mensagem de descarga não verificada atribui um máximo numérico a um dispositivo que define o coeficiente pré-desenvolvimento. | `sei_calculos.py:851–862` | Bacia sintética sem saída → o alerta chama o resultado de “o máximo que a lei admite” e cita apenas o art. 15, V, a × o texto local dessa alínea fixa C em função de tc. O art. 7º pede aproximação à vazão natural, com estudo específico, e o art. 11 trata do controle do pico. | Citar a alínea para a escolha de C e identificar o critério numérico como premissa da conferência associada aos arts. 7º e 11. |
| baixa | A conferência de pavimento transforma a substituição de 1 m recomendada pelo DNER em obrigação. | `sei_calculos.py:1510–1513` | CBR de 1,5%, material de substituição com CBR 8% e espessura de 90 cm → VERIFICAR porque o método “manda” substituir 1 m × alerta sobre o 1 m recomendado no item 8. As Diretrizes locais 2.3, III exigem substituição abaixo de 8%, sem fixar 1 m nesse inciso. | Manter o controle municipal de CBR e tratar a profundidade do método como recomendação bibliográfica. |
| baixa | A Tabela 7 recebe OK quando a espessura coincide, ainda que o revestimento seja de outro tipo. | `sei_calculos.py:1550–1561` | N de 2 milhões e tratamento superficial duplo de 5 cm → OK × alerta de que a Tabela 7 recomenda concreto betuminoso de 5 cm nessa faixa. | Conferir o tipo de revestimento junto com a espessura e manter o caráter de recomendação. |

## Parte de programação

| Prioridade | Achado em uma frase | Arquivo:linha | Como reproduzi (entrada → saída obtida × esperada) | Correção sugerida |
|---|---|---|---|---|
| alta | O dossiê conserva textos de exceções do roteador e linhas de erro do journal sem saneamento por campo. | `jasei/roteador.py:627–629`; `jasei/rotinas.py:1435–1449,1562–1564,1734–1746` | Exceção sintética com marcador de dado privado e journal substituído por duas linhas → rótulos de lentidão saneados e mensagem normal omitida, mas marcador preservado em `eventos_7dias.jsonl` e `journal_72h.txt` para erros × exportação de categoria e identificador técnico sem o valor privado. O teste grava apenas o ZIP temporário. | Emitir códigos ou mensagens estruturadas de erro nos eventos. Exportar campos permitidos e sanear linhas do journal antes de incluir o arquivo no dossiê. |
| alta | A limpeza pode selecionar PDF compartilhado depois que o estado de uma unidade que ainda o usa fica ilegível. | `sei_manutencao.py:121–133` | Estado antigo de saída na GEREST, estado ativo na GERCON e PDF compartilhado → inicialmente preservado. Truncar apenas o JSON da GERCON → PDF vira candidato à remoção × preservar enquanto faltar uma leitura confiável. A reprodução só lista candidatos. | Diferenciar estado ausente de estado encontrado e ilegível. Adiar a limpeza daquele PDF e sinalizar a unidade cujo estado falhou. |
| média | O controle geral permite começar uma chamada em uma janela diurna já acima de 70%. | `jasei/cota_claude.py:191–218,559–584`; `jasei/analise.py:753` | Às 14:00, leitura sintética de 75%, janela até 17:00, sem bloqueio semanal → `cota_batida=None` e `cota_permite=True` × recusa até 17:00 se 70% é o teto geral solicitado. O código atual aplica uma reserva da manhã separada e trata a leitura de 99% como limite do plano. | Aplicar o teto geral de 70% ao uso observado mais o previsto, mantendo a reserva matinal como restrição adicional quando aplicável. |
| média | Uma mudança de horário conhecida no primeiro tick após a data antiga pode ser interpretada como renovação ocorrida. | `jasei/rotinas.py:1615–1628` | No domingo o robô registra segunda 04:00. Na primeira observação posterior, segunda 04:05, a cota já informa quarta 04:00 → avaliação despachada como renovação da segunda × aguardar confirmação da renovação. Quando a mesma mudança é observada ainda no domingo, o controle não dispara na segunda. | Confirmar a virada por leitura de consumo ou outra evidência do novo ciclo quando o próximo horário muda para outro dia da semana. |
| média | Um plano com controle semanal ativo e horário inválido cai no calendário do plano sem limite. | `jasei/cota_claude.py:155–171`; `jasei/rotinas.py:1629–1635` | Controle ativo, horário sintético inválido e segunda 13:20 → despacha a recuperação do calendário fixo × aguarda horário semanal válido ou confirmação de uma renovação já observada. | Tratar ausência de horário válido e ausência de limite semanal como estados distintos. |
| média | Uma falha de gravação da cota é suprimida e deixa os chamadores com o estado anterior. | `jasei/cota_claude.py:58–69` | Horário antigo segunda 04:00, atualização para quarta 04:00 e gravação atômica simulada com erro de disco cheio → a função retorna sem aviso e a leitura continua na segunda × erro de persistência reportado. | Propagar a falha ou devolver um resultado verificável e emitir um evento técnico sem incluir o conteúdo do estado. |
| baixa | Um corte de memória registrado pode ser tratado como queda de internet antes de o código consultar o registro do corte. | `jasei/analise.py:763–779` | Trabalhador simulado termina com −9, grava registro de corte recente e a sonda responde indisponível → chama a espera de conexão, sem consultar a recuperação de memória × reconhecer o corte registrado antes de decidir como esperar ou retentar. | Consultar primeiro a evidência específica do corte e aplicar a condição de rede à tentativa seguinte. |

## Suspeitas não confirmadas

- O scanner de fórmulas percorre toda a extensão usada de todas as abas. Não medi consumo de memória no Pi com uma planilha esparsa representativa.
- O cálculo preliminar do extravasor soma uma saída de fundo estimada quando ela é desconhecida. Ainda falta verificar o efeito no parecer com uma curva cota–descarga e condição de jusante representativas.
- Os estados de melhoria e cota merecem verificação de atualizações concorrentes nos chamadores restantes. A substituição atômica confirma a integridade do arquivo individual, mas não valida toda a sequência de leitura, alteração e gravação.
- A revisão estática do painel, portal e configuração de ferramentas do Claude não confirma a topologia do Funnel, a política efetiva de encaminhamento do IP ou as permissões efetivas de uma execução em produção. Também ficou pendente verificar isolamento completo entre lotações e documentos restritos.

## O que conferiu

### Correções da rodada anterior

| Correção | Resultado |
|---|---|
| Reservatório sem saída | O caso original retorna ALERTA e deixa nulas as duas colunas de resultados dependentes da saída do projeto. A saída negativa e a atribuição legal da estimativa continuam abertas. O volume ainda pode aparecer como OK condicionado à saída máxima estimada. |
| Recobrimento no lançamento | Nos casos originais, a ponta rasa aparece na tabela e gera ALERTA. Com `fora_da_via: false`, gera VERIFICAR. O zero desaparece da tabela. Com as duas pontas igualmente rasas, o nome de lançamento ainda pode prevalecer sobre o campo explícito. |
| Área em ramais que voltam a se unir | O teste original passa e devolve 1 ha depois da reunião. A propagação de vazão externa ainda pode perder contribuições quando o trecho a jusante também declara vazão sem área. |
| Hn sem CBR do reforço | O caso original emite ALERTA para Hn. Ele depende de haver uma camada reconhecida como reforço com espessura informada e de as inequações poderem ser processadas. Não confirmei quebra em outro chamador. |
| Estacas decrescentes | O caso original de duas estacas produz os 60 m³ esperados. Estacas coincidentes com seções conflitantes ainda dependem da ordem de entrada. Em outro chamador, a figura de greide continua exigindo que a entrada já venha em ordem crescente. |
| Fórmulas sem resultados gravados | Correção parcial. Cache misto não aciona o recálculo. No sandbox, o teste de cache totalmente vazio não obteve o XLSX recalculado. `data_base_da_planilha` chama a mesma função e descarta o aviso de recálculo. |
| Divergência com Cd não declarado | O teste passa para campo ausente e para Cd numérico explícito. Campo vazio continua a receber VERIFICAR. |
| Renovação semanal observada | Passam o disparo cinco minutos após a virada observada e as regressões de mudança de dia antes do horário antigo. A mudança detectada só depois do horário antigo continua aberta. |
| Chave por renovação | O teste sintético dispara duas vezes para duas datas de renovação na mesma semana ISO. A gravação de sucesso inclui a chave temporal. O teste substitui o lançamento do trabalhador e não valida o ciclo de entrega das sugestões. |
| Recuperação às 13:15 sem limite semanal | O teste passa com bloqueio na manhã e disparo após 13:15. O caso de horário semanal inválido ainda cai no calendário fixo. |
| Evento `lento` e exportação | A fila sintética produz apenas `mensagem` e `botão`. O ZIP preserva esses rótulos e converte rótulo legado em `atendimento`. O saneamento é parcial para outras linhas e tipos de evento. |

### Contas e referências

- Rede circular de 600 mm com área de 1 ha, C 0,50, TR de 2 anos e declividade de 1%. Pela IDF e pelo Método Racional, obtive 124,93 mm/h e 173,5 L/s. Pela geometria da seção e Manning, obtive capacidade plena de 614,0 L/s, lâmina relativa de 36,4% e velocidade de 1,87 m/s, dentro da precisão da tabela. A inversão a partir da lâmina devolveu o mesmo n de Manning. Uma rede embaralhada voltou à ordem de montante para jusante e emitiu os apontamentos esperados para fundo de chegada inferior, geratriz incongruente e degrau de 2,50 m.
- O caso de reservatório de 20 ha deu 0,2640 m³/s para o orifício de 300 mm, Cd de 0,62 e carga de 1,85 m. A varredura independente da duração deu 10.529,7 m³ aos 203 min. Conferi a transição implementada de Kc de 1,20 para 1,2001, de 20 para 10 anos. A transcrição local da alínea b perdeu as células numéricas, portanto não a usei para validar esses dois números diretamente.
- Os controles reproduziram Manning em sarjeta triangular e canal retangular, vazão e velocidade críticas de bueiro celular, fórmula de orifício e Froude. No HUT para 1 km², tc de 60 min, CN 86 e TR 10 anos, o pico unitário foi de 3,140 m³/s por cm de chuva efetiva. A convolução independente da chuva em 24 blocos obteve pico de 12,257 m³/s. A razão entre o volume da convolução discreta e a chuva útil foi 0,9962.
- Para DNER 667, comparei H20 = 25,00 cm e H12 = 34,25 cm em N = 10⁶ aos exemplos arredondados de 25 e 34 cm e conferi as cinco faixas de revestimento da Tabela 7, além de executar os módulos de pavimento. Em DN 600 e recobrimento de 1 m, sem roda, a estimativa independente de Marston–Spangler deu 14,17 kN/m no ensaio, compatível com PA1. A tabela interna muda para PA2 a 2,03 m de profundidade nesse DN. A referência local da NBR 8890 associa A.1 à parede e A.5 à força isenta de fissura. Para semi-distância, 20 m entre áreas 2 e 4 m² e 30 m entre áreas 4 e 6 m² somaram 210 m³.
- O texto local da Lei 9.511/2014 confirma o art. 15, I para TR das estruturas abaixo de 100 ha, II para os coeficientes 0,50 e 0,70 no escopo indicado e IV para as faixas da IDF. As Diretrizes de Microdrenagem confirmam Manning e h/D de 0,82 em 4.9.5, II e III, e recobrimento de 1 m em relação ao pavimento em 4.9, V. A Portaria 043/2021 confirma HUT para OAC/OAE no art. 1º, CN 86/90 no art. 2º e carga de bueiro de até 1 m acima da geratriz ou da aduela no art. 3º, § 1º. As Diretrizes de Pavimentação confirmam rampa máxima de 9%, tratamento para cortes ou aterros acima de 50 cm e captação em cruzamentos em ponto baixo no item 2.4.3, I. Não cotejei todos os dispositivos citados no código.
- Na revisão estática de segurança, localizei no painel a trava por processo e `flock` no estado de acesso, no painel e portal a condição de IP de loopback para `X-Forwarded-For` e em `jasei/analise.py` a lista de ferramentas e a autorização de WebFetch por domínio. `RE_INJECAO` fica em `sei_resumo.py` e retorna trechos para a análise. Os controles HTTP que dependiam de socket ficaram sem validação dinâmica no sandbox.
- No orçamento sintético, `1.234,56` foi convertido para 1234,56, 9286,46 × 0,75 arredondou para R$ 6.964,85 e `#N/D` na coluna de preço com BDI gerou erro. O clone também serviu para testes dos módulos de tubos, CAD, orçamento, BDI, cota, rotina e acesso.

### Execução e limites

- **15 testes das correções anteriores:** 14 passaram e o teste de recálculo por LibreOffice falhou com `None` no lugar de 6. Essa primeira execução direta importou o bot antes de eu isolar sua inicialização. O carregador leu automaticamente a configuração local do Telegram. O sandbox impediu as tentativas de ajuste de permissão e nenhum valor foi exibido ou levado aos artefatos. As execuções seguintes usaram caminho privado temporário e, para os módulos que importam o bot, configuração sintética em memória.
- **Primeira descoberta isolada por caminho:** 1.042 testes contabilizados, com 86 erros, uma falha e 16 pulados. Vários módulos não chegaram a carregar sem a configuração do bot. Essa contagem não equivale à suíte de produção.
- **Rodada direcionada com configuração sintética e rede bloqueada:** 201 testes contabilizados, com uma falha de recálculo, cinco erros pela proibição de abrir socket local para o portal e um teste pulado. A verificação isolada de LibreOffice encontrou erro de acesso ao display X11 e saída 0 sem criar o arquivo. Sem display e com o backend headless, também não foi gerado um XLSX. As falhas de ambiente não foram lançadas como defeitos do produto.
- **Descoberta completa com configuração sintética:** 1.408 testes contabilizados em 226 s. Passaram 1.349, 16 foram pulados, 38 não puderam abrir sockets locais, três não receberam XLSX do LibreOffice, um dependia do índice local `_tipos_documento.json` e um falhou na asserção do recálculo. Um teste de integração referencia um projeto GERCON por caminho absoluto e o leu durante essa descoberta. O executor entregue agora exclui esse caminho, e a repetição dos módulos a partir de orçamento quantitativo confirmou o teste como pulado.
- **Módulos GERCON:** 203 testes contabilizados, 192 passaram e 11 foram pulados. Incluíram composição, tabelas por unidade, montagem, BDI, recape, levantamento, projetos de preço e confiabilidade da conferência.
- O executor de auditoria usa o Python do venv, substitui `Path.home()` e bloqueia rede e processos operacionais. Na descoberta recuperada, a sonda de disponibilidade e a espera de intervenção também são substituídas. Sem isso, o teste do corte de memória fica aguardando uma rede que o sandbox não oferece. Os textos normativos foram lidos diretamente na pasta de produção em modo de leitura. O executor entregue bloqueia a abertura de arquivos privados e operacionais conhecidos em produção. As planilhas privadas, caches reais e bibliotecas não versionadas não foram importadas para o clone.

## Fora do escopo desta rodada

- SEI, Chrome, porta 9222, Telegram, e-mail, execução do Claude e testes ao vivo no Funnel. Nenhum serviço foi reiniciado. Não houve edição nem commit em produção.
- Permanecem sem validação integral os cenários com bibliotecas e projetos reais ausentes no clone, o cotejo de todos os dispositivos normativos e uma segunda conta completa para cada família de cálculo e de orçamento. As tabelas registram as falhas que foram reproduzidas.

## Reproduções

- [revisao.py](reproducoes/revisao.py) gera os casos e contém as asserções independentes. Com o clone em `./repo`, execute `~/sei-venv/bin/python -B reproducoes/revisao.py`.
- [resultado.txt](reproducoes/resultado.txt) contém a saída da execução sintética.
- [suite_isolada.py](reproducoes/suite_isolada.py) executa a descoberta ou recebe nomes de módulos de teste. Use `~/sei-venv/bin/python -B reproducoes/suite_isolada.py` para a descoberta.

<details>
<summary>Script das reproduções controladas</summary>

```python
"""Casos sintéticos. Rodar com ~/sei-venv/bin/python reproducoes/revisao.py."""
import json
import math
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "repo"))
os.environ.pop("SEI_EVENTOS_REAIS", None)
import sei_calculos as C
import sei_dwg as D
import sei_desenho as S
import sei_orcamento as O
import sei_tubos as T


def secao(entrada, nome):
    return next(s for s in C.conferir(entrada)[1].secoes if s["id"] == nome)


def trecho(m, j, **dados):
    return {
        "pv_mont": m, "pv_jus": j, "dn": "60 cm", "extensao": 50,
        "cota_fundo_mont": 100, "cota_fundo_jus": 99.5, **dados,
    }


def rede():
    campos = {"q_proj_ls": "0,10 m³/s"}
    unidades = secao({"rede": [trecho("A", "B", **campos)]}, "rede")["tabela"][0]
    assert unidades["Q norma (L/s)"] == 0.1
    print("Unidade vazão: 0,1 L/s × 100 L/s")

    trechos = [
        trecho("A", "C", q_proj_ls=100),
        trecho("B", "C", q_proj_ls=200),
        trecho("C", "D", q_proj_ls=100, cota_fundo_mont=99.5, cota_fundo_jus=99),
    ]
    montante = secao({"rede": trechos}, "rede")["tabela"][-1]
    assert montante["Q norma (L/s)"] == 100
    print("Confluência: 100 L/s × 300 L/s")

    t = trecho("A", "B", area_ha=1, cota_terreno_mont=102,
               cota_terreno_jus=99.5 + 0.6 + T.parede(0.6))
    linha = secao({"rede": [t]}, "rede")["tabela"][0]
    assert linha["Recobrimento (m)"] is None
    print("Recobrimento: None × 0,00 m")
    t = trecho("PV1", "LANÇAMENTO", area_ha=1, fora_da_via=False,
               cota_terreno_mont=101, cota_terreno_jus=100.5)
    itens = secao({"rede": [t]}, "rede")["itens"]
    recobrimentos = [i["status"] for i in itens if i["texto"].startswith("Recobrimento estimado")]
    assert recobrimentos == ["ALERTA"]
    print("Lançamento sob via com pontas igualmente rasas: ALERTA × VERIFICAR")
    chuva = 60 * 56.7928 * 2 ** ((0.1471 + 0.22 / 2 ** 0.09) * 0.6274) / (
        linha["tc montante (min)"] + 24.8
    ) ** 0.974711
    assert abs(linha["i (mm/h)"] - chuva) < 0.0051
    plena = math.pi * 0.6 ** 2 / 4 * (0.6 / 4) ** (2 / 3) * math.sqrt(0.01) / linha["n"]
    assert abs(linha["Q plena (L/s)"] - 1000 * plena) < 0.051
    assert abs(linha["Q norma (L/s)"] - chuva * 0.5 / 0.36) < 0.051
    y = linha["h/D (%)"] / 100
    angulo = 2 * math.acos(1 - 2 * y)
    area = 0.6 ** 2 * (angulo - math.sin(angulo)) / 8
    perimetro = 0.6 * angulo / 2
    v = (area / perimetro) ** (2 / 3) * math.sqrt(0.01) / linha["n"]
    assert abs(linha["V (m/s)"] - v) < 0.01
    assert math.isclose(C.n_retrocalculado(.6, .01, area * v, 1, hd=y), linha["n"])
    afluente = trecho("PV1", "PV2", area_ha=1)
    jusante = trecho("PV2", "PV3", dn=400, cota_fundo_mont=100, cota_fundo_jus=99)
    conflitos = secao({"rede": [jusante, afluente]}, "rede")
    assert conflitos["tabela"][0]["Trecho"] == "PV1→PV2"
    assert any(i["status"] == "VERIFICAR" and "fundo de chegada" in i["texto"] for i in conflitos["itens"])
    assert any(i["status"] == "ALERTA" and "geratriz superior" in i["texto"] for i in conflitos["itens"])
    jusante.update(dn=3000, cota_fundo_mont=97, cota_fundo_jus=96.5)
    degrau = secao({"rede": [afluente, jusante]}, "rede")
    assert any("Degrau de 2,50 m" in i["texto"] for i in degrau["itens"])
    print("IDF, Racional, Manning e lâmina:", linha["i (mm/h)"], linha["Q norma (L/s)"],
          linha["Q plena (L/s)"], linha["h/D (%)"], linha["V (m/s)"])


def reservatorio():
    r = {"area_ha": 20, "c_pos": 0.6, "tc_min": 15, "kc": 1.1,
         "volume_proj": 99999, "qs_proj": -1}
    s = secao({"reservatorio": r}, "reservatorio")
    assert any(i["ref"] == "Vazão de saída" and i["status"] == "OK" for i in s["itens"])
    print("Descarga negativa: OK × dado inválido")

    r.pop("qs_proj")
    lei = Path("/home/gustavo/sei_coleta/normas/lei_9511_2014_drenagem.txt")
    if lei.exists():
        texto = lei.read_text(encoding="utf-8")
        artigo = texto.split("Art. 15.", 1)[1].split("Art. 16.", 1)[0]
        alinea = artigo.split("\na)\n", 1)[1].split("\nb)\n", 1)[0]
        assert "Coeficiente de Escoamento Superficial" in alinea and "0,15" in alinea
        assert "vazão" not in alinea.lower()
        s = secao({"reservatorio": r}, "reservatorio")
        assert any("alínea a" in i["base"] and "máximo que a lei admite" in i["texto"] for i in s["itens"])
        print("Descarga não verificada: art. 15, V, a fixa o coeficiente, sem máximo literal de descarga")

    r.update(profundidade_util=2, d_orificio="300 mm", qs_proj=0.5, cd_orificio="")
    s = secao({"reservatorio": r}, "reservatorio")
    assert any(i["status"] == "VERIFICAR" and "não confere" in i["texto"] for i in s["itens"])
    esperado = 0.62 * math.pi * 0.3 ** 2 / 4 * math.sqrt(2 * 9.81 * 1.85)
    assert abs(s["tabela"][0]["Q saída (m³/s)"] - esperado) < 0.00006
    print("Cd vazio: VERIFICAR × ALERTA; orifício de referência:", round(esperado, 4))
    assert [C.tr_por_kc(k) for k in (1.2, 1.2001)] == [20, 10]
    chuva_20 = lambda t: 60 * 64.3044 * 20 ** 0.1471 / (t + 24.8) ** 0.974711
    pre = .15 * 20 * chuva_20(15) / 360
    volumes = [(t * .6 * 20 * chuva_20(t) / 360 - (t + 15) * min(pre, esperado) / 2) * 60
               for t in range(15, 1441)]
    assert abs(s["tabela"][0]["V necessário pela lei (m³)"] - max(volumes)) < .051
    print("Aron–Kibler: volume", round(max(volumes), 1), "m³; duração", volumes.index(max(volumes)) + 15, "min")


def terraplenagem():
    estacas = [{"estaca": str(i), "dist_m": dist, "area_corte_m2": area}
               for i, (dist, area) in enumerate([(0, 0), (20, 2), (20, 8), (60, 0)])]
    volumes = []
    for ordem in (estacas, list(reversed(estacas))):
        e = {"terraplenagem": {"vias": [{"estacas": ordem}]}}
        volumes.append(secao(e, "terraplenagem")["tabela"][0]["Corte semi-distância (m³)"])
    assert volumes == [180, 120]
    print("Estacas coincidentes: 180 ou 120 m³ × alertar sobre áreas conflitantes")
    estacas = [{"estaca": str(i), "dist_m": 20 * i, "area_corte_m2": 3,
                "cota_terreno": 100, "cota_greide": 99 + i / 10} for i in range(2)]
    for ordem in (estacas, list(reversed(estacas))):
        via = {"via": "Rua Aurora", "estacas": ordem, "espessura_pavimento_cm": 20}
        e = {"terraplenagem": {"vias": [via]}}
        assert secao(e, "terraplenagem")["tabela"][0]["Corte semi-distância (m³)"] == 60
        modelo = S.desenho_automatico("Corte no subleito da Rua Aurora", e)
        assert modelo is not None
        assert bool(S.figura(modelo)) == (ordem[0]["dist_m"] == 0)
    print("Estacas 20→0 m: conta dá 60 m³, mas figura fica vazia × mesmo perfil da ordem 0→20 m")


def planilha(pasta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["J3"], ws["K3"] = "BDI =", 0.2
    for coluna, titulo in zip("ABCDEG", ("ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO", "UN", "QUANT.")):
        ws[f"{coluna}7"] = titulo
    for coluna, titulo in zip("HIJK", ("UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL")):
        ws[f"{coluna}8"] = titulo
    for coluna, valor in zip("ABCDEGHIJ", ("1.1", "COMP.", "CP01", "SERVIÇO", "M", 2, 100, "=H9*1.2", "=I9*G9")):
        ws[f"{coluna}9"] = valor
    original = pasta / "original.xlsx"
    wb.save(original)
    misto = pasta / "misto.xlsx"
    with ZipFile(original) as fonte, ZipFile(misto, "w") as alvo:
        for membro in fonte.namelist():
            conteudo = fonte.read(membro)
            if membro == "xl/worksheets/sheet1.xml":
                conteudo = conteudo.replace(b"<f>I9*G9</f><v />", b"<f>I9*G9</f><v>240</v>")
                conteudo = conteudo.replace(b"<f>I9*G9</f><v></v>", b"<f>I9*G9</f><v>240</v>")
            alvo.writestr(membro, conteudo)
    valores = openpyxl.load_workbook(misto, data_only=True)
    assert (valores.active["I9"].value, valores.active["J9"].value) == (None, 240)
    r = O.conferir(misto)
    assert r["itens"] == 0 and not any(a["aba"] in ("fórmulas", ws.title) for a in r["achados"])
    print("Cache parcial: 0 itens sem aviso da aba × 1 item de R$ 240 ou aviso em I9")

    assert O.num("1.234,56") == 1234.56 and O.r2(9286.46 * 0.75) == 6964.85
    ws["I9"] = "#N/D"
    ws["J9"] = 240
    literal = pasta / "erro.xlsx"
    wb.save(literal)
    assert any("#N/D" in a["texto"] for a in O.conferir(literal)["achados"])
    ws.merge_cells("C5:G5")
    ws["C5"] = "DATA BASE: SINAPI - AGOSTO/2026"
    segunda = wb.create_sheet("SEGUNDA")
    segunda["C5"] = "DATA BASE: SICRO - JULHO/2026"
    arq = pasta / "fontes Onerado.xlsx"
    wb.save(arq)
    bases, regime = O.data_base_da_planilha(arq)
    assert bases == {"SINAPI": "2026-08"} and regime == "onerado"
    print("Bases em duas abas: só SINAPI 2026-08 × SINAPI 2026-08 e SICRO 2026-07")


def desenho(pasta):
    p = pasta / "dwg.json"
    p.write_text('{"HEADER":{},"OBJECTS":[{"entity":"LINE"}', encoding="ascii")
    assert D.ler_json_grande(p) == ({}, [{"entity": "LINE"}])
    print("JSON truncado: 1 entidade aceita × erro de leitura")
    import ezdxf
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline([(0, 0, 1), (2000, 0, 0)], format="xyb")
    arq = pasta / "arco.dxf"
    doc.saveas(arq)
    des = D.do_dxf(arq)
    assert des["unid"] == 4
    compr = D.comprimento(des["ents"][0])
    assert compr == 2000
    print(f"DXF arco: {compr / 1000:.3f} m × {math.pi:.3f} m")


def verificacoes_adicionais(pasta):
    terra = 18 * 1.32 ** 2 * (1 - math.exp(-.30 / 1.32)) / .30
    assert math.isclose(T.carga(.6, 1, False)["ensaio"], terra / 1.5)
    assert T.classe_nbr(.6, 1, False)[0] == "PA1"
    assert T.classe_seinfra(.6, 2.03)[0] == "PA2"
    print("Tubo DN600: carga de ensaio sem roda", round(terra / 1.5, 2), "kN/m")
    z = 1 / 0.03
    h = 0.15
    area = z * h ** 2 / 2
    perimetro = math.hypot(h, z * h) + h
    capacidade = area * (area / perimetro) ** (2 / 3) * 0.01 ** .5 / C.N_SARJETA
    assert math.isclose(C.q_sarjeta(h, 0.01), capacidade)
    vcrit = math.sqrt(9.81 * 2 / 3)
    assert all(math.isclose(a, b) for a, b in zip(C.bueiro_canal("celular", 1, 2), (4 / 3 * vcrit, vcrit)))
    assert math.isclose(C.bueiro_orificio(2, 2), .63 * 2 * math.sqrt(4 * 9.81))
    assert math.isclose(C.h_dner(1e6, 20), 25)
    assert math.isclose(C.h_dner(1e6, 12), 34.25)
    assert [C._revest_min(n) for n in (1e6, 2e6, 6e6, 2e7, 6e7)] == [0, 5, 7.5, 10, 12.5]
    v = {"via": "Via sintética", "N": 2e6,
         "camadas": [{"camada": "revestimento", "material": "TSD", "espessura_cm": 5}]}
    itens = secao({"pavimento": [v]}, "pavimento")["itens"]
    assert any("Tabela 7" in i["ref"] and i["status"] == "OK" for i in itens)
    print("Tabela 7 em N 2 milhões: TSD de 5 cm com OK × alerta sobre o material recomendado")
    dner = Path("/home/gustavo/sei_coleta/normas/biblioteca/dner_667_metodo_pavimentos_flexiveis.txt")
    if dner.exists():
        texto = dner.read_text(encoding="utf-8")
        passagem = texto.split("No caso de ocorréncia de materiais", 1)[1][:500]
        assert "preferivel" in passagem and "1,00 m" in passagem
        entrada = {"pavimento": [{"cbr_subleito": 1.5, "cbr_substituicao": 8,
                                  "espessura_substituicao_cm": 90}]}
        itens = secao(entrada, "pavimento")["itens"]
        assert any(i["status"] == "VERIFICAR" and "manda substituir pelo menos" in i["texto"] for i in itens)
        print("DNER com CBR 1,5% e substituição de 90 cm: obrigação de 1 m × recomendação do método")

    w = 2.0
    y = 0.5
    area = w * y
    rh = area / (w + 2 * y)
    vazao = area * rh ** (2 / 3) * 0.01 ** .5 / .02
    c = {"canais": [{"q_m3s": vazao, "base_m": w, "altura_m": 1, "n": .02, "declividade": "1%"}]}
    assert secao(c, "canais")["tabela"][0]["Lâmina Manning (m)"] == .5
    assert math.isclose(C.volume_semidistancia([0, 20, 50], [2, 4, 6]), 3 * 20 + 5 * 30)
    s = secao({"dissipadores": [{"tipo": "bacia SAF", "v_ms": 3}]}, "dissipadores")
    assert s["tabela"][0]["Froude"] is None and any(i["status"] == "OK" for i in s["itens"])
    print("Dissipador SAF: OK com Fr indisponível × faixa de Fr não verificada")
    s = secao({"dissipadores": [{"tipo": "bacia SAF", "v_ms": 3, "lamina_m": .25}]}, "dissipadores")
    assert s["tabela"][0]["Froude"] == round(3 / math.sqrt(9.81 * .25), 2)
    hu = C.hut_vazao(1, 60, 86, 10, 24)
    tp = (60 / 8 / 2 + 0.6 * 60) / 60
    assert math.isclose(hu["tp"], tp) and math.isclose(hu["qp"], 2.08 / tp)
    assert math.isclose(hu["tb"], 2.67 * tp)
    assert abs(hu["vol_mm"] / hu["Pe"] - 1) < .015
    chuva_acum = [64.3044 * 10 ** .1471 * t / (t + 24.8) ** .974711
                  for t in (7.5 * i for i in range(25))]
    incrementos = sorted((f - i for i, f in zip(chuva_acum, chuva_acum[1:])), reverse=True)
    ordem_central = [11] + [i for d in range(1, 13) for i in (11 + d, 11 - d) if 0 <= i < 24]
    blocos = dict(zip(ordem_central, incrementos))
    chuva = efetiva = 0.0
    excesso = []
    armazenamento = 25400 / 86 - 254
    for i in range(24):
        chuva += blocos[i]
        util = max(chuva - .2 * armazenamento, 0)
        novo = util * util / (util + armazenamento)
        excesso.append((novo - efetiva) / 10)
        efetiva = novo
    base = 2.67 * tp
    resposta = [2.08 / tp * max(0, min(t / tp, (base - t) / (base - tp)))
                for t in (i / 8 for i in range(40))]
    convolucao = [0.0] * (len(resposta) + len(excesso) - 1)
    for i, e in enumerate(excesso):
        for j, u in enumerate(resposta):
            convolucao[i + j] += e * u
    assert math.isclose(max(convolucao), hu["Qmax"], rel_tol=1e-12)
    print("HUT: pico unitário", round(hu["qp"], 3), "m³/s/cm, pico de cheia", round(max(convolucao), 3), "m³/s e razão volume/chuva útil",
          round(hu["vol_mm"] / hu["Pe"], 4))
    print("Controles: Manning da sarjeta e canal, seção crítica/orifício de bueiro, ábaco e semi-distância")

    import sei_manutencao as M
    base = pasta / "manutencao"
    estado_a = base / "estado"
    estado_b = base / "unidades" / "GERCON" / "estado"
    cache = base / "cache_pdf"
    for d in (estado_a, estado_b, cache):
        d.mkdir(parents=True)
    agora = datetime.now()
    velho = agora - timedelta(days=M.LIMPEZA_PDF_DIAS + 2)
    arquivo = cache / "sintetico.pdf"
    arquivo.write_bytes(b"%PDF-sintetico")
    (estado_a / "sintetico.json").write_text('{"em_caixa": false}', encoding="ascii")
    os.utime(estado_a / "sintetico.json", (velho.timestamp(), velho.timestamp()))
    (estado_b / "sintetico.json").write_text('{"em_caixa": true}', encoding="ascii")
    with patch.object(M, "BASE", base):
        assert arquivo not in [p for _, p in M.candidatos_limpeza(agora)]
        (estado_b / "sintetico.json").write_text('{"em_caixa":', encoding="ascii")
        assert arquivo in [p for _, p in M.candidatos_limpeza(agora)]
    print("Limpeza: PDF compartilhado vira candidato com estado de GERCON ilegível × preservar")


def programacao(pasta):
    config = pasta / ".config/sei_coleta/telegram.json"
    existe, ler = Path.exists, Path.read_text
    with patch.object(Path, "home", return_value=pasta), \
         patch.object(Path, "exists", lambda p: p == config or existe(p)), \
         patch.object(Path, "read_text", lambda p, *a, **kw:
                      '{"token":"SINTETICO","chat_id":0}' if p == config else ler(p, *a, **kw)), \
         patch("os.chmod"):
        import sei_bot
        from jasei import rotinas as R
        from jasei import roteador as A
        from tests.test_melhoria_relogio import _dispara, _visto
    estado = _visto(datetime(2026, 11, 22, 12), "seg 04:00")
    assert _dispara(datetime(2026, 11, 22, 12, 10), "qua 04:00", estado) is None
    assert _dispara(datetime(2026, 11, 23, 4, 5), "qua 04:00", estado) is None
    estado = _visto(datetime(2026, 11, 22, 12), "seg 04:00")
    assert _dispara(datetime(2026, 11, 23, 4, 5), "qua 04:00", estado) == "2026-W48"
    print("Mudança detectada após o horário antigo: avaliação disparada × reinício não confirmado")

    estado = {"feitas": []}
    assert _dispara(datetime(2026, 11, 23, 13, 20), "sem horário", estado) == "2026-W47"
    print("Plano semanal com horário inválido: disparo fixo × aguardar horário semanal válido")

    agora = datetime(2026, 11, 23, 14, 0)
    janela = (agora - timedelta(hours=2), agora + timedelta(hours=3))
    plano = {"dados": {"sessao_pct": .75, "sessao_reinicia": janela[1].isoformat()}}
    with patch.object(R.Q, "PLANO", plano), patch.object(R.Q, "ler_cota", return_value={}), \
         patch.object(R.Q, "janela_atual", return_value=janela), \
         patch.object(R.Q, "fracao_janela", return_value=.75), \
         patch.object(R.Q, "controle_semanal", return_value=False):
        assert R.Q.cota_batida(agora) is None and R.Q.cota_permite(agora)[0]
    print("Janela diurna a 75%: chamada permitida × teto solicitado de 70%")

    from time import time
    from jasei import analise as AN

    cortes = pasta / "cortes.jsonl"

    def falha_com_corte(*_):
        cortes.write_text(json.dumps({"t": time(), "retomar_em": 0, "mb": 4000, "cmd": "sintetico"}) + "\n",
                          encoding="ascii")
        return -9, "", 0

    with patch.multiple(AN, ARQ_CORTES=cortes), patch.object(AN, "_rodar_claude", side_effect=falha_com_corte), \
         patch.object(AN, "tokens_ultimos", return_value={}), patch.object(R.Q, "cota_permite", return_value=(True, "")), \
         patch.object(R.Q, "registrar_uso_claude"), patch.object(R.N, "evento"), \
         patch.object(R.N.tarefa, "parar", False), patch.object(R, "tem_internet", return_value=False), \
         patch.object(AN, "aguardar_memoria") as memoria, \
         patch.object(R, "aguardar_conexao", return_value=False) as conexao:
        assert AN.rodar_claude("analisar-minucioso.md caso-sintetico") == (-9, "")
        assert conexao.called and not memoria.called
    print("Corte de memória com rede indisponível: vai para espera de conexão × reconhecer o corte registrado")

    cota = pasta / "cota_sintetica.json"
    cota.write_text('{"reset_semanal":"seg 04:00"}', encoding="ascii")
    with patch.object(R.Q, "ARQ_COTA", cota), \
         patch.object(R.N, "_gravar_json_atomico", side_effect=OSError("disco cheio")) as gravacao, \
         patch.object(R.N, "evento") as evento:
        assert R.Q.gravar_cota({"reset_semanal": "qua 04:00"}) is None
        assert gravacao.called and not evento.called
        assert R.Q.ler_cota() == {"reset_semanal": "seg 04:00"}
    print("Cota com escrita recusada: horário antigo e nenhum aviso × falha de persistência explícita")

    logs = pasta / "logs"
    logs.mkdir()
    marcador = "MARCADOR_SINTETICO_DE_DADO_PRIVADO"
    from queue import Empty, Queue
    fila = Queue()
    fila.put({"message": {"text": marcador}})
    fila.put({"callback_query": {"data": marcador}})
    get = fila.get
    with patch.object(fila, "get", side_effect=lambda: get(block=False)), \
         patch.object(A, "atender_update"), patch.object(A.time, "time", side_effect=[0, 1000, 0, 1000]), \
         patch.object(R.N, "evento") as evento:
        try:
            A._trabalhar_fila({"fila": fila})
        except Empty:
            pass
        assert [ch.kwargs["acao"] for ch in evento.call_args_list] == ["mensagem", "botão"]
    with patch.object(A, "tratar", side_effect=ValueError(marcador)), \
         patch.object(R.N, "enviar"), patch.object(R.N, "evento") as evento:
        A.atender_update({"message": {"text": "teste"}})
        assert marcador in evento.call_args.kwargs["erro"]
        erro = evento.call_args.kwargs
    eventos = [
        {"tipo": "lento", "acao": marcador, "segundos": 9},
        {"tipo": "lento", "acao": "botão", "segundos": 9},
        {"tipo": "lento", "acao": "mensagem", "segundos": 9},
        {"tipo": "erro", **erro},
    ]
    (logs / "eventos.jsonl").write_text("".join(
        json.dumps({**e, "t": datetime.now().isoformat()}) + "\n" for e in eventos), encoding="utf-8")
    journal = f"AÇÃO teste: texto · {marcador}\nERRO {marcador}\n"
    with patch.multiple(R.N, BASE=pasta, PASTA_LOGS=logs, ARQ_ATIVIDADE=pasta / "ausente"), \
         patch.object(R.subprocess, "run", return_value=type("Journal", (), {"stdout": journal})()), \
         patch.object(R.Q, "ler_cota", return_value={}), patch.object(R.Q, "linhas_tokens", return_value=[]):
        destino = R.gerar_log_estudo()
    with ZipFile(destino) as z:
        ev = [json.loads(l) for l in z.read("eventos_7dias.jsonl").decode().splitlines()]
        assert [e["acao"] for e in ev[:3]] == ["atendimento", "botão", "mensagem"]
        assert marcador in ev[3]["erro"]
        exportado = z.read("journal_72h.txt").decode()
        assert "[texto omitido]" in exportado and f"ERRO {marcador}" in exportado
    print("Dossiê: rótulos saneados; marcador preservado em erros de evento e journal")


if __name__ == "__main__":
    rede()
    reservatorio()
    terraplenagem()
    with TemporaryDirectory(prefix="jasei-revisao-") as tmp:
        raiz = Path(tmp)
        planilha(raiz)
        desenho(raiz)
        verificacoes_adicionais(raiz)
        programacao(raiz)
```

</details>
