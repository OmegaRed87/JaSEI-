"""Dados sintéticos. Nenhum cliente, subprocesso ou serviço externo é iniciado."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import sei_caixa as CX
import sei_unidades
from jasei import cota_claude as Q
from jasei import analise as AN, rotinas as RT

NUMERO = "26.18.000000001-1"

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    arq = base / "analise.json"
    original = '{"profundidade":"completa","resumo":"análise publicada"}'
    for rascunho in (None, "[]"):
        arq.write_text(original)
        vigente = RT.AnaliseVigente(arq)
        if rascunho is None:
            arq.unlink()
        else:
            arq.write_text(rascunho)
        resultado = RT.resultado_minuciosa(vigente, NUMERO, "continuar", ["A"], -9)
        obtido = arq.read_text() if arq.exists() else "arquivo ausente"
        print(f"B1 rascunho {rascunho!r}: {resultado}, {obtido}; esperado: {original}.")
        assert resultado == "erro" and obtido != original

    docs = base / "documentos"
    docs.mkdir()
    def pdf(caminho, cor, folhas=1):
        with CX.fitz.open() as arquivo:
            for _ in range(folhas):
                pg = arquivo.new_page(width=60, height=60)
                pg.draw_rect(pg.rect, fill=cor)
            arquivo.save(caminho)

    previa, final = base / "previa.pdf", base / "original.pdf"
    pdf(previa, (1, 0, 0))
    pdf(final, (0, 0, 1))
    (docs / "001.txt").write_text("Prancha")
    doc = {"id": "A", "tipo": "pdf", "desenho": True, "ordem": 1,
           "arquivo": "001.txt", "previa": str(previa)}
    reg = {"numero": NUMERO, "documentos": [doc]}
    CX.gerar_imagens(reg, base, integral=True)
    imagem = docs / doc["imagens"][0]
    vermelho = imagem.read_bytes()
    doc["original"] = str(final)
    CX.gerar_imagens(reg, base, integral=True)
    reaproveitada = imagem.read_bytes()
    imagem.unlink()
    CX.gerar_imagens(reg, base, integral=True)
    azul = imagem.read_bytes()
    print("B2 troca de fonte 1→1 folha:", "prévia reutilizada" if reaproveitada == vermelho else "original atualizado",
          "| esperado: original atualizado")
    assert reaproveitada == vermelho and reaproveitada != azul

    muitas = base / "muitas.pdf"
    pdf(muitas, (0, 0, 0), folhas=81)
    doc["original"] = str(muitas)
    (docs / "001.txt").write_text("[PDF de 81 páginas]\n")
    with patch.object(AN, "aviso_roteiro", return_value=""), \
         patch.object(AN, "aviso_injecao", return_value=""), \
         patch.object(AN.subprocess, "run", return_value=SimpleNamespace(stdout="IMAGENS: 80")) as chamada:
        instrucao = AN.instrucao_de("conferir-calculos.md", NUMERO, base)
    argumentos = chamada.call_args.args[0]
    assert "--mais-imagens" in argumentos and "--integral" not in argumentos
    CX.gerar_imagens(reg, base, maximo=CX.MAX_IMAGENS_PROFUNDA, integral=False)
    print("A2 fonte de 81 folhas:", len(doc["imagens"]), "imagens,",
          CX.previas_cortadas(reg, base), "IDs cortados; esperado: 81 imagens.")
    assert len(doc["imagens"]) == 80 and not CX.previas_cortadas(reg, base)
    assert "abra TODAS as pranchas" in instrucao


agora = datetime(2026, 11, 23, 14)
fim = agora + timedelta(hours=2)
for idade in (30, 31):
    cota = {"fim": fim.isoformat(), "leituras_janela": [
        {"em": (agora - timedelta(minutes=idade)).isoformat(), "pct": .75, "fim": fim.isoformat()}]}
    with patch.object(Q, "ler_cota", return_value=cota), patch.object(Q.N, "evento"):
        pode, motivo = Q.cota_permite(agora)
    print(f"B3 leitura de 75% há {idade} min, mesma janela: pode={pode}; esperado: False.")
    assert pode == (idade > 30)

with TemporaryDirectory() as tmp, sei_unidades.usar("GERCON"):
    pasta = Path(tmp)
    (pasta / "analise.json").write_text('{"profundidade":"triagem"}')
    (pasta / "dados.json").write_text(json.dumps({"numero": NUMERO, "em_caixa": True}))
    resumo = SimpleNamespace(pastas_da_caixa=lambda: [pasta], profundidade_de=lambda a: a.get("profundidade"))
    with patch.multiple(RT, correcoes_pendentes=lambda: set(), ler_profundas=lambda: {},
                        pastas_recentes=lambda: {}, estado_parcial=lambda *a: "",
                        dias_sem_andamento=lambda reg: 1), \
         patch.object(AN, "ler_interrompidas", return_value=set()), \
         patch.object(RT.N, "modulo_resumo", return_value=resumo), \
         patch.object(RT.N, "tarefa", Mock(ocupada=Mock(return_value=False))):
        controle = RT.candidatos_minuciosa()
        with sei_unidades.usar("GEREST"):
            trava = RT.trava_processo(NUMERO)
        with trava, patch.dict(RT.FUNDO, atual=NUMERO):
            assert RT.trava_processo(NUMERO) is not trava
            filtrados = RT.candidatos_minuciosa()
        print(f"B4 candidatos GERCON: {controle} livre, {filtrados} com o mesmo número na GEREST; esperado: {controle}.")
        assert controle == [NUMERO] and filtrados == []
