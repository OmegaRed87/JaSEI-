"""Andamento da varredura completa por unidade, sem gravar números de processos."""
from datetime import datetime
import json
import time

from sei_arquivo import gravar_atomico

ARQUIVO = "_progresso_completa.json"
MOTIVOS = {"lista": "lista incompleta", "sessao": "sessão encerrada", "conexao": "sem conexão",
           "navegador": "navegador fechado", "erro": "interrupção", "unidade": "unidade indisponível"}


class Progresso:
    def __init__(self, estado):
        self.arquivo = estado / ARQUIVO
        self.dados = {"inicio": datetime.now().isoformat(timespec="seconds"), "total": None, "vistos": 0,
                      "retomados": 0, "erros": 0, "situacao": "andamento"}
        self._salvar()

    def _salvar(self):
        self.atualizacao = time.monotonic()
        self.dados["em"] = datetime.now().isoformat(timespec="seconds")
        try:
            gravar_atomico(self.arquivo, json.dumps(self.dados))
        except OSError:
            # A medição não altera a lista de retomada nem o resultado da coleta.
            print("Não consegui registrar o andamento desta varredura.")

    def iniciar_lista(self, total):
        self.dados["total"] = total
        self._salvar()

    def registrar(self, reg, retomado):
        self.dados["vistos"] += 1
        self.dados["retomados"] += int(retomado)
        self.dados["erros"] += int("Erro na coleta" in str(reg.get("observacao") or ""))
        if self.dados["vistos"] == self.dados["total"] or time.monotonic() - self.atualizacao >= 30:
            self._salvar()

    def encerrar(self, motivo=None):
        self.dados["situacao"] = motivo or "concluida"
        self._salvar()


def _ler(arq):
    try:
        registro = json.loads(arq.read_text(encoding="utf-8"))
        return registro if isinstance(registro, dict) else {}
    except (OSError, ValueError):
        return {}


def _data(valor):
    try:
        return datetime.fromisoformat(valor).strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return ""


def resumo(estado):
    """A data de um índice isolado não comprova o fechamento da coleta."""
    ultima = _data(_ler(estado / "_varredura.json").get("ultima_completa"))
    andamento = _ler(estado / ARQUIVO)
    situacao = andamento.get("situacao")
    partes = [f"última completa em {ultima}" if ultima else "sem varredura completa registrada"]
    if not isinstance(situacao, str):
        return partes[0]
    em = _data(andamento.get("em"))
    if situacao in MOTIVOS:
        partes.append(f"{MOTIVOS[situacao]} em {em}" if em else MOTIVOS[situacao])
    elif situacao == "andamento":
        partes.append(f"último registro em {em}" if em else "sem fechamento")
    elif situacao != "concluida":
        return partes[0]
    total, vistos = andamento.get("total"), andamento.get("vistos")
    if situacao != "concluida":
        if type(total) is int and type(vistos) is int and 0 <= vistos <= total:
            partes.append(f"{vistos}/{total} · faltam {total - vistos}" if vistos < total
                          else f"{vistos}/{total} · falta fechar a lista")
        else:
            partes.append("total ainda desconhecido")
    for k, nome in (("retomados", "retomado"), ("erros", "com erro")):
        n = andamento.get(k)
        if type(n) is int and n > 0:
            partes.append(f"{n} {nome}" + ("s" if n != 1 and k == "retomados" else ""))
    return " · ".join(partes)
