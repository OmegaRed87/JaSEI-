"""Falha controlada na geração do PDF, após uma avaliação válida."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

from jasei import analise as an, redacao as rd, rotinas as rt

with TemporaryDirectory() as tmp:
    base = Path(tmp).resolve()
    melhorias = base / "relatorios" / "melhorias"
    zip_path = base / "entrada.zip"
    with ZipFile(zip_path, "w") as arquivo:
        arquivo.writestr("resumo.md", "Dossiê fictício")

    def simular(*args, vigente, **kwargs):
        vigente.arq.write_text(json.dumps({
            "semana": "2026-11-16 a 2026-11-22", "resumo": "Resumo fictício.",
            "saude": [], "sugestoes": [],
        }))
        return 0, "Saída fictícia"

    with (
        patch.object(rt.N, "BASE", base),
        patch.object(rt, "PASTA_MELHORIAS", melhorias),
        patch.object(rt, "ARQ_MELHORIA", base / "estado" / "melhorias.json"),
        patch.object(rt, "gerar_log_estudo", return_value=zip_path),
        patch.object(rt, "dossie_qualidade", return_value="Dossiê fictício"),
        patch.object(an, "instrucao_de", return_value="Avaliação fictícia"),
        patch.object(an, "rodar_claude", side_effect=simular),
        patch.object(rt.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
        patch.object(rt.N, "KILL", {"ativo": False}),
        patch.object(rt.N, "ATUAL", Mock()),
        patch.object(rt.N, "Painel"),
        patch.object(rt.N, "evento") as evento,
        patch.object(rt.N, "enviar") as enviar,
        patch.object(rt.N, "enviar_arquivo") as enviar_pdf,
        patch.object(rd, "html_para_pdf", side_effect=RuntimeError("Falha sintética de renderização")),
    ):
        rt.avaliar_agentes(semana="2026-W47", chave="teste-reset")
        enviar_pdf.assert_not_called()
        enviar.assert_called_once()
        assert "Resumo fictício." in enviar.call_args.args[0]
        assert rt.ler_melhoria()["feitas"] == ["2026-W47", "teste-reset"]
        assert [c.kwargs["ok"] for c in evento.call_args_list if c.args == ("melhoria",)] == [True, False]
        print("PDF não enviado. Semana e chave marcadas como feitas; eventos de sucesso e falha.")
