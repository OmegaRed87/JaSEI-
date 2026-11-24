"""Inspeciona caminho efetivo e simula término malsucedido na avaliação semanal."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

import sei_unidades
from jasei import analise as an, rotinas as rt

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    (base / ".claude").symlink_to(Path(an.N.BASE) / ".claude")
    zip_path = base / "entrada.zip"
    with ZipFile(zip_path, "w") as zip_file:
        zip_file.writestr("resumo.md", "Dossiê fictício")

    def simular(*args, **kwargs):
        pasta, = (base / "relatorios" / "melhorias").iterdir()
        cwd = an.N.cwd_claude()
        rel = pasta.relative_to(base)
        assert f"Argumento: {rel}" in args[0]
        assert (pasta / "dossie" / "resumo.md").is_file()
        if sei_unidades.ativa() != sei_unidades.PADRAO:
            assert cwd == sei_unidades.raiz(sei_unidades.ativa())
            assert not (cwd / rel / "dossie" / "resumo.md").exists()
            assert f"Edit(//{base.as_posix()[1:]}/relatorios/**)" in an.regras_da_pasta(sei_unidades.ativa())
            print(f"{sei_unidades.ativa()}: o dossiê indicado no comando não existe a partir do cwd.")
            return 1, "não encontrou o dossiê"
        (pasta / "sugestoes.json").write_text(json.dumps({"semana": "controle"}))
        return 1, "interrompida depois de gravar apenas a semana"

    with (
        patch.object(an.N, "BASE", base),
        patch.object(sei_unidades, "BASE", base),
        patch.object(rt, "PASTA_MELHORIAS", base / "relatorios" / "melhorias"),
        patch.object(rt, "gerar_log_estudo", return_value=zip_path),
        patch.object(rt, "dossie_qualidade", return_value="Qualidade fictícia"),
        patch.object(rt, "ler_melhoria", return_value={}),
        patch.object(rt, "gravar_melhoria") as gravar,
        patch.object(rt, "enviar_melhorias") as entregar,
        patch.object(an, "rodar_claude", side_effect=simular),
        patch.object(rt.Q, "explicar_claude", return_value="Falha simulada"),
        patch.object(an.N, "tarefa", Mock(ocupada=Mock(return_value=False))),
        patch.object(an.N, "Painel"),
        patch.object(an.N, "evento"),
    ):
        for unidade in ("GERCON", "GERAAM", "DIRPPO"):
            with sei_unidades.usar(unidade):
                (sei_unidades.raiz() / "relatorios").mkdir(parents=True, exist_ok=True)
                rt.avaliar_agentes(manual=True, semana="controle")
        entregar.assert_not_called()
        with sei_unidades.usar("GEREST"):
            rt.avaliar_agentes(manual=True, semana="controle")
        gravar.assert_called_once_with({"feitas": ["controle"]})
        assert entregar.call_args.args[1] == {"semana": "controle"}
        print("GEREST: saída 1 com JSON parcial foi entregue e a semana ficou marcada como feita.")
