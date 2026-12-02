"""2026-12-02.5: processo restrito (ou com documento que só a geradora vê) e sem andamento não pode ser reaberto em
toda varredura: a coleta carimba releitura_em e a triagem (pular_pela_ordem) passa a reaproveitar."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import sei_caixa as c
from tests.test_rev2_caixa_correcoes import ANDAM, Base, preparar_coleta


class ReleituraDescartadaTests(Base):
    def preparar(self, restrito):
        arq_est = preparar_coleta(self, ANDAM)
        est = json.loads(arq_est.read_text())
        est.update(releitura_em="2026-10-01T10:00", verificado_em="2026-10-01T10:00")
        arq_est.write_text(json.dumps(est))
        dados = c.Path(est["pasta"]) / "dados.json"
        d = json.loads(dados.read_text())
        d["documentos"] = [{"id": "11", "tipo": "nao_abriu"}]
        dados.write_text(json.dumps(d))
        p = patch.object(c, "detectar_restricao", AsyncMock(return_value="Acesso Restrito" if restrito else None))
        p.start()
        self.addCleanup(p.stop)
        return arq_est

    def test_restrito_carimba_e_deixa_de_reabrir(self):
        arq_est = self.preparar(restrito=True)
        self.assertIsNone(c.pular_pela_ordem("26.18.000000001-0"))      # antes: reabriria sempre
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        asyncio.run(c.coletar_processo(None, reg, {}, self.tmp / "caixa/2026-12-02/26_18_000000001-0", True))
        est = json.loads(arq_est.read_text())
        self.assertEqual(est["verificado_em"], est["releitura_em"])
        self.assertIsNotNone(c.pular_pela_ordem("26.18.000000001-0"))

    def test_sem_restricao_tenta_de_novo_como_antes(self):
        self.preparar(restrito=False)
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        asyncio.run(c.coletar_processo(None, reg, {}, self.tmp / "caixa/2026-12-02/26_18_000000001-0", True))
        self.assertIn("tentados de novo", reg["andamento_status"])


if __name__ == "__main__":
    unittest.main()
