#!/bin/bash
# Gera ../gerencia.zip com código, logs consolidados, painel, README e relatório.
set -eu
cd "$(dirname "$0")/.."
out=gerencia.zip
[ -f "$out" ] && rm "$out"
zip -qr "$out" gerencia \
  -x 'gerencia/*__pycache__*' \
  -x 'gerencia/lab/logs/painel_ultima_rodada.log' \
  -x 'gerencia/ROADMAP.md' \
  -x 'gerencia/Markdown to PDF*' \
  -x 'gerencia/relatorio/SBC_Conferences_Template*.pdf'
echo "$(pwd)/$out: $(unzip -l "$out" | tail -1 | awk '{print $2}') arquivos, $(du -h "$out" | cut -f1)"
