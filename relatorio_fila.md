# Fila de pedidos do Já SEI!

A fila reúne os pedidos pesados do Telegram, incluindo Pergunte, análises aprofundadas pedidas no cartão e verificações manuais do acompanhamento. Quando há trabalho em curso, o pedido guarda a função, os argumentos, o chat e a unidade ativa. O aviso indica a posição e oferece ✖️ Cancelar. Cada chat pode ter três pedidos pendentes. Repetir a mesma função para o mesmo processo e unidade mostra a posição do item original.

A liberação da tarefa ou da trava do Claude permite chamar o próximo pedido. A fila revalida a unidade, o nível de acesso e a visibilidade dos processos antes de iniciar. A rotina da noite, as varreduras automáticas e as análises aprofundadas em sequência cedem entre itens. Se houver falha em uma chamada, o robô registra o erro e segue a fila.

⏳ Situação e `/status` exibem posição, rótulo e solicitante. Cada pessoa vê os próprios pedidos. O administrador vê todos e pode cancelar qualquer um. 🛑 Finalizar tudo esvazia a fila e avisa os solicitantes.

O arquivo `estado/_fila_pedidos.json` é gravado atomicamente por `sei_arquivo` e contém apenas chat e rótulo. Na partida, o robô usa esse registro para avisar que o pedido foi perdido e precisa ser refeito. Se o Telegram estiver indisponível, o aviso continua pendente. Os pedidos ficam em memória e não são reexecutados após o reinício.

## Verificação

Os testes foram executados em um ambiente de dados temporário, um módulo por vez, com `nice -n 10` e `unittest discover -s tests -p <módulo>`. A suíte da fila usa Telegram simulado e cobre também a entrada por `/varrer` e o botão de cancelamento. A verificação não acessou o SEI nem iniciou o Chrome.

| Módulo | Testes |
| --- | ---: |
| `test_fila_pedidos.py` | 10 |
| `test_caixas_em_paralelo.py` | 8 |
| `test_pergunte_ambito_geral.py` | 29 |
| `test_rev_bot_correcoes.py` | 39 |
| `test_revisao_codex_regressoes.py` | 52 |
| `test_revisao_codex_2026_11_22_c.py` | 18 |
| `test_revisao_codex_2026_11_22_e.py` | 9 |
| `test_revisao_codex_2026_11_23_a.py` | 15 |
| `test_revisao_codex_2026_11_23_b.py` | 13 |
| `test_rotina_noturna.py` | 4 |
| `test_rotina_varredura_falha.py` | 6 |
| `test_bot_avisos_rotina.py` | 8 |
| `test_chrome_teto.py` | 6 |

Sem commit.
