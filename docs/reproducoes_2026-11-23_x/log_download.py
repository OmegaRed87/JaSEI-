"""Simula um download bem-sucedido e inspeciona o ZIP efetivamente montado."""
from contextlib import nullcontext, redirect_stdout
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from jasei import nucleo as N, rotinas

contato = "pessoa.ficticia@example.invalid"
saida = [f"  baixando: Comprovante de contato - {contato} (123)\n",
         "  ok: /tmp/documento.pdf\n"]
processo = SimpleNamespace(stdout=iter(saida), wait=lambda: 0)
tarefa = SimpleNamespace(proc=None, progresso="", inicio=N.time.time(),
                         parar=False, trava=nullcontext(), ocupada=lambda: False, liberar=lambda: None, chrome=False)
eventos = []
stdout = StringIO()
with (patch.object(N, "KILL", {"ativo": False}),
      patch.object(N, "tarefa", tarefa),
      patch.object(N, "em_thread", side_effect=lambda f: f()),
      patch.object(N.subprocess, "Popen", return_value=processo),
      patch.object(N, "evento", side_effect=lambda tipo, **kw: eventos.append(
          {"t": datetime.now().isoformat(), "tipo": tipo, **kw})),
      redirect_stdout(stdout)):
    N.rodar_em_segundo_plano(
        "download de documento",
        ["python", "sei_caixa.py", "--baixar-doc", "26.18.000000001-1", "123"],
        lambda codigo, _: None,
    )
assert len(eventos) == 1 and eventos[0]["codigo"] == 0
journal = "\n".join(f"nov 23 10:00:00 pi python[42]: {l}" for l in stdout.getvalue().splitlines())

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    logs = base / "logs"
    logs.mkdir()
    (logs / "eventos.jsonl").write_text(json.dumps(eventos[0]) + "\n")
    with (patch.object(N, "BASE", base),
          patch.object(N, "PASTA_LOGS", logs),
          patch.object(N, "ARQ_ATIVIDADE", base / "atividade.jsonl"),
          patch.object(rotinas.Q, "ler_cota", return_value={}),
          patch.object(rotinas.Q, "linha_leitura_plano", return_value=""),
          patch.object(rotinas.Q, "linhas_cota", return_value=[]),
          patch.object(rotinas.subprocess, "run", return_value=SimpleNamespace(stdout=journal))):
        pacote = rotinas.gerar_log_estudo()
    with ZipFile(pacote) as zipado:
        for nome in ("journal_72h.txt", "eventos_7dias.jsonl"):
            assert contato in zipado.read(nome).decode()
            print(f"{nome}: o e-mail fictício do título entra no ZIP. Esperado: omitido.")
