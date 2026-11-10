"""Janela de avisos do SEI (ex.: "Novidades" depois do login) e classificação por assunto ao iniciar processo."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import sei_caixa
import sei_preparar


class _Pagina:
    """Tela do SEI com N avisos abertos por cima: o link da caixa só aceita clique sem aviso."""

    def __init__(self, avisos):
        self.avisos, self.cliques_na_caixa = avisos, 0

    def locator(self, sel):
        pagina, aviso = self, "sparkling-modal-close" in sel
        loc = MagicMock()
        loc.first = loc.last = loc
        loc.count = AsyncMock(side_effect=lambda: pagina.avisos if aviso else 1)

        async def click(timeout=None):
            if aviso:
                pagina.avisos -= 1
            elif pagina.avisos:
                raise TimeoutError("o aviso segura o clique")
            else:
                pagina.cliques_na_caixa += 1

        loc.click = click
        return loc

    wait_for_load_state = AsyncMock()


class FecharAvisosTests(unittest.TestCase):
    def test_fecha_os_avisos_empilhados_e_conta(self):
        pagina = _Pagina(2)
        with patch("sei_caixa.asyncio.sleep", AsyncMock()):
            self.assertEqual(asyncio.run(sei_caixa.fechar_avisos(pagina)), 2)
        self.assertEqual(pagina.avisos, 0)

    def test_sem_aviso_nao_clica_em_nada(self):
        with patch("sei_caixa.asyncio.sleep", AsyncMock()):
            self.assertEqual(asyncio.run(sei_caixa.fechar_avisos(_Pagina(0))), 0)

    def test_voltar_controle_fecha_o_aviso_antes_de_clicar_na_caixa(self):
        pagina = _Pagina(1)
        with patch("sei_caixa.asyncio.sleep", AsyncMock()), patch("sei_caixa.checar_sessao"):
            asyncio.run(sei_caixa.voltar_controle(pagina, {}))
        self.assertEqual((pagina.avisos, pagina.cliques_na_caixa), (0, 1))


def _campo(**metodos):
    c = MagicMock()
    c.fill, c.type = AsyncMock(), AsyncMock()
    c.inner_text = AsyncMock(return_value="Estudos, Análise de Documentos")
    for nome, valor in metodos.items():
        setattr(c, nome, valor)
    return c


class IniciarComAssuntoTests(unittest.TestCase):
    NOVO = {"tipo_processo": "Estudos, Análise de Documentos", "especificacao": "Análise de Empreendimentos - Novos Ares Luar",
            "assunto": "02.07.03.01"}

    def rodar(self, novo, opcao_do_assunto):
        """Roda iniciar_processo com a tela simulada; devolve (resultado ou erro, campo do assunto, seletores procurados com achar)."""
        assunto = _campo()
        lista = _campo(evaluate=AsyncMock(side_effect=[False, 1]))       # ainda sem o assunto; depois, 1 na lista
        por_seletor = {"#selAssuntos": lista, "#txtAssunto": assunto, "#divInfraAjaxtxtAssunto li": opcao_do_assunto,
                       "#imgExibirTiposProcedimento": None}
        procurar = AsyncMock(side_effect=lambda page, sels, espera: por_seletor.get(sels[0], _campo()))
        achar = AsyncMock(return_value=_campo())
        with patch.multiple(sei_preparar, procurar=procurar, achar_em_quadros=achar, voltar_controle=AsyncMock(),
                            clicar=AsyncMock(), diagnostico=AsyncMock(return_value="pasta"),
                            numero_na_tela=AsyncMock(return_value="26.18.000003671-0"), gravar_lista=MagicMock()), \
                patch("sei_preparar.asyncio.sleep", AsyncMock()):
            try:
                r = asyncio.run(sei_preparar.iniciar_processo(MagicMock(frames=[]), {}, novo))
            except sei_preparar.Parou as e:
                r = e
        return r, assunto, [c.args[1][0] for c in achar.call_args_list]

    def test_digita_o_assunto_e_salva(self):
        r, assunto, achados = self.rodar(self.NOVO, _campo())
        assunto.type.assert_awaited_once_with("02.07.03.01", delay=60)
        self.assertIn("#btnSalvar", achados)
        self.assertEqual(r["numero"], "26.18.000003671-0")

    def test_assunto_que_nao_existe_para_antes_de_salvar(self):
        r, _, achados = self.rodar(self.NOVO, None)
        self.assertIsInstance(r, sei_preparar.Parou)
        self.assertNotIn("#btnSalvar", achados)

    def test_so_conferir_preenche_e_nao_salva(self):
        r, _, achados = self.rodar({**self.NOVO, "so_conferir": True}, _campo())
        self.assertNotIn("#btnSalvar", achados)
        self.assertEqual((r["ok"], r["numero"]), (True, ""))


if __name__ == "__main__":
    unittest.main()
