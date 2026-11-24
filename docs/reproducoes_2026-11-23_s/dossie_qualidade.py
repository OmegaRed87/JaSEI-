"""Verifica o dossiê produzido com texto de correção e minuta fictícios."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import rotinas as rt

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    caixa = base / "caixa" / "2026-11-24" / "00_18_000000001-1"
    minutas = base / "minutas"
    caixa.mkdir(parents=True)
    minutas.mkdir()
    marcadores = (
        "aprendizado-ficticio@example.invalid",
        "correcao-ficticia@example.invalid",
        "ajuste-ficticio@example.invalid",
    )
    hoje = datetime.now()
    (base / "aprendizados.md").write_text(f"- {hoje:%d/%m/%Y} · contato {marcadores[0]}\n")
    (caixa / "correcao.json").write_text(json.dumps([{"texto": f"Contato {marcadores[1]}"}]))
    (minutas / "sintetica.json").write_text(json.dumps({"ajuste": f"Contato {marcadores[2]}"}))
    with (
        patch.object(rt.N, "BASE", base),
        patch.object(rt.sei_unidades, "raiz", return_value=base),
        patch.object(rt.RD, "pasta_minutas", return_value=minutas),
    ):
        dossie = rt.dossie_qualidade(hoje - timedelta(days=7))
    assert all(email in dossie for email in marcadores)
    print("Os três e-mails fictícios entram no texto entregue ao avaliador semanal.")
