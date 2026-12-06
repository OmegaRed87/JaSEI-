import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from jasei import pensar as PJ, rotinas as RT, usuarios as US


CHAT = 123
PROCESSO = "26180000000010"


class PensarLimpeza(unittest.TestCase):
    def setUp(self):
        pasta = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(PJ.sei_unidades, "BASE", Path(pasta)))
        self.enterContext(patch.object(US.N, "enviar"))
        self.enterContext(patch.object(US, "cmd_usuarios"))
        self.cadastro = {"usuarios": {str(CHAT): {"nivel": "servidor", "lotacao": "GEREST", "extras": ["GERAAM"]}}}
        self.enterContext(patch.object(US, "ler_usuarios", return_value=self.cadastro))
        self.enterContext(patch.object(US, "gravar_usuarios"))

    def gravar(self, unidade, *, dias=0, chat=CHAT):
        with PJ.sei_unidades.usar(unidade):
            caminho = PJ.arquivo(chat, PROCESSO)
        quando = datetime.now().astimezone() - timedelta(days=dias)
        PJ.N._gravar_json_atomico(caminho, {"turnos": [{"em": quando.isoformat()}]})
        return caminho

    def test_limpeza_apaga_os_de_8_dias(self):
        antigos = [self.gravar(s, dias=8) for s in ("GEREST", "GERAAM")]
        recente = self.gravar("GEREST", dias=6, chat=1234)
        fila = antigos[1].with_name("_pendentes.json")
        fila.write_text("{}", encoding="utf-8")

        self.assertEqual(PJ.limpar_antigos(), 2)
        self.assertFalse(any(c.exists() for c in antigos))
        self.assertTrue(recente.exists())
        self.assertTrue(fila.exists())

    def test_limpeza_roda_na_manutencao_noturna(self):
        antigo = self.gravar("GERAAM", dias=8)
        manutencao = Mock()
        with (patch.object(RT.N, "tarefa_interrompida", side_effect=[False, True]),
              patch.object(RT.N, "_recarregar", return_value=manutencao)):
            RT.manutencao_da_rotina()

        self.assertFalse(antigo.exists())

    def test_suspender_apaga_conversas(self):
        conversas = [self.gravar(s) for s in ("GEREST", "GERAAM")]
        outro = self.gravar("GERAAM", chat=1234)

        US.tratar_botao_admin("uz", f"{CHAT}:ok", None)

        self.assertTrue(self.cadastro["usuarios"][str(CHAT)]["suspenso"])
        self.assertFalse(any(c.exists() for c in conversas))
        self.assertTrue(outro.exists())

    def test_retirar_caixa_apaga_conversas_da_caixa(self):
        mantida = self.gravar("GEREST")
        retirada = self.gravar("GERAAM")

        US.tratar_botao_admin("uy", f"{CHAT}:GERAAM", None)

        self.assertTrue(mantida.exists())
        self.assertFalse(retirada.exists())

    def test_trocar_lotacao_apaga_conversas_da_caixa_perdida(self):
        perdida = self.gravar("GEREST")
        mantida = self.gravar("GERAAM")

        US.tratar_botao_admin("ut", f"{CHAT}:GERAAM", None)

        self.assertFalse(perdida.exists())
        self.assertTrue(mantida.exists())
