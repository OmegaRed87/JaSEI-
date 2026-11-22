# Reproduções locais

Na raiz do rascunho, com o clone `repo/` fixado em `3a4fb38`, rode:

```bash
audit_home=$(mktemp -d)
ln -s "$PWD/repo" "$audit_home/sei_coleta"
mkdir -p "$audit_home/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$audit_home/.config/sei_coleta/telegram.json"
cd repo
HOME="$audit_home" PYTHONPATH="$PWD" /home/gustavo/sei-venv/bin/python ../reproducoes/programacao.py
HOME="$audit_home" PYTHONPATH="$PWD" /home/gustavo/sei-venv/bin/python ../reproducoes/tecnica.py
```

As asserções dos achados confirmam o comportamento observado nesta versão. Os testes de controle verificam o comportamento esperado. As reproduções não executam serviços nem removem arquivos de cache.
