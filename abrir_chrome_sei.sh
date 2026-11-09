#!/usr/bin/env bash
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
# Abre o Chrome da automação do SEI (porta 9222 e perfil próprio), em um de dois modos:
#   oculto  — segundo plano (headless): sem janela, não aparece na sessão do Linux
#   visivel — janela normal, para você ver e mexer no SEI
#
#   abrir_chrome_sei.sh             abre no modo guardado (padrão: oculto); se já estiver aberto, só avisa
#   abrir_chrome_sei.sh oculto      troca para segundo plano (fecha o Chrome da automação e reabre)
#   abrir_chrome_sei.sh visivel     troca para janela normal (idem)
#
# Trocar de modo encerra a sessão do SEI: o robô entra de novo sozinho se a credencial estiver guardada.
# Só o Chrome da automação (porta 9222) é fechado; um Chrome seu, sem essa porta, não é tocado.
# Usado pelo atalho "Chrome do SEI", pelos botões 🙈/👁️ do robô e pela rotina da madrugada.
# Navegador: no Steam Deck, o Chrome Flatpak; no Raspberry Pi (ARM, sem Chrome do Google), o Chromium do sistema.
mkdir -p "$HOME/.cache"
exec 9>"$HOME/.cache/sei_chrome.lock"; flock 9      # duas chamadas ao mesmo tempo não abrem dois Chromes no mesmo perfil
if flatpak info com.google.Chrome >/dev/null 2>&1; then
  NAVEGADOR=(flatpak run com.google.Chrome)
  PERFIL="$HOME/.var/app/com.google.Chrome/agente"
  EXTRA_NAV=()
else
  NAVEGADOR=()
  for c in chromium chromium-browser google-chrome; do
    if command -v "$c" >/dev/null 2>&1; then NAVEGADOR=("$c"); break; fi
  done
  if [ ${#NAVEGADOR[@]} -eq 0 ]; then
    echo "Não achei o Chrome (Flatpak) nem o Chromium. No Raspberry: sudo apt install chromium"
    exit 1
  fi
  PERFIL="$HOME/.config/sei_chrome_agente"      # perfil próprio da automação, separado do seu navegador
  EXTRA_NAV=(--password-store=basic)            # sem pedir o chaveiro do sistema ao abrir
fi
ARQ_MODO="$HOME/sei_coleta/.modo_chrome"
PORTA_OK() { curl -s --max-time 2 http://127.0.0.1:9222/json/version >/dev/null 2>&1; }

PEDIDO="$1"
MODO_ATUAL=$(cat "$ARQ_MODO" 2>/dev/null || echo oculto)
case "$PEDIDO" in
  oculto|visivel) MODO="$PEDIDO" ;;
  "") MODO="$MODO_ATUAL" ;;
  *) echo "Uso: $0 [oculto|visivel]"; exit 2 ;;
esac

if PORTA_OK; then
  if [ -z "$PEDIDO" ] || { [ "$PEDIDO" = "$MODO_ATUAL" ] && [ -f "$ARQ_MODO" ]; }; then
    echo "O Chrome do SEI já está aberto ($([ "$MODO_ATUAL" = oculto ] && echo 'em segundo plano' || echo 'visível'))."
    exit 0
  fi
  # troca de modo: fecha só o Chrome da automação
  pkill -f -- "--remote-debugging-port=9222" 2>/dev/null
  for i in $(seq 1 15); do sleep 1; PORTA_OK || break; done
  if PORTA_OK; then
    pkill -9 -f -- "--remote-debugging-port=9222" 2>/dev/null
    sleep 2
  fi
fi

export DISPLAY="${DISPLAY:-:0}"
if [ "$MODO" = "oculto" ]; then
  EXTRA=(--headless=new --window-size=1366,900 --disable-gpu)
else
  EXTRA=()
fi
# Escopo próprio do systemd: aberto pelo robô, o Chrome ficava dentro do sei-bot.service e morria a cada reinício
# do robô (atualização), levando a sessão do SEI junto e gerando o aviso de "faça login" (21/10/2026).
ESCOPO=()
if command -v systemd-run >/dev/null 2>&1 && [ -n "$XDG_RUNTIME_DIR" ] \
   && systemd-run --user --scope --quiet --collect --unit="sei-chrome-teste-$$" true >/dev/null 2>&1; then
  ESCOPO=(systemd-run --user --scope --quiet --collect --unit="sei-chrome-$(date +%s)" --)
fi
nohup "${ESCOPO[@]}" "${NAVEGADOR[@]}" --remote-debugging-port=9222 --user-data-dir="$PERFIL" \
  --no-first-run "${EXTRA_NAV[@]}" "${EXTRA[@]}" https://sei.goiania.go.gov.br >/dev/null 2>&1 9>&- &
for i in $(seq 1 45); do              # o Raspberry demora mais na primeira abertura
  sleep 1
  if PORTA_OK; then
    echo "$MODO" > "$ARQ_MODO"                # só no caminho de sucesso: o modo guardado nunca diverge do Chrome aberto
    if [ "$MODO" = "oculto" ]; then
      echo "Chrome do SEI aberto em segundo plano (sem janela)."
    else
      echo "Chrome do SEI aberto em janela normal."
    fi
    exit 0
  fi
done
echo "Mandei abrir o Chrome ($MODO), mas a porta 9222 não respondeu em 45 s."
exit 1
