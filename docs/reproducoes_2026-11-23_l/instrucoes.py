"""As ordens de escrita recebidas na GERCON para o registro imediato de pranchas."""
from pathlib import Path

from jasei import analise
import sei_unidades

base = Path(analise.N.BASE)
manual = (base / "CLAUDE.md").read_text(encoding="utf-8")
perfil = base / "unidades" / "GERCON" / "perfil.md"
regra = (base / ".claude/regras/pranchas.md").read_text(encoding="utf-8")
assert "Grave só o que o comando pede" in manual
assert "acrescente a linha dela em `pranchas_conferidas.md`" in regra

with sei_unidades.usar("GERCON"):
    assert analise.argumentos_perfil_claude()[-1] == str(perfil.resolve())
    texto_perfil = perfil.read_text(encoding="utf-8")
    assert "O primeiro passo dele vale em toda análise" in texto_perfil
    assert "ler os documentos iniciais e finais do processo" in texto_perfil
    prompt = analise.instrucao_de("atualizar-analise.md", "26.18.000000001-1")
    assert "só os documentos que não constavam na análise anterior" in prompt
    print("atualizar-analise.md restringe a leitura aos novos; o perfil exige também os iniciais")
    for comando, argumento, saida in (
        ("pre-parecer.md", "26.18.000000001-1 minutas/licitacao/exemplo_preparecer.json",
         "Grave o JSON indicado no argumento"),
        ("orcar-projeto.md", "projeto/sugestoes_pedido.json projeto/sugestoes.json",
         "Grave o `sugestoes.json` indicado"),
    ):
        prompt = analise.instrucao_de(comando, argumento)
        assert saida in prompt
        assert ".claude/regras/pranchas.md" in prompt
        assert "só leia os arquivos e grave o arquivo pedido" in prompt
        assert "pranchas_conferidas.md" not in prompt
        print(comando, "pede o registro pela regra e autoriza expressamente só o JSON")
