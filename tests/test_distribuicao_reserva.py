"""17/12/2026 (dono): Genésio é estrutural e só reserva do elétrico na distribuição da GEREST."""
import json
import unittest
from pathlib import Path

import sei_bot  # noqa: F401
from jasei import distribuicao as D

EQUIPE = {
    "m1": {"nome": "Ricardo", "especialidade": "Projetista · Elétrico", "area": "Civil"},
    "m2": {"nome": "Genésio", "especialidade": "Projetista · Estrutural", "area": "Civil",
           "reserva": ["Projetista · Elétrico"]},
    "m3": {"nome": "Efraim", "especialidade": "Projetista · Estrutural", "area": "Civil"},
}


class Reserva(unittest.TestCase):
    def test_eletrico_vai_para_os_titulares(self):
        self.assertEqual(D._por_especialidade(EQUIPE, "Projetista · Elétrico"), ["m1"])

    def test_reserva_so_sem_titular(self):
        sem_eletricista = {m: p for m, p in EQUIPE.items() if m != "m1"}
        self.assertEqual(D._por_especialidade(sem_eletricista, "Projetista · Elétrico"), ["m2"])

    def test_estrutural_continua_com_genesio(self):
        self.assertEqual(D._por_especialidade(EQUIPE, "Projetista · Estrutural"), ["m2", "m3"])

    def test_equipe_real_da_gerest(self):
        equipe = json.loads((Path(__file__).resolve().parent.parent / "unidades/GEREST/equipe.json").read_text())
        lista = equipe if isinstance(equipe, list) else equipe.get("equipe") or equipe.get("servidores") or []
        genesio = next(p for p in lista if p.get("matricula") == "m908134")
        self.assertEqual(genesio["reserva"], ["Projetista · Elétrico"])


if __name__ == "__main__":
    unittest.main()
