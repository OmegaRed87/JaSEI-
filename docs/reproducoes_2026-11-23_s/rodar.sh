#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
home_temporario=$(mktemp -d)
trap 'rm -rf -- "$home_temporario"' EXIT
mkdir -p "$home_temporario/.config/sei_coleta"
ln -s "$PWD/repo" "$home_temporario/sei_coleta"
echo '{"token":"0:FALSO","chat_id":1}' > "$home_temporario/.config/sei_coleta/telegram.json"
export HOME="$home_temporario" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1
python_jasei=/home/gustavo/sei-venv/bin/python
"$python_jasei" reproducoes/revisao_e_peca.py
"$python_jasei" reproducoes/entrega_avaliacao.py
"$python_jasei" reproducoes/cartao_concorrente.py
"$python_jasei" reproducoes/dossie_qualidade.py
"$python_jasei" reproducoes/vazao_desconhecida.py "$@"
