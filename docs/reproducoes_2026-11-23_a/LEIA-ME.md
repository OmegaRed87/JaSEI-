# Reproduções da sexta revisão

Execute da pasta que contém o clone `repo/`. As asserções confirmam o comportamento atual descrito no relatório. Os subprocessos do robô usados na reprodução são simulados.

```bash
home_tmp=$(mktemp -d)
mkdir -p "$home_tmp/.config/sei_coleta"
ln -s "$PWD/repo" "$home_tmp/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$home_tmp/.config/sei_coleta/telegram.json"

for script in reproducoes/programacao.py reproducoes/tecnica.py; do
    HOME="$home_tmp" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1 \
        /home/gustavo/sei-venv/bin/python "$script" || break
done
```
